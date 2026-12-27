#!/usr/bin/env python3
"""Check an MCP server for ClickHouse: connect, list tools, query, and refuse writes.

    python3 check.py                                     # local, with the sample data
    python3 check.py --url http://localhost:8081/mcp     # Altinity.Cloud
"""
import argparse
import json
import sys
import urllib.request


class MCP:
    """Just enough of the MCP HTTP protocol for this check."""

    def __init__(self, url):
        self.url, self.id = url, 0
        self.headers = {"Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream"}
        info = self.request("initialize", protocolVersion="2025-06-18", capabilities={},
                            clientInfo={"name": "check", "version": "1"})
        self.name = "{name} {version}".format(**info["serverInfo"])
        self.headers["MCP-Protocol-Version"] = info["protocolVersion"]
        self.post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def post(self, message):
        req = urllib.request.Request(self.url, json.dumps(message).encode(), self.headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.headers.get("Mcp-Session-Id"):
                self.headers["Mcp-Session-Id"] = resp.headers["Mcp-Session-Id"]
            body = resp.read().decode()
            if "event-stream" not in resp.headers.get("Content-Type", ""):
                return [json.loads(body)] if body.strip() else []
        return [json.loads(line[5:]) for line in body.splitlines()
                if line.startswith("data:") and line[5:].strip()]

    def request(self, method, **params):
        self.id += 1
        for reply in self.post({"jsonrpc": "2.0", "id": self.id, "method": method, "params": params}):
            if reply.get("id") == self.id:
                if "error" in reply:
                    raise RuntimeError(reply["error"].get("message", reply["error"]))
                return reply["result"]
        raise RuntimeError(f"no reply to {method}")

    def query(self, sql):
        """Returns (succeeded, text)."""
        try:
            result = self.request("tools/call", name="execute_query", arguments={"query": sql})
        except RuntimeError as e:
            return False, str(e)
        return not result.get("isError"), "\n".join(c.get("text", "") for c in result["content"])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--url", default="http://localhost:8080/mcp")
    a = p.parse_args()
    local, failed = a.url == p.get_default("url"), []

    def check(what, ok, detail=""):
        print(f"{'ok  ' if ok else 'FAIL'}  {what}" + (f"\n      {detail[:300]}" if not ok else ""))
        if not ok:
            failed.append(what)

    try:
        mcp = MCP(a.url)
        print(f"ok    connected to {mcp.name}")
        tools = [t["name"] for t in mcp.request("tools/list")["tools"]]
        check(f"tools: {', '.join(tools)}", "execute_query" in tools)
        check("no tool for writing is offered", "write_query" not in tools)
        check("a query works", *mcp.query("SELECT version()"))
        ok, text = mcp.query("CREATE TABLE default.check_write (x Int8) ENGINE = Memory")
        check("a write is refused", not ok, text)
        if local:
            ok, text = mcp.query("SELECT count() AS n FROM demo.requests WHERE status = 503")
            check("sample data is loaded", ok and '"rows"' in text and "[[0]]" not in text, text)
            ok, text = mcp.query("SELECT * FROM demo.requests")
            check("large results are cut", ok and "truncated" in text, text)
            ok, text = mcp.query("SELECT name FROM system.users")
            check("other databases are off limits", not ok, text)
    except (OSError, RuntimeError, ValueError, KeyError) as e:
        check("talk to " + a.url, False, f"{type(e).__name__}: {e}")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
