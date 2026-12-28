#!/usr/bin/env python3
"""A small local agent on top of Ollama's /api/chat. Standard library only."""
import io
import json
import urllib.error
import urllib.request

from agent_core import TOOLS, BaseAgent, dim, main  # noqa: F401  (tests use TOOLS)


class Agent(BaseAgent):
    def send(self, path, body=None, timeout=600):
        """Make an HTTP request to Ollama, logging it if the verbose setting is on."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.host + path, data, {"Content-Type": "application/json"})
        self.log(f"--> {req.get_method()} {req.full_url}", body)
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            with e:
                detail = e.read()
            self.log(f"<-- {e.code} {e.reason}\n{detail.decode(errors='replace')}")
            # The body can be read only once, so pass on a copy
            raise urllib.error.HTTPError(e.url, e.code, e.msg, e.headers, io.BytesIO(detail)) from None
        self.log(f"<-- {resp.status} {resp.reason}")
        return resp

    def models(self):
        """The downloaded models."""
        with self.send("/api/tags", timeout=10) as resp:
            answer = json.load(resp)
        self.log("Response body:", answer)
        found = answer["models"]
        return [{"name": m["name"], "size": m["size"],
                 "tools": "tools" in m.get("capabilities", ["tools"])}  # older versions don't say
                for m in found]

    def call(self, messages, tools=None, show=True, **overrides):
        """One streamed request."""
        options = {**self.params, **overrides}
        think = options.pop("think")
        body = {"model": self.model, "messages": messages, "options": options,
                "think": think, "stream": True,
                "truncate": False}  # fail loudly instead of silently dropping messages
        if tools:
            body["tools"] = tools
        text, thoughts, calls, stats, thinking, lines = "", "", [], None, False, 0
        with self.send("/api/chat", body) as resp:
            for line in resp:  # one JSON object per line
                chunk = json.loads(line)
                lines += 1
                if "error" in chunk:
                    self.log("Response body:", chunk)
                    raise RuntimeError(chunk["error"])
                msg = chunk.get("message", {})
                thoughts += msg.get("thinking") or ""
                if show and msg.get("thinking"):
                    print(dim(msg["thinking"]), end="", flush=True)
                    thinking = True
                if msg.get("content"):
                    if show:
                        print(("\n\n" if thinking else "") + msg["content"], end="", flush=True)
                    thinking = False
                    text += msg["content"]
                calls += msg.get("tool_calls") or []
                if chunk.get("done"):
                    stats = chunk
        if stats is None:
            raise RuntimeError("Ollama closed the stream early")
        if show and (text or thinking):
            print()
        reply = {"role": "assistant", "content": text}
        if calls:
            reply["tool_calls"] = calls
        self.log(f"Response body ({lines} streamed lines, joined into one):",
                 {**stats, "message": {**reply, **({"thinking": thoughts} if thoughts else {})}})
        generated, ns = stats.get("eval_count", 0), stats.get("eval_duration", 0)
        return reply, {
            "finish": stats.get("done_reason"), "generated": generated,
            "used": stats.get("prompt_eval_count", 0) + generated,
            "speed": generated / (ns / 1e9) if ns else 0,
            "seconds": stats.get("total_duration", 0) / 1e9}


if __name__ == "__main__":
    main(Agent, __doc__)
