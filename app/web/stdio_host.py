"""Electron 桌面壳的后端入口：同一套桥，换一层传输。

界面逻辑全部复用 app/web/service.py（与 Playwright 壳 app/web/host.py 完全同源），
这里只把「窗口」交给 macOS 原生 —— 只有原生窗口才能真的把标题栏收进内容里
（红绿灯压在界面上），Chromium 的 --app 窗口做不到。

行协议（stdin 收请求，stdout 发；每行一个 JSON）：

    请求  {"id": 1, "method": "get_config", "payload": null}
    应答  {"id": 1, "response": {...}}          # 内容就是 bridge.call 的返回
    推送  {"event": "run_now", "data": {...}}   # Python 主动推给页面

bridge.call 已经把任何异常收敛成 {"error": ...}，所以这里不再包一层错误处理，
前端 api.js 照旧按「返回对象里有 error 就 reject」来判。
"""

from __future__ import annotations

import json
import sys
import threading

from app.web.bridge import Bridge
from app.web.service import make_bridge

PUMP_INTERVAL = 0.1


class StdioHost:
    """读线程只负责收发，事件泵在主循环里跑（与 host.py 的主循环节奏一致）。"""

    def __init__(self, stdin=None, stdout=None) -> None:
        self.bridge = Bridge()
        self.ops = make_bridge(self.bridge)
        self._stdin = stdin or sys.stdin
        self._stdout = stdout or sys.stdout
        self._write_lock = threading.Lock()
        # 请求处理在读线程、事件泵在主线程，两边都会读写 profiles.json
        # （整表覆盖式），不同步就会互相丢数据。Playwright 壳里两者都在主线程，
        # 没这个问题。
        self._work_lock = threading.Lock()
        self._stop = threading.Event()

    # ------------------------------------------------------------------ 输出
    def _write(self, obj: dict) -> None:
        try:
            text = json.dumps(obj, ensure_ascii=False, default=str)
        except (TypeError, ValueError) as exc:  # 序列化失败也要回话，否则前端永远等
            text = json.dumps({"id": obj.get("id"), "response": {"error": str(exc)}})
        with self._write_lock:
            self._stdout.write(text + "\n")
            self._stdout.flush()

    # ------------------------------------------------------------------ 输入
    def _read_loop(self) -> None:
        for line in self._stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("method") == "shutdown":
                break
            with self._work_lock:
                response = self.bridge.call(msg.get("method"), msg.get("payload"))
            self._write({"id": msg.get("id"), "response": response})
        # 管道关闭 = 窗口已经没了，没有继续跑的理由
        self._stop.set()

    # ------------------------------------------------------------------ 主循环
    def serve(self) -> int:
        self._ensure_default_schedule()
        reader = threading.Thread(target=self._read_loop, daemon=True, name="bridge-stdin")
        reader.start()
        while not self._stop.wait(PUMP_INTERVAL):
            self._pump()
        self._shutdown()
        return 0

    def _ensure_default_schedule(self) -> None:
        """与 host.py 一致：首次启动默认注册「常驻定时」。"""
        try:
            from app.scheduler import api

            api.ensure_default_mode()
        except Exception as exc:  # noqa: BLE001 —— 注册失败不该拖垮启动
            print(f"调度任务初始化失败：{type(exc).__name__}: {exc}", file=sys.stderr)

    def _pump(self) -> None:
        events: list = []
        with self._work_lock:
            try:
                self.ops.pump()  # 转发浏览器工作线程的事件，和 Playwright 壳同一入口
            except Exception as exc:  # noqa: BLE001 —— 要报出来，静默吞掉就是界面卡死
                print(f"事件泵异常：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            events = self.bridge.drain()
        for event, data in events:
            self._write({"event": event, "data": data})

    def _shutdown(self) -> None:
        # 先把浏览器会话收掉，否则退出时会留下占着配置目录的 Chromium，
        # 下次「刷新登录信息」会被 SingletonLock 拒掉
        try:
            self.ops.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.ops.ai_chat.stop()
            self.ops.ai_chat.wait(3)
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    return StdioHost().serve()


if __name__ == "__main__":
    raise SystemExit(main())
