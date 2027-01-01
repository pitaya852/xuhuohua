"""好友条目（名字 + 抖音号）回归测试。

「一键获取好友列表」要把每个会话的抖音号一并落盘，目标好友才能按抖音号
精确匹配（撞名的备注 / 昵称不再互相干扰）。这里覆盖 profiles.json 的
friends 字段读写、worker 的条目折叠，以及 tasks 端的目标拆分。
火花徽标（一键获取正在续火花的好友）的采集与分路也在这里。
"""
import unittest
from unittest.mock import Mock, patch

from app.config import profile_store
from app.browser.worker import _friend_entry


class FriendEntryTests(unittest.TestCase):
    def test_friend_entry_keeps_douyin_id(self):
        entry = _friend_entry({"display": "好友A", "douyin_id": "douyin_a",
                               "uid": "10000000000000001", "sec_uid": "MS4wLjABAAAAx",
                               "is_group": False})
        self.assertEqual(entry, {
            "display": "好友A", "douyin_id": "douyin_a",
            "uid": "10000000000000001", "sec_uid": "MS4wLjABAAAAx",
            "is_group": False,
        })

    def test_friend_entry_carries_uid(self):
        """uid 是续火花匹配的标准身份，条目必须携带。"""
        entry = _friend_entry({"display": "好友U", "douyin_id": "douyin_u", "uid": "98765432101234567"})
        self.assertEqual(entry["uid"], "98765432101234567")

    def test_friend_entry_group_has_no_douyin_id(self):
        entry = _friend_entry({"display": "某群聊", "douyin_id": "", "is_group": True})
        self.assertTrue(entry["is_group"])

    def test_friend_entry_rejects_uid_masquerading_as_douyin_id(self):
        """uid 是 17 位内部 id，绝不能串进 douyin_id 字段。"""
        entry = _friend_entry({"display": "好友B", "douyin_id": "10000000000000001",
                               "uid": "10000000000000001", "is_group": False})
        self.assertEqual(entry["douyin_id"], "")

    def test_friend_entry_empty_display_is_skipped(self):
        self.assertEqual(_friend_entry({"display": "", "douyin_id": "x"}), {})


class SparkBadgeTests(unittest.TestCase):
    """火花徽标采集：JS_COLLECT 产出的 spark_badge 只透传成布尔，不做加工。"""

    def test_read_window_passes_spark_badge(self):
        from core.douyin_im import DouyinIM

        im = object.__new__(DouyinIM)
        im.page = Mock()
        im.page.evaluate.return_value = [
            {"convId": "0:1:111:222", "title": "好友A", "sparkBadge": True,
             "uid": "222", "secUid": None, "shortId": None, "type": 2,
             "participantCount": None, "unread": None, "isMuted": False,
             "isCurrent": False, "dataIndex": 0, "index": 0, "fromFiber": True},
        ]
        im._state = {"user_id": "111"}
        rows = im._read_window()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["spark_badge"])

    def test_missing_spark_field_is_false(self):
        from core.douyin_im import DouyinIM

        im = object.__new__(DouyinIM)
        im.page = Mock()
        im.page.evaluate.return_value = [
            {"convId": "0:1:111:333", "title": "好友C", "uid": "333",
             "secUid": None, "shortId": None, "type": 2,
             "participantCount": None, "unread": None, "isMuted": False,
             "isCurrent": False, "dataIndex": 0, "index": 0, "fromFiber": True},
        ]
        im._state = {"user_id": "111"}
        rows = im._read_window()
        self.assertFalse(rows[0]["spark_badge"])

    def test_iter_fold_conversations_reads_and_joins(self):
        """折叠组枚举：读当前渲染条目、合并监听资料、产出与主列表一致的形状。"""
        from core.douyin_im import DouyinIM

        im = object.__new__(DouyinIM)
        im.page = Mock()
        im.page.evaluate.return_value = [
            {"convId": "0:1:111:444", "title": "折叠好友", "sparkBadge": True,
             "uid": "444", "secUid": None, "shortId": None, "type": 2,
             "participantCount": None, "unread": None, "isMuted": False,
             "isCurrent": False, "dataIndex": None, "index": 0, "fromFiber": True},
        ]
        im._state = {"user_id": "111"}
        # _join 需要监听表；返回空 dict 让 display 走 title
        im.mon = Mock()
        im.mon.by_uid.return_value = {}
        im.mon.by_sec_uid.return_value = {}

        items = list(im.iter_fold_conversations())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["display"], "折叠好友")
        self.assertTrue(items[0]["spark_badge"])


