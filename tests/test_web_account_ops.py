"""app 网页界面：浏览器账号操作（AccountOperator）的单元测试。

用假 worker（不发真浏览器）验证会话状态机：
登录自动抓取判定、换账号保护、会话写入 profiles.json、
以及前端最后收到 saved 事件。同时覆盖 service 层把会话名单带进 get_config。
"""

from __future__ import annotations

import os
import queue
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SCHEDULER_BACKEND", "noop")
os.environ.setdefault("APP_SCHEDULE_AUTOREGISTER", "0")

from app.config import settings, profile_store
from app.browser.sessions import AccountOperator, BrowserSession
from app.web.bridge import Bridge
from app.web.service import Service


class FakeWorker:
    """假的 BrowserLoginWorker：命令记下来、事件放进队列由测试投喂。"""

    def __init__(self, profile_dir, fingerprint="", proxy=None):
        self.profile_dir = Path(profile_dir)
        self.fingerprint = fingerprint
        self.proxy = proxy
        self.events = queue.Queue()
        self.sent: list = []

    def start(self) -> None:
        pass

    def send(self, command, payload=None) -> None:
        self.sent.append((command, payload))

    def emit(self, kind, payload=None) -> None:
        self.events.put((kind, payload))


class AccountOperatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        # profiles.json 指到临时目录，不碰仓库里真实的对照表
        self._index_backup = profile_store.INDEX_FILE
        profile_store.INDEX_FILE = self.root / "profiles.json"
        # local.json 也指到临时目录（proxy_config 会读它）
        self._settings_backup = settings.SETTINGS_FILE
        settings.SETTINGS_FILE = self.root / "local.json"
        self.bridge = Bridge()
        self.factories: list = []

        def factory(**kwargs):
            worker = FakeWorker(profile_dir=kwargs["profile_dir"], fingerprint=kwargs.get("fingerprint", ""), proxy=kwargs.get("proxy"))
            self.factories.append(worker)
            return worker

        self.ops = AccountOperator(self.bridge, worker_factory=factory)

    def tearDown(self):
        profile_store.INDEX_FILE = self._index_backup
        settings.SETTINGS_FILE = self._settings_backup
        self.tmp.cleanup()

    def _drain(self) -> list:
        """一次性把桥里的事件全部取回，避免二次 drain 丢事件。"""
        return self.bridge.drain()

    def _collect(self) -> dict:
        """把桥里剩余事件按 kind 分组。"""
        events = self._drain()
        grouped: dict = {}
        for _, payload in events:
            kind = payload.get("kind")
            if kind in ("log", "status", "closed"):
                grouped.setdefault(kind, []).append(payload.get("data"))
            elif kind == "saved":
                grouped.setdefault("saved", []).append(payload.get("data"))
            elif kind == "grabbed":
                grouped.setdefault("grabbed", []).append(payload.get("data"))
        return grouped

    def _worker(self) -> FakeWorker:
        self.assertEqual(len(self.factories), 1)
        return self.factories[0]

    def test_login_start_creates_session_and_emits_logs(self):
        res = self.ops.login_start({"mode": "add"})
        self.assertTrue(res["ok"], res)
        session_id = res["session"]
        session = self.ops.sessions[session_id]
        self.assertEqual(session.mode, "login")
        self.assertEqual(session.profile_dir, self._worker().profile_dir)
        # worker 收到了 open 命令
        commands = [cmd for cmd, _ in self._worker().sent]
        self.assertIn("open", commands)
        # 桥上有 log（方式 / 配置目录 / 指纹）
        grouped = self._collect()
        logs = " | ".join(str(line) for line in grouped.get("log", []))
        self.assertIn("添加账号", logs)
        self.assertIn("配置目录", logs)

    def test_refresh_login_uses_existing_folder(self):
        profile_store.bind("abc123", "p123456789abc", nickname="测试用户")
        res = self.ops.login_start({"mode": "refresh", "unique_id": "abc123"})
        session = self.ops.sessions[res["session"]]
        self.assertEqual(session.folder, "p123456789abc")

    def test_probe_logged_in_triggers_auto_grab(self):
        res = self.ops.login_start({"mode": "add"})
        session = self.ops.sessions[res["session"]]
        worker = self._worker()
        # 先 open（opened 事件触发探针启动条件）
        worker.events.put(("opened", None))
        self.ops.pump()
        worker.events.put(("probe", {"running": True, "logged_in": True, "login_state": "LOGGED_IN", "detected": {"unique_id": "abc123", "nickname": "测试用户"}}))
        self.ops.pump()
        grabs = [p for cmd, p in worker.sent if cmd == "grab"]
        self.assertEqual(len(grabs), 1)
        # 添加账号不深判
        self.assertFalse(grabs[0]["deep_login"])

    def test_refresh_login_deep_login_true(self):
        profile_store.bind("abc123", "p123456789abc")
        res = self.ops.login_start({"mode": "refresh", "unique_id": "abc123"})
        session = self.ops.sessions[res["session"]]
        worker = self._worker()
        worker.events.put(("opened", None))
        self.ops.pump()
        worker.events.put(("probe", {"running": True, "logged_in": True, "login_state": "LOGGED_IN", "detected": {"unique_id": "abc123"}}))
        self.ops.pump()
        grabs = [p for cmd, p in worker.sent if cmd == "grab"]
        self.assertEqual(len(grabs), 1)
        self.assertTrue(grabs[0]["deep_login"])

    def test_refresh_switched_account_is_rejected(self):
        profile_store.bind("abc123", "p123456789abc", nickname="测试用户")
        res = self.ops.login_start({"mode": "refresh", "unique_id": "abc123"})
        session = self.ops.sessions[res["session"]]
        worker = self._worker()
        worker.events.put(("grabbed", {
            "cookies": [{"name": "sessionid"}], "logged_in": True, "login_state": "LOGGED_IN",
            "detected": {"unique_id": "OTHER999", "nickname": "别人"},
        }))
        self.ops.pump()
        grouped = self._collect()
        self.assertEqual(grouped.get("saved", []), [])  # 换账号不保存
        logs = " | ".join(str(line) for line in grouped.get("log", []))
        self.assertIn("与当前账号", logs)

    def test_valid_grab_saves_account_and_emits_saved(self):
        res = self.ops.login_start({"mode": "add"})
        session = self.ops.sessions[res["session"]]
        worker = self._worker()
        worker.events.put(("grabbed", {
            "cookies": [{"name": "sessionid"}], "logged_in": True, "login_state": "LOGGED_IN",
            "detected": {"unique_id": "abc123", "nickname": "测试用户"},
        }))
        self.ops.pump()
        grouped = self._collect()
        saved = grouped.get("saved", [])
        self.assertEqual(len(saved), 1)
        payload = saved[0]
        self.assertEqual(payload["kind"], "login")
        self.assertEqual(payload["mode"], "add")
        account = payload["account"]
        self.assertEqual(account["unique_id"], "abc123")
        self.assertEqual(account["username"], "测试用户")
        self.assertIn("sessionid", account["cookies"])
        # grabbed 透传时剥掉大字段
        grabbed = grouped.get("grabbed", [])
        if grabbed:
            self.assertNotIn("storage_state", grabbed[0])
            self.assertNotIn("local_storage", grabbed[0])
        # profiles.json 已绑定目录
        index = profile_store.load()
        self.assertIn("abc123", index)
        self.assertEqual(index["abc123"]["folder"], session.folder)

    def test_bad_grab_retries_then_stops_polling(self):
        res = self.ops.login_start({"mode": "add"})
        session = self.ops.sessions[res["session"]]
        worker = self._worker()
        worker.events.put(("opened", None))
        self.ops.pump()
        # 三次「抓回来了但没识别到抖音号」→ 每次 probe 都会再触发一次 grab
        for _attempt in range(3):
            # probe 触发自动抓
            worker.events.put(("probe", {"running": True, "logged_in": True, "login_state": "LOGGED_IN", "detected": {"unique_id": "abc123"}}))
            self.ops.pump()
            grabs = [p for cmd, p in worker.sent if cmd == "grab"]
            self.assertEqual(len(grabs), _attempt + 1)
            # 抓回来不合格（没抖音号）→ 重试判定
            worker.events.put(("grabbed", {
                "cookies": [{"name": "sessionid"}], "logged_in": True, "login_state": "LOGGED_IN",
                "detected": {},
            }))
            self.ops.pump()
        grouped = self._collect()
        statuses = [str(s) for s in grouped.get("status", [])]
        self.assertTrue(any("已停止自动重试" in s for s in statuses))
        logs = " | ".join(str(line) for line in grouped.get("log", []))
        self.assertIn("改为手动", logs)
        # auto 已关 → 之后再 probe 也不再自动抓
        grabs_before = len([c for c, _ in worker.sent if c == "grab"])
        worker.events.put(("probe", {"running": True, "logged_in": True, "login_state": "LOGGED_IN", "detected": {"unique_id": "abc123"}}))
        self.ops.pump()
        grabs_after = len([c for c, _ in worker.sent if c == "grab"])
        self.assertEqual(grabs_after, grabs_before)

    def test_conversations_done_writes_names_and_saved(self):
        profile_store.bind("abc123", "p123456789abc", nickname="测试用户")
        res = self.ops.conversations_start({"unique_id": "abc123"})
        self.assertTrue(res["ok"], res)
        session = self.ops.sessions[res["session"]]
        worker = self._worker()
        worker.events.put(("conversations", {"names": ["甲", "乙"], "stats": {"rounds": 3, "elapsed": 2.0, "hit_bottom": True}}))
        self.ops.pump()
        grouped = self._collect()
        saved = grouped.get("saved", [])
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["kind"], "conversations")
        self.assertEqual(saved[0]["names"], ["甲", "乙"])
        index = profile_store.load()
        self.assertEqual(index["abc123"]["conversations"], ["甲", "乙"])
        self.assertTrue(session.done)

    def test_conversations_required_existing_folder(self):
        # 未绑定目录就拉会话 → 拒绝
        with self.assertRaises(ValueError):
            self.ops.conversations_start({"unique_id": "nobody"})

    def test_worker_done_closes_session(self):
        res = self.ops.login_start({"mode": "add"})
        session = self.ops.sessions[res["session"]]
        worker = self._worker()
        # worker 正常结束 → done → _close_session（幂等）
        worker.events.put(("done", None))
        self.ops.pump()
        grouped = self._collect()
        self.assertEqual(len(grouped.get("closed", [])), 1)
        self.assertNotIn(session.session_id, self.ops.sessions)

    def test_shutdown_sends_command_and_closes(self):
        res = self.ops.login_start({"mode": "add"})
        session = self.ops.sessions[res["session"]]
        result = self.ops.shutdown({"session": session.session_id})
        self.assertTrue(result["ok"])
        commands = [cmd for cmd, _ in self._worker().sent]
        self.assertIn("shutdown", commands)
        # worker 之后报 done → 会话关闭
        self._worker().events.put(("done", None))
        self.ops.pump()
        grouped = self._collect()
        self.assertEqual(len(grouped.get("closed", [])), 1)

    def test_second_flow_on_same_profile_hands_over(self):
        # 同一个配置目录开第二个浏览器会被 Chromium 的 SingletonLock 拒掉。
        # 多账号管理里用户反复点开账号：新浏览器接管目录，旧的自动交班关闭，
        # 不留进程、不占资源 —— 而不是报错打断操作。
        profile_store.bind("uid_a", "paaaaaaaaaaaa", nickname="A")
        first = self.ops.login_start({"mode": "refresh", "unique_id": "uid_a"})
        second = self.ops.conversations_start({"unique_id": "uid_a"})
        self.assertTrue(second["ok"])
        self.assertNotEqual(first["session"], second["session"])
        # 第一个 worker（旧登录会话）收到 shutdown，第二个收到 open
        self.assertEqual([cmd for cmd, _ in self.factories[0].sent], ["open", "shutdown"])
        self.assertEqual([cmd for cmd, _ in self.factories[1].sent], ["open"])
        self.assertNotIn(first["session"], self.ops.sessions, "交班后的旧会话要被摘除")
        # 前端收到旧会话的 closed 事件（弹层随之关闭）与交接说明
        events = self.bridge.drain()
        kinds = [payload.get("kind") for _, payload in events]
        self.assertIn("closed", kinds)

    def test_error_event_closes_session_and_frees_profile(self):
        profile_store.bind("uid_b", "pbbbbbbbbbbbb", nickname="B")
        res = self.ops.conversations_start({"unique_id": "uid_b"})
        session = self.ops.sessions[res["session"]]
        self.factories[-1].events.put(("error", "浏览器起不来"))
        self.ops.pump()
        self.assertTrue(session.closed, "出错后会话必须收摊，否则 profile 一直被占")
        self.assertNotIn(res["session"], self.ops.sessions)
        # 收摊之后同一账号可以再试
        self.assertTrue(self.ops.conversations_start({"unique_id": "uid_b"})["ok"])

    def test_multiple_accounts_have_concurrent_sessions(self):
        """多账号管理：不同账号的浏览器会话同时在线（各用各的配置目录）。"""
        profile_store.bind("uid_a", "paaaaaaaaaaaa", nickname="A")
        profile_store.bind("uid_b", "pbbbbbbbbbbbb", nickname="B")
        ra = self.ops.login_start({"mode": "refresh", "unique_id": "uid_a"})
        rb = self.ops.login_start({"mode": "refresh", "unique_id": "uid_b"})
        self.assertIn(ra["session"], self.ops.sessions)
        self.assertIn(rb["session"], self.ops.sessions)
        # 两个会话各占一个目录，互不挤掉对方
        self.assertNotEqual(self.ops.sessions[ra["session"]].folder,
                            self.ops.sessions[rb["session"]].folder)
        self.assertEqual(len(self.factories), 2)
        for worker in self.factories:
            self.assertEqual([cmd for cmd, _ in worker.sent], ["open"])

    def test_handover_closes_old_session_and_reuses_folder(self):
        """交接：新开浏览器后旧会话关闭、目录被接管、前端收到说明。"""
        profile_store.bind("uid_c", "pcccccccccccc", nickname="C")
        first = self.ops.login_start({"mode": "refresh", "unique_id": "uid_c"})
        old_worker = self.factories[0]
        # 同一账号再开一次（用户重开账号窗口）
        second = self.ops.login_start({"mode": "refresh", "unique_id": "uid_c"})
        # 旧 worker 收到 shutdown（浏览器/隧道/线程全部收干净），不再占资源
        self.assertIn("shutdown", [cmd for cmd, _ in old_worker.sent])
        # 新会话接管同一目录
        self.assertEqual(self.ops.sessions[second["session"]].folder, "pcccccccccccc")
        self.assertNotIn(first["session"], self.ops.sessions)
        # 前端收到 closed + 交接 log
        events = self.bridge.drain()
        kinds = [payload.get("kind") for _, payload in events]
        self.assertIn("closed", kinds)
        logs = [str(p.get("data")) for _, p in events if p.get("kind") == "log"]
        self.assertTrue(any("自动关闭" in line for line in logs))



class ServiceConversationsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env_file = self.root / ".env"
        self._index_backup = profile_store.INDEX_FILE
        profile_store.INDEX_FILE = self.root / "profiles.json"
        self._settings_backup = settings.SETTINGS_FILE
        settings.SETTINGS_FILE = self.root / "local.json"

    def tearDown(self):
        profile_store.INDEX_FILE = self._index_backup
        settings.SETTINGS_FILE = self._settings_backup
        self.tmp.cleanup()

    def test_save_then_get_config_attaches_conversations_and_folder(self):
        profile_store.bind("abc123", "p123456789abc", nickname="测试用户")
        profile_store.set_conversations("abc123", ["甲", "乙"])
        # 复用同一个 Service 实例的读写路径
        service = Service(self.env_file)
        service.save_config({
            "config": {
                "run_time": "09:00:00", "tz": "Asia/Shanghai",
                "message_template": "x", "hitokoto_types": ["文学"],
                "accounts": [
                    {"username": "测试用户", "unique_id": "abc123", "cookies": "[]", "targets": []}
                ],
            },
        })
        data = service.get_config()
        account = data["config"]["accounts"][0]
        self.assertEqual(account["conversations"], ["甲", "乙"])
        self.assertTrue(account["conversations_at"])
        self.assertEqual(account["profile_folder"], "p123456789abc")
        # 目录与指纹也带上了
        saved_again = Service(self.env_file).get_config()
        self.assertEqual(saved_again["config"]["accounts"][0]["conversations"], ["甲", "乙"])


    def test_bind_keeps_previously_fetched_conversations(self):
        # 刷新登录信息不该把之前拉好的会话名单抹掉
        profile_store.bind("uid_c", "pccccccccccccc", nickname="C")
        profile_store.set_conversations("uid_c", ["好友A", "好友B"], folder="pccccccccccccc")
        profile_store.bind("uid_c", "pccccccccccccc", nickname="C")
        record = profile_store.record_for(profile_store.load(), "uid_c")
        self.assertEqual(record.get("conversations"), ["好友A", "好友B"])


