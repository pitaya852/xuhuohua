"""系统任务后端：把「注册 / 卸载 / 查询」抽象成各平台实现。

- Windows：定时用 schtasks（动作是隐藏 VBS），开机用「启动」文件夹里的 VBS（免管理员）。
- Linux：用户级 crontab（`M H * * *` / `@reboot`），免 root。
- macOS：用户级 launchd（~/Library/LaunchAgents），免 root。
- Noop：测试 / 干跑用，不碰系统。

测试可用环境变量 SCHEDULER_BACKEND=noop，或直接构造实例。
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from app import paths
from app.scheduler import core
from app.util import no_window_kwargs


def _default_run(args, input_text=None):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        input=input_text,
        **no_window_kwargs(),
    )


# ---------------------------------------------------------------------------
# 接口
# ---------------------------------------------------------------------------
class Backend:
    """把「注册/卸载/查询」一个系统任务抽象出来。"""

    name = "base"

    def available(self) -> tuple:
        """返回 (是否可用, 不可用原因)。"""
        return True, ""

    def install(self, *, name: str, mode: str, run_time: str, launcher) -> None:
        """注册任务。mode 为 'scheduled'（每天定点）或 'boot'（开机/登录）。"""
        raise NotImplementedError

    def uninstall(self, *, name: str) -> bool:
        """卸载任务，返回是否真的删掉了。任务不存在也当成功（幂等）。"""
        raise NotImplementedError

    def status(self, *, name: str, mode: str = "") -> dict:
        """返回 {'installed': bool, 'detail': str}。mode 用于区分后端机制。"""
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------
class WindowsBackend(Backend):
    """定时：schtasks + 隐藏 VBS；开机：启动文件夹里的隐藏 VBS。"""

    name = "windows-schtasks"

    def __init__(self, runner=None) -> None:
        self._run = runner or _default_run

    def available(self) -> tuple:
        if os.name != "nt":
            return False, "当前不是 Windows"
        if shutil.which("schtasks") is None:
            return False, "找不到 schtasks.exe"
        return True, ""

    # -- 路径 -------------------------------------------------------------
    def startup_dir(self) -> Path:
        appdata = os.environ.get("APPDATA")
        if not appdata:
            raise RuntimeError("找不到 APPDATA，无法定位启动文件夹")
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"

    def boot_vbs(self, name: str) -> Path:
        return self.startup_dir() / f"{name}.vbs"

    def task_vbs(self) -> Path:
        return paths.SCHEDULER_DIR / "run_task.vbs"

    # -- 命令（纯函数，便于单测） ----------------------------------------
    def build_scheduled_command(self, *, name: str, run_time: str, vbs) -> list:
        return [
            "schtasks", "/Create", "/F",
            "/TN", name,
            "/TR", f'wscript.exe "{vbs}"',
            "/SC", "DAILY", "/ST", run_time,
        ]

    # -- 安装 / 卸载 / 状态 ----------------------------------------------
    def install(self, *, name: str, mode: str, run_time: str, launcher) -> None:
        if mode == "scheduled":
            # 定点执行：走 run-if-due --force —— 每次都跑，同时记录执行历史
            vbs = core.write_vbs(
                launcher, self.task_vbs(), launcher.scheduler_argv("run-if-due", "--force")
            )
            result = self._run(
                self.build_scheduled_command(name=name, run_time=run_time, vbs=vbs)
            )
            if result.returncode != 0:
                raise RuntimeError(
                    f"注册计划任务失败（{name}）："
                    f"{(result.stderr or result.stdout or '').strip()}"
                )
        elif mode == "boot":
            core.write_vbs(launcher, self.boot_vbs(name), launcher.scheduler_argv("run-if-due"))
        else:
            raise ValueError(f"Windows 后端不支持的模式：{mode!r}")

    def uninstall(self, *, name: str) -> bool:
        result = self._run(["schtasks", "/Delete", "/TN", name, "/F"])
        targets = [self.task_vbs()]
        try:
            targets.append(self.boot_vbs(name))
        except Exception:
            pass
        for path in targets:
            try:
                path.unlink()
            except OSError:
                pass
        return result.returncode == 0

    def status(self, *, name: str, mode: str = "") -> dict:
        if mode == "boot":
            try:
                path = self.boot_vbs(name)
            except Exception:
                return {"installed": False, "detail": ""}
            return {"installed": path.is_file(), "detail": str(path)}
        result = self._run(["schtasks", "/Query", "/TN", name])
        detail = (result.stdout or result.stderr or "").strip()
        return {"installed": result.returncode == 0, "detail": detail}


# ---------------------------------------------------------------------------
# Linux
# ---------------------------------------------------------------------------
class LinuxBackend(Backend):
    """用户级 crontab：scheduled = `M H * * *`，boot = `@reboot`。

    用注释 marker 做幂等：安装时先按 marker 过滤掉旧行再追加；卸载同理。
    """

    name = "linux-crontab"

    def __init__(self, runner=None) -> None:
        self._run = runner or _default_run

    def available(self) -> tuple:
        if os.name == "nt":
            return False, "当前不是 Linux/macOS"
        if shutil.which("crontab") is None:
            return False, "找不到 crontab（未安装 cron）"
        return True, ""

    @staticmethod
    def marker(name: str) -> str:
        return f"# {name}"

    def build_line(self, *, name: str, mode: str, run_time: str, wrapper) -> str:
        cmd = shlex.quote(str(wrapper))
        marker = self.marker(name)
        if mode == "scheduled":
            hour, _, minute = run_time.partition(":")
            return f"{int(minute)} {int(hour)} * * * {cmd} {marker}"
        if mode == "boot":
            return f"@reboot {cmd} {marker}"
        raise ValueError(f"Linux 后端不支持的模式：{mode!r}")

    def _read_crontab(self) -> str:
        result = self._run(["crontab", "-l"])
        return result.stdout if result.returncode == 0 else ""

    def _write_crontab(self, text: str) -> None:
        result = self._run(["crontab", "-"], input_text=text)
        if result.returncode != 0:
            raise RuntimeError(
                f"写入 crontab 失败：{(result.stderr or result.stdout or '').strip()}"
            )

    def _strip(self, text: str, name: str) -> list:
        marker = self.marker(name)
        return [line for line in text.splitlines() if marker not in line]

    def install(self, *, name: str, mode: str, run_time: str, launcher) -> None:
        if mode == "scheduled":
            # 定点执行：走 run-if-due --force —— 每次都跑，同时记录执行历史
            wrapper = core.write_sh(
                launcher,
                paths.SCHEDULER_DIR / "run_task.sh",
                launcher.scheduler_argv("run-if-due", "--force"),
            )
        elif mode == "boot":
            wrapper = core.write_sh(
                launcher,
                paths.SCHEDULER_DIR / "run_if_due.sh",
                launcher.scheduler_argv("run-if-due"),
            )
        else:
            raise ValueError(f"Linux 后端不支持的模式：{mode!r}")

        lines = self._strip(self._read_crontab(), name)
        lines.append(self.build_line(name=name, mode=mode, run_time=run_time, wrapper=wrapper))
        self._write_crontab("\n".join(lines) + "\n")

    def uninstall(self, *, name: str) -> bool:
        original = self._read_crontab()
        lines = self._strip(original, name)
        if lines == original.splitlines():
            return False
        self._write_crontab("\n".join(lines) + ("\n" if lines else ""))
        return True

    def status(self, *, name: str, mode: str = "") -> dict:
        marker = self.marker(name)
        text = self._read_crontab()
        for line in text.splitlines():
            if marker in line:
                return {"installed": True, "detail": line.strip()}
        return {"installed": False, "detail": ""}


# ---------------------------------------------------------------------------
# macOS
# ---------------------------------------------------------------------------
class MacOSBackend(Backend):
    """用户级 launchd：scheduled = StartCalendarInterval 每日定点，boot = 登录时 RunAtLoad。

    不用 cron：macOS 自带的 Vixie cron 不保证支持 @reboot，而且 cron 守护进程受 TCC
    限制，读不到「文档 / 桌面 / 下载」等受保护目录里的项目 —— 表现是 crontab 行明明
    在，任务却永远不跑，界面上一切正常。launchd 的用户 Agent 跑在登录会话里，没这个问题。
    """

    name = "macos-launchd"
    LABEL_PREFIX = "com.douyinsparkflow"

    def __init__(self, runner=None) -> None:
        self._run = runner or _default_run

    def available(self) -> tuple:
        if sys.platform != "darwin":
            return False, "当前不是 macOS"
        if shutil.which("launchctl") is None:
            return False, "找不到 launchctl"
        try:
            self.agents_dir().mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"LaunchAgents 目录不可写：{exc}"
        return True, ""

    # -- 路径与命名 --------------------------------------------------------
    @staticmethod
    def agents_dir() -> Path:
        return Path.home() / "Library" / "LaunchAgents"

    @staticmethod
    def _domain() -> str:
        return f"gui/{os.getuid()}"

    @classmethod
    def label(cls, name: str) -> str:
        """任务名 -> launchd 标签（同时是 plist 文件名，必须是 ASCII）。"""
        slug = re.sub(r"[^A-Za-z0-9._-]", "", str(name or ""))
        if not slug:
            # 中文任务名等非 ASCII 情况：退回稳定摘要，保证同名可幂等卸载
            slug = hashlib.sha1(str(name or "").encode("utf-8")).hexdigest()[:12]
        return f"{cls.LABEL_PREFIX}.{slug}"

    def plist_path(self, name: str) -> Path:
        return self.agents_dir() / f"{self.label(name)}.plist"

    # -- plist（纯函数，便于单测） ----------------------------------------
    def build_plist(self, *, name: str, mode: str, run_time: str, wrapper) -> dict:
        payload = {
            "Label": self.label(name),
            "ProgramArguments": ["/bin/sh", str(wrapper)],
            "RunAtLoad": mode == "boot",
            # launchd 给的 PATH 很窄，显式写系统默认值，行为可预期
            "EnvironmentVariables": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
        }
        if mode == "scheduled":
            hour, _, minute = str(run_time).partition(":")
            payload["StartCalendarInterval"] = {"Hour": int(hour), "Minute": int(minute)}
        return payload

    # -- 安装 / 卸载 / 状态 ------------------------------------------------
    def install(self, *, name: str, mode: str, run_time: str, launcher) -> None:
        if mode == "scheduled":
            wrapper = core.write_sh(
                launcher,
                paths.SCHEDULER_DIR / "run_task.sh",
                launcher.scheduler_argv("run-if-due", "--force"),
            )
        elif mode == "boot":
            wrapper = core.write_sh(
                launcher,
                paths.SCHEDULER_DIR / "run_if_due.sh",
                launcher.scheduler_argv("run-if-due"),
            )
        else:
            raise ValueError(f"macOS 后端不支持的模式：{mode!r}")

        path = self.plist_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            plistlib.dump(self.build_plist(name=name, mode=mode, run_time=run_time, wrapper=wrapper), fh)

        # 先 bootout 再 bootstrap：改了执行时间时，只 bootstrap 不会替换已加载的旧定义
        self._run(["launchctl", "bootout", self._domain(), self.label(name)])
        if mode == "boot":
            # RunAtLoad 在 bootstrap 的当下就会执行一次 —— 选「开机执行」不该顺手跑一轮。
            # 只落 plist：登录时 launchd 会自己扫 ~/Library/LaunchAgents 并加载，
            # 语义正好是「下次开机/登录后执行」。
            return
        result = self._run(["launchctl", "bootstrap", self._domain(), str(path)])
        if result.returncode != 0:
            # 老系统没有 bootstrap 子命令，退回 load -w
            result = self._run(["launchctl", "load", "-w", str(path)])
        if result.returncode != 0:
            raise RuntimeError(
                f"注册 launchd 任务失败（{self.label(name)}）："
                f"{(result.stderr or result.stdout or '').strip()}"
            )

    def uninstall(self, *, name: str) -> bool:
        path = self.plist_path(name)
        existed = path.is_file()
        self._run(["launchctl", "bootout", self._domain(), self.label(name)])
        if existed:
            try:
                path.unlink()
            except OSError:
                pass
        return existed

    def status(self, *, name: str, mode: str = "") -> dict:
        path = self.plist_path(name)
        if not path.is_file():
            return {"installed": False, "detail": ""}
        loaded = (
            self._run(["launchctl", "print", f"{self._domain()}/{self.label(name)}"]).returncode == 0
        )
        return {"installed": True, "detail": f"{path}（{'已加载' if loaded else '未加载，重启后生效'}）"}


# ---------------------------------------------------------------------------
# Noop（测试 / 干跑）
# ---------------------------------------------------------------------------
class NoopBackend(Backend):
    name = "noop"

    def __init__(self) -> None:
        self.installed: dict | None = None

    def available(self) -> tuple:
        return True, ""

    def install(self, *, name: str, mode: str, run_time: str, launcher) -> None:
        self.installed = {
            "name": name,
            "mode": mode,
            "run_time": run_time,
            "launcher": str(launcher),
        }

    def uninstall(self, *, name: str) -> bool:
        existed = self.installed is not None
        self.installed = None
        return existed

    def status(self, *, name: str, mode: str = "") -> dict:
        installed = bool(self.installed and self.installed.get("name") == name)
        return {"installed": installed, "detail": ""}


# ---------------------------------------------------------------------------
# 选择
# ---------------------------------------------------------------------------
def get_backend() -> Backend:
    forced = os.getenv("SCHEDULER_BACKEND", "").strip().lower()
    if forced == "noop":
        return NoopBackend()
    if forced == "windows":
        return WindowsBackend()
    if forced == "linux":
        return LinuxBackend()
    if forced == "macos":
        return MacOSBackend()
    if os.name == "nt":
        return WindowsBackend()
    if sys.platform == "darwin":
        return MacOSBackend()
    return LinuxBackend()
