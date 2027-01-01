"""账号卡「今日执行」小标签的后端提取：绿=完成、红=失败、黄=没跑。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SCHEDULER_BACKEND", "noop")
os.environ.setdefault("APP_SCHEDULE_AUTOREGISTER", "0")

from app.config import settings
from app.web.service import _account_run_status
from utils.logger import LOG_FILE


class AccountRunStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        log = Path(self.tmp.name) / "app.log"
        self._backup = LOG_FILE
        # _account_run_status 读的是 app.web.service.TASK_LOG（引用 utils.logger.LOG_FILE）
        import app.web.service as svc
        self._svc_backup = svc.TASK_LOG
        svc.TASK_LOG = log
        self.log = log

    def tearDown(self):
        import app.web.service as svc
        svc.TASK_LOG = self._svc_backup
        self.tmp.cleanup()

    def _write(self, lines):
        self.log.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_completed_and_failed_by_username(self):
        self._write([
            "2026-12-05 09:00:01,000 - app - INFO - tasks.py:110 - 账号 测试账号A 门禁通过  user_id=1",
            "2026-12-05 09:00:10,000 - app - INFO - tasks.py:247 - 账号 测试账号A 任务完成",
            "2026-12-05 09:00:20,000 - app - ERROR - tasks.py:250 - 账号 🐻 任务失败",
        ])
        status = _account_run_status("2026-12-05")
        self.assertEqual(status.get("测试账号A"), "完成")
        self.assertEqual(status.get("🐻"), "失败")
        self.assertNotIn("没跑的", status)

    def test_last_result_wins(self):
        """同一天跑多轮：最后一次的结果才算数。"""
        self._write([
            "2026-12-05 08:00:00,000 - app - ERROR - tasks.py:250 - 账号 甲 任务失败",
            "2026-12-05 09:00:00,000 - app - INFO - tasks.py:247 - 账号 甲 任务完成",
        ])
        self.assertEqual(_account_run_status("2026-12-05").get("甲"), "完成")

    def test_other_days_ignored(self):
        self._write([
            "2026-12-04 09:00:00,000 - app - INFO - tasks.py:247 - 账号 甲 任务完成",
        ])
        self.assertEqual(_account_run_status("2026-12-05"), {})

    def test_unknown_names_map_by_display(self):
        """用户名没填的账号记作「未知用户」，也能给出状态。"""
        self._write([
            "2026-12-05 09:00:00,000 - app - INFO - tasks.py:247 - 账号 未知用户 任务完成",
        ])
        self.assertEqual(_account_run_status("2026-12-05").get("未知用户"), "完成")

    def test_exception_counts_as_failure(self):
        self._write([
            "2026-12-05 09:00:00,000 - app - ERROR - tasks.py:258 - 账号 甲 任务异常：\nTraceback...",
        ])
        self.assertEqual(_account_run_status("2026-12-05").get("甲"), "失败")


if __name__ == "__main__":
    unittest.main()
