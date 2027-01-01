"""「马上运行」：在后台线程跑一轮任务，界面不卡住。

走的是和系统定时任务完全相同的入口（scheduler 的 run-if-due --force），
所以跑完之后「执行情况 / 今日执行 / 历史热力图」照常更新，两把锁也共用，
不会出现定时任务和手动执行撞在一起同时开两个浏览器的情况。

进度：任务在子进程里跑，日志写 utils/logger 的 app.log。这里起一个跟随线程
按行 tail 该文件，把关键事件翻译成人话后以 kind="progress" 推给页面 ——
界面上「正在运行」不再是一个干转的按钮，而是能看到「登录正常 → 找到好友 →
续火花成功」一步一步走。
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime

# 与 app/web/service.py 的简单日志同源：关键事件 → 人话。
# 这边是「边跑边推」，那边是「事后回看」，规则保持一份口径两种展示。
_LOG_LINE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2} (?P<time>\d{2}:\d{2}:\d{2}),\d+ - [\w.]+ - (?P<level>\w+) - "
    r"[\w/.]+:\d+ - (?P<msg>.*)$"
)

_LOG_PROGRESS_RULES = [
    (r"^开始执行任务$", "开始执行续火花任务"),
    (r"^账号 (.+) 门禁通过", "「{0}」登录正常，正在找好友…"),
    (r"^账号 (.+) 操作前检查未通过：(.+)", "「{0}」登录检查没通过：{1}"),
    (r"^\[SCAN\] ✅ 命中 (.+?)（依据=", "找到好友「{0}」，正在打开发送…"),
    (r"^\[SCAN\] 🎯 (\d+) 个目标全部找到.*", "{0} 个好友全部找到"),
    (r"^账号 (.+) → (.+) 发送成功.*", "🔥 「{1}」续火花成功"),
    (r"^账号 (.+) → (.+) 发送结果待确认.*", "❓ 「{1}」可能已发出，稍后请确认"),
    (r"^账号 (.+) → (.+) 发送失败：(.+)", "❌ 「{1}」发送失败：{2}"),
    (r"^账号 (.+) 未找到的目标：(.+?)（", "「{0}」没找到：{1}"),
    (r"^账号 (.+) 任务完成$", "✅ 账号「{0}」完成"),
    (r"^账号 (.+) 任务失败$", "❌ 账号「{0}」失败"),
    (r"^账号 (.+) 任务异常", "❌ 账号「{0}」执行出错"),
    (r"^本轮共有 (\d+) 个账号失败$", "本轮结束：{0} 个账号失败"),
    (r"^折叠组 / 陌生人组补扫：新增 (\d+) 个会话.*", "折叠组补扫：新增 {0} 个会话"),
]


def _humanize_progress(line: str) -> str | None:
    """原始日志行 → 进度短语；非关键行返回 None。"""
    match = _LOG_LINE_RE.match(line)
    if not match:
        return None
    msg = match.group("msg").strip()
    for pattern, template in _LOG_PROGRESS_RULES:
        m = re.match(pattern, msg)
        if not m:
            continue
        text = template
        for i, group in enumerate(m.groups() or ()):
            text = text.replace("{%d}" % i, str(group or "").strip())
        return text
    return None


def _task_log_path():
    from utils.logger import LOG_FILE

    return LOG_FILE


class RunNowController:
    """一次只允许跑一轮；进度用事件回推给页面。"""

    def __init__(self, callback=None, runner=None) -> None:
        self.callback = callback  # 收 dict：bridge.emit
        self.runner = runner      # 测试注入用
        self._lock = threading.Lock()
        self._thread = None
        self._started_at = ""
        self._last = None
        self._stop_tail = threading.Event()
        self._tail_thread = None

    # ------------------------------------------------------------------ 状态
    def status(self, _payload=None) -> dict:
        with self._lock:
            running = self._thread is not None and self._thread.is_alive()
            return {
                "running": running,
                "started_at": self._started_at if running else "",
                "last": self._last,
            }

    def _emit(self, event: dict) -> None:
        if self.callback is None:
            return
        try:
            self.callback(event)
        except Exception:  # noqa: BLE001 —— 推事件失败不能影响任务本身
            pass

    # ------------------------------------------------------------------ 执行
    def start(self, _payload=None) -> dict:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise ValueError("已经有一轮任务在跑，请等它结束")
            self._started_at = _now()
            self._thread = threading.Thread(target=self._run, daemon=True, name="run-now")
            self._thread.start()
        self._emit({"kind": "started", "at": self._started_at})
        return self.status()

    def _run(self) -> None:
        self._start_tail()
        try:
            runner = self.runner or self._default_runner()
            result = runner() or {}
            code = int(result.get("exit_code") or 0)
            ok = code == 0
            message = str(result.get("reason") or ("已执行" if ok else f"执行失败（退出码 {code}）"))
        except Exception as exc:  # noqa: BLE001 —— 后台线程的异常要变成界面能显示的消息
            ok, message = False, f"{type(exc).__name__}: {exc}"
        finally:
            # 尾随线程多读 0.3s 再停，把子进程收尾时写的最后几行也带上
            self._stop_tail.wait(0.3)
            self._stop_tail.set()
            if self._tail_thread is not None:
                self._tail_thread.join(2)
                self._tail_thread = None
            self._stop_tail.clear()
        with self._lock:
            self._last = {"ok": ok, "message": message, "at": _now()}
        self._emit({"kind": "finished", "ok": ok, **self._last})

    # ------------------------------------------------------------------ 进度
    def _start_tail(self) -> None:
        """跟随任务日志，把关键行变成 progress 事件。"""
        self._stop_tail.clear()
        self._tail_thread = threading.Thread(target=self._tail, daemon=True, name="run-now-tail")
        self._tail_thread.start()

    def _tail(self) -> None:
        try:
            path = _task_log_path()
        except Exception:
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                fh.seek(0, 2)  # 跳到文件尾：只看本轮新写的内容
                while not self._stop_tail.is_set():
                    line = fh.readline()
                    if line:
                        text = _humanize_progress(line.rstrip("\n"))
                        if text:
                            self._emit({"kind": "progress", "text": text, "at": _now()})
                        continue
                    if self._stop_tail.wait(0.2):
                        break
        except OSError:
            return

    @staticmethod
    def _default_runner():
        from app.scheduler import api

        return lambda: api.run_if_due(force=True)

    def wait(self, timeout=None) -> None:
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout)


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")
