#!/usr/bin/env python3
"""A small local agent on top of an OpenAI-compatible chat API. Standard library only."""
import json
import time
import urllib.request

from agent_core import TOOLS, BaseAgent, dim, main  # noqa: F401  (tests use TOOLS)


class Agent(BaseAgent):
    default_label = "server default"
    # Some servers accept these non-standard parameters; Ollama ignores them here.
    ignored_params = {name: f"{name} is not in the OpenAI API; Ollama ignores it here"
                      for name in ("top_k", "min_p", "repeat_penalty")}

    def call(self, messages, expected, tools=None, show=True, **overrides):
        """One streamed request. Returns (assistant message, stats).

        The API has no context-size setting, so num_ctx is enforced here, using
        `expected`, the approximate size of the prompt in tokens.
        """
        params = {**self.params, **overrides}
        think, num_ctx = params.pop("think"), params.pop("num_ctx")
        limit = params.pop("num_predict")
        room = num_ctx - expected
        if room < 1:
            raise RuntimeError(f"request (~{expected} tokens) exceeds the context size "
                               f"({num_ctx} tokens); raise it with /set num_ctx")
        body = {"model": self.model, "messages": messages, **params,
                "max_tokens": min(limit, room) if limit > 0 else room,
                "reasoning_effort": "medium" if think else "none",
                "stream": True, "stream_options": {"include_usage": True}}
        if tools:
            body["tools"] = tools
        req = urllib.request.Request(self.host + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        text, calls, usage, timings = "", {}, None, {}
        finish, thinking, first = None, False, None
        start = time.monotonic()
        with urllib.request.urlopen(req, timeout=600) as resp:
            for line in resp:  # server-sent events: "data: {json}", ending with "data: [DONE]"
                line = line.decode().strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                usage = chunk.get("usage") or usage
                timings = chunk.get("timings") or timings
                for choice in chunk.get("choices") or []:
                    finish = choice.get("finish_reason") or finish
                    delta = choice.get("delta") or {}
                    first = first or time.monotonic()
                    # "reasoning" is Ollama's name for it, "reasoning_content" llama.cpp's.
                    thought = delta.get("reasoning") or delta.get("reasoning_content")
                    if show and thought:
                        print(dim(thought), end="", flush=True)
                        thinking = True
                    if delta.get("content"):
                        if show:
                            print(("\n\n" if thinking else "") + delta["content"], end="", flush=True)
                        thinking = False
                        text += delta["content"]
                    for part in delta.get("tool_calls") or []:  # may arrive in pieces
                        call = calls.setdefault(part.get("index", 0), {
                            "id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                        call["id"] = part.get("id") or call["id"]
                        function = part.get("function") or {}
                        call["function"]["name"] += function.get("name") or ""
                        call["function"]["arguments"] += function.get("arguments") or ""
        if finish is None:
            raise RuntimeError("the server closed the stream early")
        if show and (text or thinking):
            print()
        end = time.monotonic()
        reply = {"role": "assistant", "content": text}
        if calls:
            reply["tool_calls"] = [calls[i] for i in sorted(calls)]
        generated = (usage or {}).get("completion_tokens", 0)
        return reply, {
            "finish": finish, "generated": generated, "seconds": end - start,
            "used": usage["prompt_tokens"] + generated if usage else None,
            # Prefer the server's own speed figure; otherwise time the stream.
            "speed": timings.get("predicted_per_second") or generated / max(end - first, 1e-9)}


if __name__ == "__main__":
    main(Agent, __doc__)
