"""A small MCP server for tests, with one tool that looks up an order."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOOLS = [
    {"name": "find_order", "description": "Look up an order and its tracking code.",
     "inputSchema": {"type": "object", "required": ["order_id"],
                     "properties": {"order_id": {"type": "integer"}}}},
    {"name": "fail", "description": "Always fails.", "inputSchema": {"type": "object"}},
    {"name": "big", "description": "Returns a lot of text.", "inputSchema": {"type": "object"}},
]


class FakeMCP:
    """Set `stream` to answer with event streams, or `token` to require a bearer token."""

    def __init__(self, stream=False, token=None):
        self.stream, self.token, self.calls = stream, token, []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if fake.token and self.headers.get("Authorization") != f"Bearer {fake.token}":
                    return self.reply(401, "text/plain", b"token needed")
                if self.path == "/moved":
                    return self.reply(302, "text/plain", b"", Location=fake.url)
                if message["method"] != "initialize" and self.headers.get("Mcp-Session-Id") != "s1":
                    return self.reply(400, "text/plain", b"no session")
                if "id" not in message:
                    return self.reply(202, "text/plain", b"")
                answer = {"jsonrpc": "2.0", "id": message["id"], **fake.answer(message)}
                if not fake.stream:
                    return self.reply(200, "application/json", json.dumps(answer).encode())
                # A notification first, as real servers may send, and data split over two lines
                note = {"jsonrpc": "2.0", "method": "notifications/message", "params": {}}
                first, rest = json.dumps(answer).split(",", 1)
                self.reply(200, "text/event-stream", (
                    f": hello\r\n\r\nevent: message\r\ndata: {json.dumps(note)}\r\n\r\n"
                    f"data: {first},\r\ndata: {rest}\r\n\r\n").encode())

            def reply(self, status, kind, body, **headers):
                self.send_response(status)
                for name, value in {"Content-Type": kind, "Content-Length": str(len(body)),
                                    "Mcp-Session-Id": "s1", **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}/mcp"
        self.thread = threading.Thread(target=self.http.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()

    def close(self):
        if self.http:
            self.http.shutdown()
            self.http.server_close()
            self.http = None

    def answer(self, message):
        method, params = message["method"], message["params"]
        if method == "initialize":
            return {"result": {"protocolVersion": params["protocolVersion"], "capabilities": {},
                               "serverInfo": {"name": "fake", "version": "1"}}}
        if method == "tools/list":  # two pages
            if not params.get("cursor"):
                return {"result": {"tools": TOOLS[:1], "nextCursor": "2"}}
            return {"result": {"tools": TOOLS[1:]}}
        if method != "tools/call":
            return {"error": {"code": -32601, "message": "unknown method"}}
        self.calls.append((params["name"], params["arguments"]))
        if params["name"] == "find_order":
            text = json.dumps({"status": "shipped", "tracking_code": "falcon-7731"}, indent=2)
            return {"result": {"content": [{"type": "text", "text": text}, {"type": "image"}]}}
        if params["name"] == "big":
            return {"result": {"content": [{"type": "text", "text": "x" * 100_000}]}}
        return {"result": {"isError": True, "content": [{"type": "text", "text": "it broke"}]}}
