#!/usr/bin/env python3
"""A small local agent on top of Ollama's /api/chat. Standard library only."""
import json
import urllib.request

from agent_core import TOOLS, BaseAgent, dim, main  # noqa: F401  (tests use TOOLS)


class Agent(BaseAgent):
    def call(self, messages, expected, tools=None, show=True, **overrides):
        """One streamed request. Ollama enforces num_ctx, so `expected` isn't needed."""
        options = {**self.params, **overrides}
        think = options.pop("think")
        body = {"model": self.model, "messages": messages, "options": options,
                "think": think, "stream": True,
                "truncate": False}  # fail loudly instead of silently dropping messages
        if tools:
            body["tools"] = tools
        req = urllib.request.Request(self.host + "/api/chat", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        text, calls, stats, thinking = "", [], None, False
        with urllib.request.urlopen(req, timeout=600) as resp:
            for line in resp:  # one JSON object per line
                chunk = json.loads(line)
                if "error" in chunk:
                    raise RuntimeError(chunk["error"])
                msg = chunk.get("message", {})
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
        generated, ns = stats.get("eval_count", 0), stats.get("eval_duration", 0)
        return reply, {
            "finish": stats.get("done_reason"), "generated": generated,
            "used": stats.get("prompt_eval_count", 0) + generated,
            "speed": generated / (ns / 1e9) if ns else 0,
            "seconds": stats.get("total_duration", 0) / 1e9}

    def tool_message(self, call, result):
        return {**super().tool_message(call, result), "tool_name": call["function"]["name"]}


if __name__ == "__main__":
    main(Agent, __doc__)