if __name__ == "__main__":
    unittest.main()


class DedicatedBrowserTests(AccountOperatorTests):
    """一个账号 = 一个专属指纹浏览器。

    browser_open 打开的是该账号自己的配置目录 + 固定指纹（与任务执行同源）；
    多账号并发互不干扰；同一账号重复打开自动交接；关闭只走用户操作。
    继承 AccountOperatorTests 的 setUp/tearDown（同一套假 worker 基建）。
    """

    def test_browser_open_requires_existing_folder(self):
        with self.assertRaises(ValueError) as ctx:
            self.ops.browser_open({"unique_id": "nobody"})
        self.assertIn("自己的浏览器", str(ctx.exception))

    def test_browser_open_uses_dedicated_folder_and_fingerprint(self):
        profile_store.bind("uid_d", "pdddddddddddd", nickname="D")
        # profiles.json 里的指纹是权威来源
        profile_store.ensure_fingerprint("uid_d", "pdddddddddddd", fallback="")
        fingerprint = profile_store.record_for(profile_store.load(), "uid_d")["fingerprint"]

        res = self.ops.browser_open({"unique_id": "uid_d"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "browser")
        self.assertEqual(res["folder"], "pdddddddddddd")
        self.assertEqual(res["fingerprint"], fingerprint)
        session = self.ops.sessions[res["session"]]
        # 不自动抓取：browser 会话是纯人工使用，探针轮询关闭
        self.assertFalse(session.auto)
        self.assertEqual(session.mode, "browser")

    def test_multiple_accounts_open_browsers_concurrently(self):
        """多账号同时各开各的专属浏览器，目录/指纹互不相同。"""
        profile_store.bind("uid_x", "pxxxxxxxxxxxx", nickname="X")
        profile_store.bind("uid_y", "pyyyyyyyyyyyy", nickname="Y")
        ra = self.ops.browser_open({"unique_id": "uid_x"})
        rb = self.ops.browser_open({"unique_id": "uid_y"})
        self.assertIn(ra["session"], self.ops.sessions)
        self.assertIn(rb["session"], self.ops.sessions)
        self.assertNotEqual(ra["folder"], rb["folder"])
        # 两个 worker 都只收到 open（谁也没挤掉谁）
        for worker in self.factories:
            self.assertEqual([cmd for cmd, _ in worker.sent], ["open"])

    def test_reopen_same_account_hands_over(self):
        """同一账号重复打开专属浏览器：旧的自动交接关闭，不留进程。"""
        profile_store.bind("uid_w", "pwwwwwwwwwwww", nickname="W")
        first = self.ops.browser_open({"unique_id": "uid_w"})
        second = self.ops.browser_open({"unique_id": "uid_w"})
        self.assertIn("shutdown", [cmd for cmd, _ in self.factories[0].sent])
        self.assertNotIn(first["session"], self.ops.sessions)
        self.assertEqual(self.ops.sessions[second["session"]].folder, "pwwwwwwwwwwww")