def _bare_worker():
    """构造一个不启动浏览器的 BrowserLoginWorker（字段全部就位）。"""
    import queue
    import threading

    from app.browser.worker import BrowserLoginWorker

    worker = BrowserLoginWorker.__new__(BrowserLoginWorker)
    worker.profile_dir = None
    worker.headless = True
    worker.fingerprint = ""
    worker.proxy = {}
    worker.tunnel = None
    worker.commands = queue.Queue()
    worker.export_stop = threading.Event()
    worker.events = queue.Queue()
    worker.ctx = None
    worker.page = None
    worker.mon = None
    worker.self_profile = None
    worker.self_status = None
    worker.self_error = ""
    worker._interceptors_ready = False
    worker.custom_page = False
    return worker


def _status_ready():
    from core.douyin_im import STATUS_READY

    return STATUS_READY


def _conv_item(display, douyin_id, uid, *, spark=False):
    """构造一条与 JS_COLLECT/_join 输出形状一致的会话项。"""
    return {
        "conv_id": f"0:1:1:{uid}", "display": display, "douyin_id": douyin_id,
        "uid": uid, "sec_uid": None, "title": display, "is_group": False,
        "unread": None, "is_muted": False, "is_current": False,
        "data_index": 0, "dom_index": 0, "from_fiber": True,
        "spark_badge": spark,
    }


class FriendStoreTests(unittest.TestCase):
    def setUp(self):
        import tempfile, os
        from pathlib import Path
        self._tmp = tempfile.TemporaryDirectory()
        old = profile_store.INDEX_FILE
        self._old_index = old
        profile_store.INDEX_FILE = Path(self._tmp.name) / "profiles.json"

    def tearDown(self):
        profile_store.INDEX_FILE = self._old_index
        self._tmp.cleanup()

    def test_set_friends_roundtrip(self):
        profile_store.set_friends("uid_a", [
            {"display": "好友A", "douyin_id": "douyin_a", "is_group": False},
            {"display": "好友A", "douyin_id": "douyin_a"},  # 重复项要被去掉
            {"display": "", "douyin_id": "x"},              # 空名字要被去掉
        ], folder="pccccccccccccc")
        friends = profile_store.friends_for(profile_store.load(), "uid_a")
        self.assertEqual(friends, [{
            "display": "好友A", "douyin_id": "douyin_a",
            "uid": "", "sec_uid": "", "is_group": False,
        }])
        # conversations 同步得到纯名字清单（老字段保持兼容）
        self.assertEqual(profile_store.conversations_for(profile_store.load(), "uid_a"), ["好友A"])

    def test_bind_keeps_friends(self):
        profile_store.set_friends("uid_b", [{"display": "好友B", "douyin_id": "douyin_b"}],
                                  folder="pbbbbbbbbbbbbb")
        profile_store.bind("uid_b", "pnewfolder", nickname="昵称B")
        record = profile_store.record_for(profile_store.load(), "uid_b")
        self.assertEqual(record["folder"], "pnewfolder")
        self.assertEqual([f["douyin_id"] for f in record["friends"]], ["douyin_b"])

    def test_set_spark_friends_is_subset_view(self):
        """火花名单独立存取：写 spark_friends 不覆盖 friends 全量。"""
        profile_store.set_friends("uid_d", [
            {"display": "好友D1", "douyin_id": "douyin_d1"},
            {"display": "好友D2", "douyin_id": "douyin_d2"},
        ], folder="pddddddddddddd")
        profile_store.set_spark_friends("uid_d", [{"display": "好友D1", "douyin_id": "douyin_d1"}])
        record = profile_store.record_for(profile_store.load(), "uid_d")
        self.assertEqual([f["display"] for f in record["friends"]], ["好友D1", "好友D2"])
        self.assertEqual([f["display"] for f in record["spark_friends"]], ["好友D1"])
        self.assertTrue(record.get("spark_friends_at"))
        # bind 不丢火花名单
        profile_store.bind("uid_d", "pnewfolder2", nickname="昵称D")
        record = profile_store.record_for(profile_store.load(), "uid_d")
        self.assertEqual([f["douyin_id"] for f in record["spark_friends"]], ["douyin_d1"])

    def test_spark_friends_for_legacy_records(self):
        profile_store.bind("uid_e", "peeeeeeeeeeeee1", nickname="旧账号")
        self.assertEqual(profile_store.spark_friends_for(profile_store.load(), "uid_e"), [])

    def test_legacy_records_have_no_friends(self):
        profile_store.bind("uid_c", "pcccccccccccc1", nickname="旧账号")
        self.assertEqual(profile_store.friends_for(profile_store.load(), "uid_c"), [])


