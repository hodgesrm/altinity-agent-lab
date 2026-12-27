"""Everything the agents share: tools, skills, history, compaction and commands.

An agent file subclasses BaseAgent, implements call(), and passes the class to main().
"""
import argparse
import json
import urllib.error
from datetime import datetime
from pathlib import Path

import skills

try:
    import readline  # noqa: F401  (line editing and history for input())
except ImportError:
    pass

COMPACT_AT = 0.75     # auto-compact when the next prompt would pass this share of num_ctx
KEEP_TURNS = 2        # recent turns kept word for word when compacting
MAX_TOOL_ROUNDS = 5   # model calls allowed per query
SKILLS_DIR = Path(__file__).resolve().parent / "skills"

HELP = """\
  /system [text]       show or replace the system prompt
  /set [name [value]]  show or change parameters, e.g. /set temperature 0.2
  /model [name]        show or switch the model
  /skills              list skills
  /skill NAME [text]   load a skill, and optionally ask something
  /stats               context use and speed of the last call
  /compact             summarize older turns now
  /history             show exactly what is sent to the model
  /clear               forget the conversation (keeps system prompt and settings)
  /save F, /load F     write or read the session as JSON
  /quit                exit"""

# --- Tools: a schema the model sees, and the function that runs. -------------

TOOLS = {
    "get_time": {
        "description": "Get the current local date and time.",
        "parameters": {"type": "object", "properties": {}},
        "run": lambda: datetime.now().astimezone().strftime("%A %Y-%m-%d %H:%M:%S %Z"),
    },
}

PARAM_TYPES = {
    "temperature": float, "top_p": float, "top_k": int, "min_p": float,
    "repeat_penalty": float, "presence_penalty": float, "seed": int,
    "num_ctx": int, "num_predict": int, "think": bool,
}

SESSION_KEYS = ("model", "system", "params", "summary", "messages", "used", "loaded")


def dim(text):
    return f"\033[2m{text}\033[0m"


def estimate_tokens(messages):
    """Rough guess (4 chars per token), used only until the server gives a real count."""
    return sum(len(json.dumps(m, ensure_ascii=False)) for m in messages) // 4


