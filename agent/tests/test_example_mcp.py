#!/usr/bin/env python3
"""Tests for the example MCP server. Run: python3 tests/test_example_mcp.py"""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
import example_mcp  # noqa: E402
import mcp_tools  # noqa: E402


class ExampleServerTests(unittest.TestCase):
    def setUp(self):
        quiet = mock.patch.object(example_mcp.Handler, "log_message", lambda *args: None)
        quiet.start()
        self.addCleanup(quiet.stop)
        http = ThreadingHTTPServer(("127.0.0.1", 0), example_mcp.Handler)
        threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        self.url = f"http://127.0.0.1:{http.server_port}/mcp"
        self.server = mcp_tools.Server("computer", {"url": self.url})

    def post(self, body, **headers):
        request = urllib.request.Request(self.url, body, headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def test_agent_can_use_it(self):
        """Uses the real computer, so this also checks hardware.py on this system."""
        self.server.connect()
        self.assertEqual(list(self.server.tools), ["get_status"])
        status = json.loads(self.server.call("get_status", {}))
        self.assertGreater(status["cpu_threads"], 0)
        self.assertIn(status["cpu_busy_percent"], range(101))
        self.assertGreater(status["memory_free_gib"], 0)
        self.assertGreaterEqual(status["memory_total_gib"], status["memory_free_gib"])

    def test_errors(self):
        self.server.connect()
        with self.assertRaisesRegex(mcp_tools.MCPError, "no tool named other"):
            self.server.call("other", {})
        with self.assertRaisesRegex(mcp_tools.MCPError, "TypeError"):
            self.server.call("get_status", {"unexpected": 1})
        with self.assertRaisesRegex(mcp_tools.MCPError, "unknown method"):
            self.server.request("resources/list")

    def test_bad_requests_and_web_pages_are_refused(self):
        for body in (b"{", b"[]", b"{}", b"1"):
            self.assertEqual(self.post(body)[0], 400, body)
        ping = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
        self.assertEqual(self.post(ping)[0], 200)
        self.assertEqual(self.post(ping, Origin="http://example.com")[0], 403)

    def test_version_negotiation(self):
        def version(wanted):
            return example_mcp.answer("initialize", {"protocolVersion": wanted})["protocolVersion"]
        self.assertEqual(version("2025-03-26"), "2025-03-26")
        self.assertEqual(version("1999-01-01"), example_mcp.VERSIONS[0])

    def test_it_is_in_the_agents_list(self):
        self.assertIn("computer", mcp_tools.load_config(PROJECT / "mcp.json"))


if __name__ == "__main__":
    unittest.main()
