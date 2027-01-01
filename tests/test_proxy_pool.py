"""多代理池回归测试：按账号顺序每 N 个一组共用一个代理，IP 归属地分开。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SCHEDULER_BACKEND", "noop")
os.environ.setdefault("APP_SCHEDULE_AUTOREGISTER", "0")

from app.config import settings


class ProxyPoolStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._backup = settings.SETTINGS_FILE
        settings.SETTINGS_FILE = Path(self.tmp.name) / "local.json"

    def tearDown(self):
        settings.SETTINGS_FILE = self._backup
        self.tmp.cleanup()

    def test_defaults_are_disabled(self):
        pool = settings.proxy_pool_config()
        self.assertFalse(pool["enabled"])
        self.assertEqual(pool["group_size"], 5)
        self.assertEqual(pool["proxies"], [])

    def test_roundtrip(self):
        settings.save_proxy_pool({
            "enabled": True,
            "group_size": 3,
            "proxies": ["http://1.2.3.4:8080", "", "socks5://5.6.7.8:1080"],
        })
        pool = settings.proxy_pool_config()
        self.assertTrue(pool["enabled"])
        self.assertEqual(pool["group_size"], 3)
        # 空条目被过滤
        self.assertEqual(pool["proxies"], ["http://1.2.3.4:8080", "socks5://5.6.7.8:1080"])

    def test_group_size_clamped(self):
        settings.save_proxy_pool({"enabled": True, "group_size": 999, "proxies": ["http://a"]})
        self.assertEqual(settings.proxy_pool_config()["group_size"], 50)
        settings.save_proxy_pool({"enabled": True, "group_size": 0, "proxies": ["http://a"]})
        self.assertEqual(settings.proxy_pool_config()["group_size"], 1)

    def test_single_proxy_block_not_affected(self):
        """旧的代理块（gost 隧道）与多代理池互不覆盖。"""
        settings.save_proxy({"enabled": True, "tunnel": "wss://x", "user": "u", "password": "p"})
        settings.save_proxy_pool({"enabled": True, "proxies": ["http://1.2.3.4"]})
        self.assertEqual(settings.proxy_config()["tunnel"], "wss://x")
        self.assertEqual(settings.proxy_pool_config()["proxies"], ["http://1.2.3.4"])


class ProxyForAccountTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._backup = settings.SETTINGS_FILE
        settings.SETTINGS_FILE = Path(self.tmp.name) / "local.json"

    def tearDown(self):
        settings.SETTINGS_FILE = self._backup
        self.tmp.cleanup()

    def _enable_pool(self, proxies, group_size=5):
        settings.save_proxy_pool({"enabled": True, "group_size": group_size, "proxies": proxies})

    def _set_global(self, address):
        """get_config() 在 import 期缓存了环境读取结果，直接改它的内存值。"""
        from unittest import mock

        import utils.config as ucfg

        config = dict(ucfg.get_config())
        config["proxyAddress"] = address
        return mock.patch.object(ucfg, "config", config)

    def test_disabled_pool_falls_back_to_global(self):
        from core.browser import proxy_for_account

        with self._set_global("http://global:1"):
            self.assertEqual(proxy_for_account(0), "http://global:1")

    def test_groups_by_account_index(self):
        from core.browser import proxy_for_account

        self._enable_pool(["http://p1", "http://p2"], group_size=5)
        # 账号 1-5 → p1，账号 6-10 → p2
        self.assertEqual(proxy_for_account(0), "http://p1")
        self.assertEqual(proxy_for_account(4), "http://p1")
        self.assertEqual(proxy_for_account(5), "http://p2")
        self.assertEqual(proxy_for_account(9), "http://p2")

    def test_wraps_around_when_proxies_fewer_than_groups(self):
        from core.browser import proxy_for_account

        self._enable_pool(["http://p1", "http://p2"], group_size=2)
        # 3 个组需要 3 个代理，只有 2 个 → 循环使用，第 5 个账号回到 p1
        self.assertEqual(proxy_for_account(0), "http://p1")
        self.assertEqual(proxy_for_account(3), "http://p2")
        self.assertEqual(proxy_for_account(4), "http://p1")

    def test_group_size_one_rotates_per_account(self):
        from core.browser import proxy_for_account

        self._enable_pool(["http://p1", "http://p2", "http://p3"], group_size=1)
        self.assertEqual(proxy_for_account(0), "http://p1")
        self.assertEqual(proxy_for_account(1), "http://p2")
        self.assertEqual(proxy_for_account(2), "http://p3")
        self.assertEqual(proxy_for_account(3), "http://p1")


if __name__ == "__main__":
    unittest.main()