class BaseAgent:
    default_label = "model default"  # shown by /set for parameters never set
    ignored_params = {}              # parameter name -> warning shown when it is set

    def __init__(self, model, host, skills_dir=None):
        self.model, self.host = model, host.rstrip("/")
        self.system = "You are a helpful assistant. Be concise."
        self.params = {"temperature": 0.7, "num_ctx": 32768, "num_predict": 1024, "think": False}
        self.skills, self.skill_problems = skills.discover(skills_dir) if skills_dir else ({}, [])
        self.clear()

    # --- For each agent file to provide ---

    def call(self, messages, expected, tools=None, show=True, **overrides):
        """Send one request, printing the reply as it streams if `show` is set.

        `expected` is the approximate prompt size in tokens; `overrides` replace
        entries in self.params. Returns the assistant message and a dict of stats:
        finish (reason), generated (tokens), used (prompt + generated tokens, or
        None if unknown), speed (tokens/s) and seconds.
        """
        raise NotImplementedError

    def tool_message(self, call, result):
        return {"role": "tool", "tool_call_id": call.get("id", ""), "content": result}

    # --- State ---

    def clear(self):
        self.messages = []   # everything except the system prompt
        self.summary = ""    # replaces turns removed by compaction
        self.loaded = {}     # loaded skills: name -> instructions
        self.used = None     # real token count after the last call, if known
        self.last = None     # stats for the last call

    def prompt(self):
        """The full message list for the next request."""
        parts = [self.system]
        if self.skills:
            parts.append("Skills hold instructions for particular tasks. If a request matches one "
                         "that isn't loaded yet, call load_skill before answering.\n" +
                         "\n".join(f"- {s.name}: {s.description}" for s in self.skills.values()))
        # A skill the model loaded is in the history as a tool result. If it was loaded
        # with /skill, or compaction removed that result, include it here instead.
        in_history = {m["content"] for m in self.messages if m["role"] == "tool"}
        parts += [text for text in self.loaded.values() if text not in in_history]
        if self.summary:
            parts.append("Summary of the earlier conversation:\n" + self.summary)
        return [{"role": "system", "content": "\n\n".join(parts)}] + self.messages

    def context_used(self):
        return self.used if self.used is not None else estimate_tokens(self.prompt())

    # --- Tools and skills ---

    def tools(self):
        """The tools on offer now. Other sources of tools can be added here."""
        if not self.skills:
            return TOOLS
        name = {"type": "string", "enum": list(self.skills)}
        return {**TOOLS, "load_skill": {
            "description": "Load the full instructions of a skill.",
            "parameters": {"type": "object", "properties": {"name": name}, "required": ["name"]},
            "run": self.load_skill,
        }, "read_skill_file": {
            "description": "Read an extra file that a loaded skill refers to.",
            "parameters": {"type": "object", "required": ["name", "path"], "properties": {
                "name": name, "path": {"type": "string", "description": "e.g. schema.md"}}},
            "run": lambda name, path: self.find_skill(name).read(path),
        }}

    def tool_schemas(self):
        return [{"type": "function", "function": {
            "name": name, "description": t["description"], "parameters": t["parameters"]}}
            for name, t in self.tools().items()]

    def run_tool(self, call):
        """Run one tool call from the model and return the message to send back."""
        name, args = call["function"]["name"], call["function"].get("arguments") or {}
        try:
            if isinstance(args, str):  # the OpenAI format sends arguments as a JSON string
                args = json.loads(args)
            tools = self.tools()
            if name not in tools:
                raise ValueError(f"no tool named {name}")
            result = str(tools[name]["run"](**args))
        except Exception as e:  # report failures to the model so it can recover
            result = f"Error: {type(e).__name__}: {e}"
        short = " ".join(result.split())  # one line in the display; the model gets it all
        if len(short) > 100:
            short = f"{short[:100]}... ({len(result)} characters)"
        print(dim(f"[tool {name}({args if isinstance(args, str) else json.dumps(args)}) -> {short}]"))
        return self.tool_message(call, result)

    def find_skill(self, name):
        if name not in self.skills:
            raise ValueError(f"no skill named {name}; available: {', '.join(self.skills) or 'none'}")
        return self.skills[name]

    def load_skill(self, name):
        if name in self.loaded:
            return f"The skill {name} is already loaded. Follow its instructions above."
        text = self.find_skill(name).instructions()
        self.loaded[name] = text
        return text

    # --- The agent loop ---

    def ask(self, query):
        """Call the model, run any tools it asks for, and repeat until it answers."""
        pending = {"role": "user", "content": query}
        if self.context_used() + estimate_tokens([pending]) > COMPACT_AT * self.params["num_ctx"]:
            print(dim("[context nearly full, compacting]"))
            self.compact()
        start, used, loaded = len(self.messages), self.used, dict(self.loaded)
        self.messages.append(pending)
        new = [pending]  # messages the last token count doesn't cover
        try:
            for _ in range(MAX_TOOL_ROUNDS):
                expected = (estimate_tokens(self.prompt()) if self.used is None
                            else self.used + estimate_tokens(new))
                reply, self.last = self.call(self.prompt(), expected, self.tool_schemas())
                self.messages.append(reply)
                self.used = self.last["used"]
                if self.last["finish"] == "length":
                    print(dim("[reply cut off: raise num_predict or num_ctx]"))
                if not reply.get("tool_calls"):
                    return
                new = [self.run_tool(call) for call in reply["tool_calls"]]
                self.messages += new
            print(dim(f"[stopped after {MAX_TOOL_ROUNDS} model calls]"))
        except BaseException:  # includes Ctrl-C: undo the unfinished turn
            del self.messages[start:]
            self.used, self.loaded = used, loaded
            raise

    def compact(self):
        """Replace all but the most recent turns with a model-written summary."""
        starts = [i for i, m in enumerate(self.messages) if m["role"] == "user"]
        keep = min(KEEP_TURNS, len(starts) - 1)
        if keep < 1:
            print(dim("[nothing to compact: need at least two turns]"))
            return
        cut = starts[-keep]
        lines = [f"Earlier summary: {self.summary}"] if self.summary else []
        skill_texts = set(self.loaded.values())  # kept in full by prompt(), so not summarized
        for m in self.messages[:cut]:
            if m.get("content") and m["content"] not in skill_texts:
                lines.append(f"{m['role']}: {m['content']}")
        request = [
            {"role": "system", "content":
                "You write notes on conversations. Read the transcript and list the facts needed "
                "to continue it, as short third-person bullet points, under 150 words in total. "
                "Keep names, numbers, decisions, user preferences and open questions. "
                "Do not reply to the user or add anything that is not in the transcript."},
            {"role": "user", "content":
                "<transcript>\n" + "\n\n".join(lines) + "\n</transcript>\n\nWrite the notes."}]
        before = self.context_used()
        # Normally num_ctx is big enough; grow it if the user has lowered it since.
        expected = estimate_tokens(request)
        num_ctx = max(self.params["num_ctx"], expected + 1024)
        reply, _ = self.call(request, expected, show=False, think=False, temperature=0.2,
                             num_predict=400, num_ctx=num_ctx)
        if not reply["content"].strip():
            raise RuntimeError("the model returned an empty summary; history left unchanged")
        self.summary = reply["content"].strip()
        self.messages = self.messages[cut:]
        self.used = None
        print(dim(f"[compacted {before} -> ~{self.context_used()} tokens, "
                  f"kept last {keep} turn(s)]\n{self.summary}"))

    # --- Commands ---

    def stats(self):
        used, limit = self.context_used(), self.params["num_ctx"]
        mark = "" if self.used is not None else "~"
        print(f"  context  {mark}{used} / {limit} tokens ({used / limit:.0%}), "
              f"auto-compacts at {COMPACT_AT:.0%}")
        print(f"  history  {len(self.messages)} messages, summary: {'yes' if self.summary else 'no'}")
        if self.loaded:
            print(f"  skills   {', '.join(self.loaded)}")
        if self.last:
            print(f"  last     {self.last['generated']} tokens generated at "
                  f"{self.last['speed']:.1f} tokens/s, {self.last['seconds']:.1f}s total")

    def show_skills(self):
        for s in self.skills.values():
            print(f"  {s.name}{' [loaded]' if s.name in self.loaded else ''}: {s.description}")
        for problem in self.skill_problems:
            print(f"  skipped {problem}")
        if not self.skills and not self.skill_problems:
            print("  no skills found")

    def use_skill(self, arg):
        name, _, question = arg.partition(" ")
        if not name:
            raise ValueError("usage: /skill NAME [text]")
        if name not in self.loaded:
            self.load_skill(name)
            self.used = None  # the prompt has grown
            print(dim(f"[loaded skill {name}]"))
        elif not question:
            print(dim(f"[skill {name} is already loaded]"))
        if question.strip():
            self.ask(question.strip())

    def set_param(self, arg):
        if not arg:
            for name in PARAM_TYPES:
                print(f"  {name:17}{self.params.get(name, f'({self.default_label})')}")
            return
        name, _, raw = arg.partition(" ")
        kind = PARAM_TYPES.get(name)
        if not kind:
            raise ValueError("usage: /set [name [value]]; names: " + ", ".join(PARAM_TYPES))
        if not raw.strip():
            print(f"  {name} = {self.params.get(name, f'({self.default_label})')}")
            return
        raw = raw.strip()
        if kind is bool:
            if raw.lower() not in ("true", "false"):
                raise ValueError(f"{name} must be true or false")
            value = raw.lower() == "true"
        else:
            value = kind(raw)
        if name == "num_ctx" and value < 1024:
            raise ValueError("num_ctx must be at least 1024")
        self.params[name] = value
        print(f"  {name} = {value}")
        if name in self.ignored_params:
            print(dim(f"  [{self.ignored_params[name]}]"))

    def save(self, path):
        with open(path, "w") as f:
            json.dump({k: getattr(self, k) for k in SESSION_KEYS}, f, indent=2, ensure_ascii=False)
        print(f"  saved {path}")

    def load(self, path):
        with open(path) as f:
            data = {"loaded": {}, **json.load(f)}  # older sessions have no "loaded"
        values = {k: data[k] for k in SESSION_KEYS}  # check every key before changing anything
        self.clear()
        for k, v in values.items():
            setattr(self, k, v)
        print(f"  loaded {path} ({len(self.messages)} messages)")

    def command(self, line):
        """Run a slash command. Returns False to exit."""
        name, _, arg = line.partition(" ")
        arg = arg.strip()
        if name in ("/quit", "/exit"):
            return False
        if name == "/system":
            if arg:
                self.system, self.used = arg, None
            print(f"  {self.system}")
        elif name == "/set":
            self.set_param(arg)
        elif name == "/model":
            if arg:
                self.model, self.used = arg, None
            print(f"  {self.model}")
        elif name == "/skills":
            self.show_skills()
        elif name == "/skill":
            self.use_skill(arg)
        elif name == "/stats":
            self.stats()
        elif name == "/compact":
            self.compact()
        elif name == "/history":
            print(json.dumps(self.prompt(), indent=2, ensure_ascii=False))
        elif name == "/clear":
            self.clear()
            print("  cleared")
        elif name in ("/save", "/load"):
            if not arg:
                raise ValueError(f"usage: {name} <file>")
            (self.save if name == "/save" else self.load)(arg)
        else:
            print(HELP)
        return True


