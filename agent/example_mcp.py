#!/usr/bin/env python3
"""A small MCP server with one tool, which reports this computer's memory and load.

Start it in its own terminal, then connect the agent with: /mcp connect computer

MCP is JSON-RPC over HTTP. An agent sends "initialize", asks for "tools/list" and
then uses "tools/call". Each request is a POST, answered here with plain JSON.
Specification: https://modelcontextprotocol.io/specification/2025-06-18
"""
import argparse
import json
import os
import platform
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "model"))
import hardware  # noqa: E402  (from step 1)

VERSIONS = ("2025-06-18", "2025-03-26")  # MCP versions this server speaks, newest first


def get_status():
    info = hardware.macos() if platform.system() == "Darwin" else hardware.linux()
    return {
        "cpu": info["cpu"],
        "cpu_threads": info["threads"],
        # A percentage, because small models misread a raw load average
        "cpu_busy_percent": min(100, round(100 * os.getloadavg()[0] / info["threads"])),
        "memory_total_gib": round(info["total"] / hardware.GIB, 1),
        "memory_free_gib": round(info["free"] / hardware.GIB, 1),
        "gpus": [g["name"] for g in info["gpus"]],
    }


# What the model is told about each tool, and the function that runs
TOOLS = {
    "get_status": {
        "description": "Get this computer's CPU, GPU, how busy it is, and total and free memory.",
        "inputSchema": {"type": "object", "properties": {}},
        "run": get_status,
    },
}


class RPCError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def answer(method, params):
    """The result for one request."""
    if method == "initialize":
        wanted = params.get("protocolVersion")
        return {"protocolVersion": wanted if wanted in VERSIONS else VERSIONS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "computer", "version": "1"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": name, "description": tool["description"],
                           "inputSchema": tool["inputSchema"]} for name, tool in TOOLS.items()]}
    if method == "tools/call":
        if params.get("name") not in TOOLS:
            raise RPCError(-32602, f"no tool named {params.get('name')}")
        try:
            result = TOOLS[params["name"]]["run"](**params.get("arguments") or {})
        except Exception as e:  # the model sees this, so it can try something else
            return {"isError": True, "content": [
                {"type": "text", "text": f"{type(e).__name__}: {e}"}]}
        return {"content": [{"type": "text", "text": json.dumps(result)}]}
    raise RPCError(-32601, f"unknown method {method}")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.headers.get("Origin"):  # only browsers send this; keep web pages out
            return self.reply(403)
        try:
            message = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            method, params = message["method"], message.get("params") or {}
        except (ValueError, KeyError, TypeError):
            return self.reply(400)
        if "id" not in message:  # a notification, which needs no answer
            return self.reply(202)
        response = {"jsonrpc": "2.0", "id": message["id"]}
        try:
            response["result"] = answer(method, params)
        except RPCError as e:
            response["error"] = {"code": e.code, "message": str(e)}
        self.log_message("%s %s", method, params.get("name", ""))
        self.reply(200, json.dumps(response).encode())

    def reply(self, status, body=b""):
        self.send_response_only(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, default=8082)
    args = parser.parse_args()
    try:
        # 127.0.0.1 means that only programs on this computer can connect
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as e:
        sys.exit(f"Cannot use port {args.port}: {e.strerror}")
    print(f"MCP server at http://127.0.0.1:{args.port}/mcp (Ctrl-C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
