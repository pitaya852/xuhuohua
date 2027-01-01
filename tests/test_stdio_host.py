"""Electron 壳的 stdio 桥测试：只跑协议本身，不起主循环。

serve() 会调用 ensure_default_mode() 往系统注册定时任务，所以这里刻意只驱动
_read_loop / _pump，避免测试碰到 launchd。
"""

from __future__ import annotations

import io
import json
import unittest

from app.web.stdio_host import StdioHost


def _lines(text: str) -> list:
    return [json.loads(line) for line in text.splitlines() if line.strip()]


class StdioHostTests(unittest.TestCase):
    def _host(self, stdin_text: str):
        out = io.StringIO()
        return StdioHost(stdin=io.StringIO(stdin_text), stdout=out), out

    def test_request_gets_id_matching_response(self):
        host, out = self._host('{"id": 7, "method": "ping", "payload": null}\n')
        host._read_loop()
        messages = _lines(out.getvalue())
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["id"], 7)
        self.assertNotIn("error", messages[0]["response"])

    def test_unknown_method_returns_error_payload_not_exception(self):
        host, out = self._host('{"id": 3, "method": "没有这个方法", "payload": null}\n')
        host._read_loop()
        response = _lines(out.getvalue())[0]["response"]
        self.assertIn("error", response)

    def test_malformed_line_is_skipped(self):
        host, out = self._host('not json\n{"id": 1, "method": "ping"}\n')
        host._read_loop()
        messages = _lines(out.getvalue())
        self.assertEqual([m["id"] for m in messages], [1])

    def test_bridge_events_are_pushed_as_separate_lines(self):
        host, out = self._host("")
        host.bridge.emit("run_now", {"kind": "finished", "ok": True})
        host._pump()
        pushed = [m for m in _lines(out.getvalue()) if m.get("event")]
        self.assertEqual(pushed, [{"event": "run_now", "data": {"kind": "finished", "ok": True}}])

    def test_shutdown_line_stops_loop(self):
        host, _out = self._host('{"method": "shutdown"}\n')
        host._read_loop()
        self.assertTrue(host._stop.is_set())


if __name__ == "__main__":
    unittest.main()