def main(agent_class, description):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--model", default="qwen3.5:4b")
    p.add_argument("--host", default="http://127.0.0.1:11434")
    p.add_argument("--system", help="system prompt")
    p.add_argument("--skills", metavar="DIR", default=str(SKILLS_DIR), help="folder of skills")
    p.add_argument("query", nargs="?", help="ask one question and exit")
    a = p.parse_args()
    if a.skills != str(SKILLS_DIR) and not Path(a.skills).is_dir():
        p.error(f"no such folder: {a.skills}")
    agent = agent_class(a.model, a.host, a.skills)
    if a.system:
        agent.system = a.system
    if not a.query:
        print(f"{agent.model} | {len(agent.skills)} skill(s) | /help for commands, Ctrl-D to exit")
        for problem in agent.skill_problems:
            print(f"Skipped skill {problem}")
    while True:
        try:
            line = a.query or input("\n> ").strip()
            if line.startswith("/") and not a.query:
                if not agent.command(line):
                    break
            elif line:
                agent.ask(line)
        except EOFError:
            print()
            break
        except KeyboardInterrupt:
            print("\n[interrupted; Ctrl-D to exit]")
        except urllib.error.HTTPError as e:
            print(f"Server error {e.code}: {e.read().decode(errors='replace')}")
        except urllib.error.URLError as e:
            print(f"Cannot reach the server at {agent.host}: {e.reason}")
        except (OSError, ValueError, KeyError, RuntimeError) as e:
            print(f"Error: {e}")
        if a.query:
            break
