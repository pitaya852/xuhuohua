"""「马上运行」控制器测试：只测线程与事件，不真跑任务。"""

from __future__ import annotations

import json
import pathlib
import tempfile
import threading
import unittest
from unittest import mock

from app.run_now import RunNowController


class RunNowControllerTests(unittest.TestCase):
    def _events(self, controller):
        collected = []
        controller.callback = collected.append
        return collected

    def test_success_emits_started_and_finished(self):
        controller = RunNowController(runner=lambda: {"ran": True, "reason": "已执行", "exit_code": 0})
        events = self._events(controller)

        controller.start()
        controller.wait(5)

        self.assertEqual([e["kind"] for e in events], ["started", "finished"])
        self.assertTrue(events[1]["ok"])
        self.assertEqual(events[1]["message"], "已执行")
        self.assertEqual(controller.status()["last"]["message"], "已执行")
        self.assertFalse(controller.status()["running"])

    def test_nonzero_exit_is_reported_as_failure(self):
        controller = RunNowController(runner=lambda: {"exit_code": 2})
        events = self._events(controller)
        controller.start()
        controller.wait(5)
        self.assertFalse(events[-1]["ok"])
        self.assertIn("2", events[-1]["message"])

    def test_runner_exception_becomes_message(self):
        def boom():
            raise RuntimeError("浏览器起不来")

        controller = RunNowController(runner=boom)
        events = self._events(controller)
        controller.start()
        controller.wait(5)
        self.assertFalse(events[-1]["ok"])
        self.assertIn("浏览器起不来", events[-1]["message"])

    def test_second_start_rejected_while_running(self):
        release = threading.Event()
        self.addCleanup(release.set)
        def blocking_runner():
            release.wait(5)
            return {"exit_code": 0}

        controller = RunNowController(runner=blocking_runner)
        controller.start()

        # 第一轮还在跑，重复点按钮要报错而不是同时开两个浏览器
        with self.assertRaises(ValueError):
            controller.start()
        self.assertTrue(controller.status()["running"])

        release.set()
        controller.wait(5)
        self.assertFalse(controller.status()["running"])

    def test_progress_events_follow_task_log(self):
        """任务日志里的关键行要变成 progress 事件推给界面。"""
        import time as time_mod
        from unittest import mock

        import utils.logger as logger_mod

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log_file = pathlib.Path(tmp.name) / "app.log"
        log_file.write_text("", encoding="utf-8")

        release = threading.Event()
        self.addCleanup(release.set)

        def runner():
            # 任务"跑完"等测试确认两条进度都收到，再让线程收尾
            release.wait(5)
            return {"exit_code": 0}

        def release_tail():
            release.set()

        controller = RunNowController(runner=runner)
        events = self._events(controller)

        with mock.patch.object(logger_mod, "LOG_FILE", str(log_file), create=True), \
             mock.patch("app.run_now._task_log_path", return_value=log_file):
            controller.start()
            # 模拟任务子进程写日志
            with open(log_file, "a", encoding="utf-8") as fh:
                fh.write("2026-12-05 09:00:01,123 - app - INFO - tasks.py:110 - 账号 测试号 门禁通过  user_id=1\n")
                fh.flush()
            # 等尾随线程读到
            deadline = time_mod.time() + 15
            while time_mod.time() < deadline:
                if any(e["kind"] == "progress" for e in events):
                    break
                time_mod.sleep(0.05)
            with open(log_file, "a", encoding="utf-8") as fh:
                fh.write("2026-12-05 09:00:02,456 - app - INFO - tasks.py:141 - 账号 测试号 → 好友A 发送成功（http message_id=1）\n")
                fh.flush()
            # 第二条要等读到了再收尾，否则 wait(5) 提前结束尾随线程会漏读
            deadline = time_mod.time() + 15
            while time_mod.time() < deadline:
                if sum(1 for e in events if e["kind"] == "progress") >= 2:
                    break
                time_mod.sleep(0.05)
            release_tail()
            controller.wait(5)

        progress = [e for e in events if e["kind"] == "progress"]
        texts = [e["text"] for e in progress]
        self.assertEqual(events[0]["kind"], "started")
        self.assertEqual(events[-1]["kind"], "finished")
        self.assertTrue(any("登录正常" in t for t in texts), texts)
        self.assertTrue(any("续火花成功" in t for t in texts), texts)
        self.assertFalse(any("DEBUG" in t for t in texts), "DEBUG 噪声不该出现在进度里")

    def test_humanize_progress_translations(self):
        from app.run_now import _humanize_progress

        raw = "2026-12-05 09:00:00,000 - app - INFO - tasks.py:110 - 账号 测试号 门禁通过  user_id=1 nickname=测试"
        self.assertEqual(_humanize_progress(raw), "09:00:00" and "「测试号」登录正常，正在找好友…")
        raw_debug = "2026-12-05 09:00:00,000 - douyin_im - DEBUG - douyin_im.py:951 - [PEER] 新增 1 人"
        self.assertIsNone(_humanize_progress(raw_debug))


if __name__ == "__main__":
    unittest.main()


class ConfigGuardTests(unittest.TestCase):
    """点「运行」之前先校验 .env：配置不完整就不许起浏览器白跑一轮。"""

    def _bridge(self, env_text: str):
        from app.web.bridge import Bridge
        from app.web.service import make_bridge

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = pathlib.Path(tmp.name) / ".env"
        env.write_text(env_text, encoding="utf-8")
        patcher = mock.patch("app.web.service.ENV_FILE", env)
        patcher.start()
        self.addCleanup(patcher.stop)
        bridge = Bridge()
        ops = make_bridge(bridge)
        self.addCleanup(ops.shutdown)
        return bridge

    def test_empty_env_blocks_run_and_reports_why(self):
        bridge = self._bridge("")
        report = bridge.call("validate_config")
        self.assertFalse(report["ok"])
        self.assertTrue(any("账户" in text for text in report["errors"]), report)
        blocked = bridge.call("run_now_start")
        self.assertIn("配置还没就绪", blocked.get("error", ""))
        # 被拦下时不该留下任何在跑的任务
        self.assertFalse(bridge.call("run_now_status")["running"])

    def test_complete_env_passes_validation(self):
        env = (
            'TASKS=[{"username":"账号1","unique_id":"12345678905","targets":["好友A"]}]\n'
            'COOKIES_12345678905='
            '[{"name":"sessionid","value":"x","domain":".douyin.com","path":"/"}]\n'
        )
        report = self._bridge(env).call("validate_config")
        self.assertTrue(report["ok"], report)
