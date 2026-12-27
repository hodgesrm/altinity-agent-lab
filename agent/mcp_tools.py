"""A small MCP client: connects to MCP servers over HTTP and calls their tools.

Servers are listed in mcp.json. Values may use ${NAME} to read an environment
variable, so that tokens never have to be written in the file:

    {"servers": {"example": {
        "url": "https://example.com/mcp",
        "headers": {"Authorization": "Bearer ${EXAMPLE_TOKEN}"},
        "tools": ["search", "read"],
        "trusted": ["search"]}}}

Only "url" is required. "tools" limits which tools the model is offered, and
"trusted" lists tools that may run without asking first.
"""
import json
import os
import re
import urllib.error
import urllib.request

MAX_CHARS = 8_000  # longest tool result given to the model
TIMEOUT = 60       # seconds


class MCPError(RuntimeError):
    pass


def load_config(path):
    """Returns {server name: settings}. A missing file means no servers."""
    try:
        with open(path, encoding="utf-8") as f:
            servers = json.load(f)["servers"]
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError) as e:
        raise MCPError(f"{path} is not valid: {type(e).__name__}: {e}") from None
    for name, settings in servers.items():
        if not re.fullmatch(r"[A-Za-z0-9-]{1,30}", name):
            raise MCPError(f"{path}: server names use letters, digits and hyphens: {name!r}")
        if not re.match(r"https?://", settings.get("url", "")):
            raise MCPError(f"{path}: {name} needs a url starting with http:// or https://")
    return servers


def fill_in(text):
    """Replace ${NAME} with the environment variable's value."""
    def value(match):
        if match[1] not in os.environ:
            raise MCPError(f"the environment variable {match[1]} is not set")
        return os.environ[match[1]]
    return re.sub(r"\$\{(\w+)\}", value, text)


def clip(text):
    if len(text) <= MAX_CHARS:
        return text
    return text[:MAX_CHARS] + (f"\n[cut off: only the first {MAX_CHARS} of {len(text)} characters "
                               "are shown; ask for less data]")


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect could send the request's token to another server."""
    def redirect_request(self, *args):
        return None


class Server:
    """A connection to one MCP server."""

    def __init__(self, name, settings):
        self.name, self.settings = name, settings
        self.url = fill_in(settings["url"])
        self.tools = {}  # tool name -> the server's description of it
        self.opener = urllib.request.build_opener(NoRedirects)
        self.next_id = 0

    def connect(self):
        self.headers = {"Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream"}
        self.headers.update((k, fill_in(v)) for k, v in self.settings.get("headers", {}).items())
        info = self.request("initialize", protocolVersion="2025-06-18", capabilities={},
                            clientInfo={"name": "local-agent-demo", "version": "1"})
        self.headers["MCP-Protocol-Version"] = info["protocolVersion"]
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        found, page = [], {}
        while True:
            result = self.request("tools/list", **page)
            found += result["tools"]
            if not result.get("nextCursor"):
                break
            page = {"cursor": result["nextCursor"]}
        allowed = self.settings.get("tools")
        self.tools = {t["name"]: t for t in found if allowed is None or t["name"] in allowed}

    def send(self, message, reply_id=None):
        """Post a message. Returns the reply with the given id, if one is expected."""
        req = urllib.request.Request(self.url, json.dumps(message).encode(), self.headers)
        try:
            with self.opener.open(req, timeout=TIMEOUT) as resp:
                if resp.headers.get("Mcp-Session-Id"):
                    self.headers["Mcp-Session-Id"] = resp.headers["Mcp-Session-Id"]
                if reply_id is None:
                    return None
                for reply in self.replies(resp):
                    if reply.get("id") == reply_id and "method" not in reply:
                        return reply
        except urllib.error.HTTPError as e:
            with e:
                detail = e.read(300).decode(errors="replace").strip()
            raise MCPError(f"{self.name} answered HTTP {e.code}: {detail or e.reason}") from None
        except urllib.error.URLError as e:
            raise MCPError(f"cannot reach {self.name}: {e.reason}") from None
        except (OSError, ValueError) as e:
            raise MCPError(f"bad answer from {self.name}: {type(e).__name__}: {e}") from None
        raise MCPError(f"{self.name} did not reply")

    @staticmethod
    def replies(resp):
        """The messages in a response, which is either JSON or a stream of events."""
        if "event-stream" not in resp.headers.get("Content-Type", ""):
            body = json.loads(resp.read())
            yield from body if isinstance(body, list) else [body]
            return
        data = []
        for line in resp:
            line = line.decode().rstrip("\r\n")
            if line.startswith("data:"):
                data.append(line[5:].strip())
            elif not line and data:  # a blank line ends an event
                text, data = "\n".join(data), []
                if text:
                    yield json.loads(text)

    def request(self, method, **params):
        self.next_id += 1
        reply = self.send({"jsonrpc": "2.0", "id": self.next_id, "method": method,
                           "params": params}, self.next_id)
        if "error" in reply:
            raise MCPError(f"{self.name}: {reply['error'].get('message', reply['error'])}")
        return reply["result"]

    def call(self, tool, args):
        """Run a tool and return its result as text for the model."""
        result = self.request("tools/call", name=tool, arguments=args)
        parts = []
        for item in result.get("content", []):
            if item.get("type") != "text":
                parts.append(f"[{item.get('type')} content, not shown]")
                continue
            text = item["text"]
            try:  # indented JSON wastes context, so remove the spacing
                text = json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":"))
            except ValueError:
                pass
            parts.append(text)
        text = clip("\n".join(parts) or "(no output)")
        if result.get("isError"):
            raise MCPError(text)
        return text
