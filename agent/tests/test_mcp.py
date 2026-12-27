#!/usr/bin/env python3
"""Tests for the MCP client. Run: python3 tests/test_mcp.py"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(PROJECT), str(PROJECT / "tests")]
import mcp_tools  # noqa: E402
from fake_mcp import FakeMCP  # noqa: E402


class MCPTests(unittest.TestCase):
    def connect(self, fake=None, **settings):
        fake = fake or FakeMCP()
        self.addCleanup(fake.close)
        server = mcp_tools.Server("shop", {"url": fake.url, **settings})
        server.connect()
        return server

    def test_json_and_event_stream_answers(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                server = self.connect(FakeMCP(stream=stream))
                self.assertEqual(list(server.tools), ["find_order", "fail", "big"])  # both pages
                self.assertEqual(server.call("find_order", {"order_id": 1}),
                                 '{"status":"shipped","tracking_code":"falcon-7731"}\n'
                                 '[image content, not shown]')

    def test_only_listed_tools_are_offered(self):
        self.assertEqual(list(self.connect(tools=["fail"]).tools), ["fail"])

    def test_tool_failure(self):
        with self.assertRaisesRegex(mcp_tools.MCPError, "it broke"):
            self.connect().call("fail", {})

    def test_long_results_are_cut(self):
        text = self.connect().call("big", {})
        self.assertIn("[cut off", text)
        self.assertLess(len(text), mcp_tools.MAX_CHARS + 200)

    def test_token_from_the_environment(self):
        headers = {"Authorization": "Bearer ${SHOP_TEST_TOKEN}"}
        with mock.patch.dict(os.environ, {"SHOP_TEST_TOKEN": "abc"}):
            self.connect(FakeMCP(token="abc"), headers=headers)
        with self.assertRaisesRegex(mcp_tools.MCPError, "SHOP_TEST_TOKEN is not set"):
            self.connect(FakeMCP(token="abc"), headers=headers)
        with self.assertRaisesRegex(mcp_tools.MCPError, "HTTP 401: token needed"):
            self.connect(FakeMCP(token="abc"))

    def test_redirects_are_not_followed(self):
        fake = FakeMCP()
        fake.url = fake.url.replace("/mcp", "/moved")
        with self.assertRaisesRegex(mcp_tools.MCPError, "HTTP 302"):
            self.connect(fake)

    def test_unreachable_server(self):
        with self.assertRaisesRegex(mcp_tools.MCPError, "cannot reach shop"):
            mcp_tools.Server("shop", {"url": "http://127.0.0.1:1/mcp"}).connect()

    def test_config(self):
        self.assertEqual(mcp_tools.load_config("/no/such/file.json"), {})
        self.assertIn("clickhouse", mcp_tools.load_config(PROJECT / "mcp.json"))
        for bad in ("{", "[]", "{}", {"a": {}}, {"a b": {"url": "http://x"}}, {"a": {"url": "file:///x"}}):
            text = bad if isinstance(bad, str) else json.dumps({"servers": bad})
            with self.subTest(text), tempfile.NamedTemporaryFile("w", suffix=".json") as f:
                f.write(text)
                f.flush()
                with self.assertRaises(mcp_tools.MCPError):
                    mcp_tools.load_config(f.name)


if __name__ == "__main__":
    unittest.main()