class TargetSplitTests(unittest.TestCase):
    """core.tasks._normalize_targets：界面目标拆分 + 从好友条目对照 uid。"""

    def test_split_paired_target(self):
        from core.tasks import _normalize_targets
        out = _normalize_targets(["好友A (douyin_a)"])
        self.assertEqual(out, [{
            "display": "好友A", "douyin_id": "douyin_a",
            "uid": "", "sec_uid": "", "original": "好友A (douyin_a)",
        }])

    def test_plain_names_pass_through(self):
        from core.tasks import _normalize_targets
        out = _normalize_targets(["好友A", "10000000000000001"])
        self.assertEqual(out, [
            {"display": "好友A", "douyin_id": "", "uid": "", "sec_uid": "", "original": "好友A"},
            {"display": "10000000000000001", "douyin_id": "", "uid": "", "sec_uid": "",
             "original": "10000000000000001"},
        ])

    def test_duplicate_targets_collapse(self):
        from core.tasks import _normalize_targets
        out = _normalize_targets(["好友A (douyin_a)", "好友A", "好友A (douyin_a)"])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["douyin_id"], "douyin_a")

    def test_friend_entries_attach_uid(self):
        """好友条目里有 uid 时，目标要对照出 uid —— 匹配的标准身份。"""
        from core.tasks import _normalize_targets
        friends = [{
            "display": "好友A", "douyin_id": "douyin_a",
            "uid": "10000000000000001", "sec_uid": "MS4wLjABx", "is_group": False,
        }]
        out = _normalize_targets(["好友A (douyin_a)"], friends)
        self.assertEqual(out[0]["uid"], "10000000000000001")
        self.assertEqual(out[0]["sec_uid"], "MS4wLjABx")

    def test_friend_entries_match_by_douyin_id(self):
        """手输的纯抖音号也能对照出 uid。"""
        from core.tasks import _normalize_targets
        friends = [{"display": "好友A", "douyin_id": "douyin_a",
                    "uid": "10000000000000002", "sec_uid": "", "is_group": False}]
        out = _normalize_targets(["douyin_a"], friends)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["uid"], "10000000000000002")

    def test_without_friends_still_works(self):
        """没有好友条目（纯 .env 环境）时退回旧形态，不报错。"""
        from core.tasks import _normalize_targets
        out = _normalize_targets(["好友A (douyin_a)"])
        self.assertEqual(out[0]["douyin_id"], "douyin_a")
        self.assertEqual(out[0]["uid"], "")


if __name__ == "__main__":
    unittest.main()


class WorkerScanTests(unittest.TestCase):
    """「一键获取好友列表 / 正在续火花」扫描的折叠组补扫与分路上报。"""

    def test_worker_keeps_spark_friends_separate(self):
        """spark_only 扫描把火花好友与全量分开上报。"""
        import queue

        from app.browser.worker import BrowserLoginWorker

        worker = _bare_worker()
        im = Mock()
        im.wait_ready.return_value = {"status": _status_ready()}
        im.iter_conversations.return_value = iter([
            _conv_item("火花好友", "douyin_x", "2", spark=True),
            _conv_item("普通好友", "douyin_y", "3", spark=False),
        ])
        im.last_scan = {}
        im.fold_groups.return_value = {}
        im.iter_fold_conversations.return_value = iter([])

        with patch("core.douyin_im.DouyinIM", return_value=im), \
             patch.object(BrowserLoginWorker, "is_running", return_value=True):
            worker._conversations_scan(spark_only=True)

        while True:
            try:
                kind, payload = worker.events.get_nowait()
            except queue.Empty:
                break
            if kind == "spark_friends":
                self.assertEqual([f["display"] for f in payload["friends"]], ["火花好友"])
                self.assertEqual(payload["total"], 2)
                self.assertEqual([f["display"] for f in payload["all_friends"]],
                                 ["火花好友", "普通好友"])

    def test_worker_merges_fold_conversations_into_full_list(self):
        """折叠组补扫：刚续过火花的好友只出现在折叠组里，也要进全量名单。"""
        import queue

        from app.browser.worker import BrowserLoginWorker

        worker = _bare_worker()
        im = Mock()
        im.wait_ready.return_value = {"status": _status_ready()}
        im.iter_conversations.return_value = iter([
            _conv_item("主列表好友", "douyin_a", "2", spark=False),
        ])
        im.last_scan = {}
        im.fold_groups.return_value = {}
        im.iter_fold_conversations.return_value = iter([
            _conv_item("刚续火花好友", "douyin_z", "4", spark=True),
        ])

        with patch("core.douyin_im.DouyinIM", return_value=im), \
             patch.object(BrowserLoginWorker, "is_running", return_value=True):
            worker._conversations_scan(spark_only=False)

        while True:
            try:
                kind, payload = worker.events.get_nowait()
            except queue.Empty:
                break
            if kind == "conversations":
                self.assertEqual(
                    [f["display"] for f in payload["friends"]],
                    ["主列表好友", "刚续火花好友"],
                )
                self.assertEqual(payload["stats"]["fold_added"], 1)

    def test_worker_spark_scan_includes_fold_friends(self):
        """spark_only 扫描：折叠组里带火花徽标的好友也要进火花名单。"""
        import queue

        from app.browser.worker import BrowserLoginWorker

        worker = _bare_worker()
        im = Mock()
        im.wait_ready.return_value = {"status": _status_ready()}
        im.iter_conversations.return_value = iter([
            _conv_item("主列表好友", "douyin_a", "2", spark=False),
        ])
        im.last_scan = {}
        im.fold_groups.return_value = {}
        im.iter_fold_conversations.return_value = iter([
            _conv_item("折叠火花好友", "douyin_b", "3", spark=True),
        ])

        with patch("core.douyin_im.DouyinIM", return_value=im), \
             patch.object(BrowserLoginWorker, "is_running", return_value=True):
            worker._conversations_scan(spark_only=True)

        while True:
            try:
                kind, payload = worker.events.get_nowait()
            except queue.Empty:
                break
            if kind == "spark_friends":
                self.assertEqual(
                    [f["display"] for f in payload["friends"]],
                    ["折叠火花好友"],
                )
                self.assertEqual(payload["total"], 2)


