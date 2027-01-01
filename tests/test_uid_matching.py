"""uid 匹配标准回归：匹配以 uid 为准 + 同好友多键同组销账（防遗漏/防重发）。"""

from __future__ import annotations

import unittest
from unittest.mock import Mock

from core.douyin_im import DouyinIM, _norm


def _bare_im():
    im = object.__new__(DouyinIM)
    im.page = Mock()
    im.mon = Mock()
    im.timeout = 30
    im.max_steps = 10
    im.ready_timeout = 5
    im.settle_ms = 0
    im._scan_cache = {}
    im._walk_stat = {"stopped": "not-run", "steps": 0, "seen": {}}
    im._select_failed = []
    return im


UID_A = "10000000000000001"
UID_B = "10000000000000002"


class MatchPriorityTests(unittest.TestCase):
    """_match：uid 优先于显示名，且身份字段不做子串兜底。"""

    def setUp(self):
        self.im = _bare_im()

    def test_uid_beats_nickname(self):
        pending = {_norm(UID_A): UID_A, _norm("某人昵称"): "某人昵称"}
        item = {"uid": UID_A, "nickname": "某人昵称"}
        key, how = self.im._match(item, pending)
        self.assertEqual(key, _norm(UID_A))
        self.assertEqual(how, "uid")

    def test_identity_fields_exact_only(self):
        """uid 是精确相等 —— 17 位数字的子串绝不误命中。"""
        pending = {_norm(UID_A): UID_A}
        # item.uid 是另一个 uid，但显示名里包含了目标 uid 的子串
        item = {"uid": "999" + UID_A[3:], "display": f"好友 {UID_A[3:]}xxx"}
        key, how = self.im._match(item, pending)
        # 不允许任何形式的命中：身份字段子串不认
        self.assertIsNone(key)

    def test_display_fuzzy_still_works_for_names(self):
        pending = {_norm("测试好友"): "测试好友"}
        item = {"display": "测试好友. (已改名)", "uid": UID_B}
        key, how = self.im._match(item, pending)
        self.assertEqual(key, _norm("测试好友"))
        self.assertEqual(how, "fuzzy")


class KeyGroupTests(unittest.TestCase):
    """同一好友的多个键（uid + 抖音号 + 显示名）命中任一键即整组销账。"""

    def test_group_retires_all_keys_on_first_hit(self):
        """防重发的关键：uid 命中后，同好友的抖音号键不能再匹配第二个会话。"""
        im = _bare_im()
        # 好友 A 的一组键（tasks.py 传的形态：tuple）
        group = (UID_A, "douyin_a", "好友A")
        # 模拟一次扫描：第一轮窗口就出现一个 uid 匹配的会话
        item_a = {"conv_id": "c1", "uid": UID_A, "display": "好友A",
                  "douyin_id": "douyin_a", "sec_uid": None, "title": "好友A",
                  "remark": None, "nickname": None}
        im._walk = Mock(return_value=iter([[item_a]]))
        im._finish_scan = Mock()
        im._select_and_verify = Mock(return_value=True)
        im._make_reselect = Mock(return_value=lambda: True)

        sent = list(im.iter_find_and_select([group]))
        self.assertEqual(len(sent), 1)
        # 销账：_finish_scan 收到的 missing 为空 —— 同组其余键全部销账，不会重复匹配
        missing = im._finish_scan.call_args.args[1]
        self.assertEqual(missing, [], "uid 命中后同组键应全部销账")

    def test_two_friends_two_groups(self):
        """两个好友各自成组：A 的命中不会销掉 B 的键。"""
        im = _bare_im()
        groups = [(UID_A, "douyin_a", "好友A"), (UID_B, "douyin_b", "好友B")]
        item_a = {"conv_id": "c1", "uid": UID_A, "display": "好友A",
                  "douyin_id": "douyin_a", "sec_uid": None, "title": "好友A",
                  "remark": None, "nickname": None}
        item_b = {"conv_id": "c2", "uid": UID_B, "display": "好友B",
                  "douyin_id": "douyin_b", "sec_uid": None, "title": "好友B",
                  "remark": None, "nickname": None}
        im._walk = Mock(return_value=iter([[item_a], [item_b]]))
        im._finish_scan = Mock()
        im._select_and_verify = Mock(return_value=True)
        im._make_reselect = Mock(return_value=lambda: True)

        sent = list(im.iter_find_and_select(groups))
        self.assertEqual(len(sent), 2)
        self.assertEqual({s["uid"] for s in sent}, {UID_A, UID_B})


if __name__ == "__main__":
    unittest.main()