class BootSwitchStateTests(unittest.TestCase):
    """侧栏「开机自启」开关的状态映射：schedule payload → 开/关/不可用。

    开关本身在 Vue 里，这里测同一套判定逻辑（isBootOn / isBootUnavailable）：
    开 = mode=boot 且 installed；系统不支持时开关禁用。
    """

    def _state(self, mode="", installed=False, available=True, reason=""):
        return {
            "mode": mode, "installed": installed,
            "available": available, "unavailable_reason": reason,
        }

    def test_on_requires_boot_mode_and_installed(self):
        cases = [
            (self._state("boot", True), True),
            (self._state("boot", False), False),   # 模式是 boot 但没装上（异常态）
            (self._state("scheduled", True), False),  # 常驻定时不算开机自启
            (self._state("", False), False),
        ]
        for schedule, expected in cases:
            on = schedule.get("mode") == "boot" and bool(schedule.get("installed"))
            self.assertEqual(on, expected, schedule)

    def test_unavailable_blocks_switch(self):
        state = self._state(available=False, reason="找不到 launchctl")
        unavailable = state.get("available") is False
        self.assertTrue(unavailable)

    def test_cancel_keeps_mode_for_reenable(self):
        """关掉开关（schedule_cancel）只卸载注册、保留 boot 模式 —— 再开时直接注册。"""
        # 复刻 app/scheduler/api.py::cancel 的语义：mode 不清空。
        # 必须把调度状态文件 patch 到临时目录 —— 否则会把真实的
        # app/.scheduler/install.json 覆写成 boot/noop，用户注册的
        # 「常驻定时」就被测试悄悄抹掉了。
        import contextlib
        import io
        import tempfile
        from pathlib import Path

        from app import paths
        from app.scheduler import api, state
        from app.scheduler.backends import NoopBackend
        from app.scheduler.core import Launcher

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        backup = {key: getattr(paths, key) for key in
                  ("SCHEDULER_DIR", "SCHEDULER_STATE", "SCHEDULER_INSTALL",
                   "SCHEDULER_HISTORY", "SCHEDULER_LOCK")}
        root = Path(tmp.name) / ".scheduler"
        root.mkdir(parents=True, exist_ok=True)
        paths.SCHEDULER_DIR = root
        paths.SCHEDULER_STATE = root / "state.json"
        paths.SCHEDULER_INSTALL = root / "install.json"
        paths.SCHEDULER_HISTORY = root / "history.json"
        paths.SCHEDULER_LOCK = root / "lock"
        self.addCleanup(lambda: [setattr(paths, k, v) for k, v in backup.items()])

        launcher = Launcher.detect()
        with contextlib.redirect_stdout(io.StringIO()):
            api.set_mode(api.MODE_BOOT, launcher=launcher, backend=NoopBackend())
            status = api.cancel()
        self.assertEqual(status.get("mode"), api.MODE_BOOT, "取消注册后模式应保留")
        # 没有把真实 install.json 污染掉
        self.assertEqual(state.load_install().get("backend"), "noop")
