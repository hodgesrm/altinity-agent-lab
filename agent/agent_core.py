"""Everything except talking to the model: tools, skills, MCP, history, compaction
and commands. agent.py subclasses BaseAgent and implements call() and models().
"""
import argparse
import json
import sys
import urllib.error
from datetime import datetime
from pathlib import Path

import mcp_tools
import skills

try:
    import readline  # noqa: F401  (line editing and history for input())
except ImportError:
    pass

COMPACT_AT = 0.75     # auto-compact when the next prompt would pass this share of num_ctx
KEEP_TURNS = 2        # recent turns kept word for word when compacting
MAX_TOOL_ROUNDS = 12  # model calls allowed per query
SKILLS_DIR = Path(__file__).resolve().parent / "skills"
MCP_CONFIG = Path(__file__).resolve().parent / "mcp.json"

HELP = """\
  /system [text]       show or replace the system prompt
  /set [name [value]]  show or change settings, e.g. /set temperature 0.2
                       /set verbose true shows each HTTP request and response
  /model [name]        list the models, or switch to one
  /skills              list skills
  /skill NAME [text]   load a skill, and optionally ask something
  /mcp                 list MCP servers and their tools
  /mcp connect NAME    connect to a server; /mcp disconnect NAME to stop using it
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
    "verbose": bool,  # for the agent itself; kept in self.verbose, not sent to the model
}

SESSION_KEYS = ("model", "system", "params", "summary", "messages", "used", "loaded")


def dim(text):
    return f"\033[2m{text}\033[0m"


def printable(text):
    """Show control characters as codes, so text from a model can't disguise itself."""
    return "".join(c if c.isprintable() or c in "\n\t" else f"\\x{ord(c):02x}" for c in text)


def estimate_tokens(messages):
    """Rough guess (4 chars per token), used only until Ollama gives a real count."""
    return sum(len(json.dumps(m, ensure_ascii=False)) for m in messages) // 4


class BaseAgent:
    def __init__(self, model, host, skills_dir=None, mcp_config=None):
        self.model, self.host = model, host.rstrip("/")
        self.system = "You are a helpful assistant. Be concise."
        self.params = {"temperature": 0.7, "num_ctx": 32768, "num_predict": 1024, "think": False}
        self.verbose = False   # log HTTP requests and responses
        self.skills, self.skill_problems = skills.discover(skills_dir) if skills_dir else ({}, [])
        self.mcp_config = mcp_config
        self.servers = {}      # connected MCP servers, by name
        self.approved = set()  # MCP tools the user has allowed for this session
        self.can_call_tools = True  # whether the model can; see check_model()
        self.clear()

    # --- For the agent file to provide ---

    def call(self, messages, tools=None, show=True, **overrides):
        """Send one request, printing the reply as it streams if `show` is set.

        `overrides` replace entries in self.params. Returns the assistant message and a dict of stats:
        finish (reason), generated (tokens), used (prompt + generated tokens, or
        None if unknown), speed (tokens/s) and seconds.
        """
        raise NotImplementedError

    def models(self):
        """The models available, as dicts: name, size (bytes) and tools (can it call them?)."""
        raise NotImplementedError

    def log(self, text, data=None):
        """With the verbose setting on, write text and optional JSON data to standard error."""
        if self.verbose:
            if data is not None:
                text += "\n" + json.dumps(data, indent=2, ensure_ascii=False)
            sys.stdout.flush()
            text = printable(text)
            print(dim(text) if sys.stderr.isatty() else text, file=sys.stderr, flush=True)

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
        offered = self.offered_skills()
        if offered:
            parts.append("Skills hold instructions for particular tasks. If a request matches one "
                         "that isn't loaded yet, call load_skill before answering.\n" +
                         "\n".join(f"- {s.name}: {s.description}" for s in offered.values()))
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
        """The tools on offer now: built in, for skills, and from MCP servers.

        MCP tools are named server__tool and need approval unless trusted.
        Empty if the model can't call tools, because Ollama refuses requests that offer them.
        """
        if not self.can_call_tools:
            return {}
        return {**TOOLS, **self.skill_tools(), **{
            f"{server.name}__{name}": {
                "description": tool.get("description", ""), "parameters": tool.get("inputSchema", {"type": "object"}),
                "needs_approval": name not in server.settings.get("trusted", []),
                "run": lambda server=server, name=name, **args: server.call(name, args),
            } for server in self.servers.values() for name, tool in server.tools.items()}}

    def offered_skills(self):
        """Skills the model may load now: those whose needed tool, if any, is connected."""
        if not self.can_call_tools:  # loading a skill is a tool call
            return {}
        connected = {tool for server in self.servers.values() for tool in server.tools}
        return {name: s for name, s in self.skills.items()
                if not s.needs_tool or s.needs_tool in connected}

    def skill_tools(self):
        offered = self.offered_skills()
        if not offered:
            return {}
        name = {"type": "string", "enum": list(offered)}
        return {"load_skill": {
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

    def run_tool(self, call, repeated=False):
        """Run one tool call from the model and return the message to send back.

        An MCP call that is `repeated` within a question isn't run again: small models
        can get stuck making the same call over and over.
        """
        name, args = call["function"]["name"], call["function"].get("arguments") or {}
        try:
            tools = self.tools()
            if name not in tools:
                raise ValueError(f"no tool named {name}")
            if repeated and "needs_approval" in tools[name]:  # only MCP tools have this
                result = ("You already made this exact call, and its result is above. "
                          "Make a different call, or answer the user now.")
            elif tools[name].get("needs_approval") and not self.approve(name, args):
                result = ("The user did not allow this call. Do not try it again. "
                          "Tell the user what you wanted to do and why.")
            else:
                result = str(tools[name]["run"](**args))
        except Exception as e:  # report failures to the model so it can recover
            result = f"Error: {type(e).__name__}: {e}"
        short = " ".join(result.split())  # one line in the display; the model gets it all
        if len(short) > 100:
            short = f"{short[:100]}... ({len(result)} characters)"
        print(dim(printable(f"[tool {name}({json.dumps(args, ensure_ascii=False)}) -> {short}]")))
        return {"role": "tool", "tool_call_id": call.get("id", ""), "tool_name": name, "content": result}

    def approve(self, name, args):
        """Ask the user whether an MCP call may run."""
        if name in self.approved:
            return True
        print(f"\nThe model wants to use {name}:")
        for key, value in args.items():
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            print(printable(f"  {key}: " + text.strip().replace("\n", "\n    ")))
        if not sys.stdin.isatty():
            print("  Not allowed: there is no terminal to ask on.")
            return False
        try:
            answer = input("Allow? [y]es, [n]o, [a]lways for this tool: ").strip().lower()
        except EOFError:
            print()
            return False
        if answer in ("a", "always"):
            self.approved.add(name)
        return answer in ("y", "yes", "a", "always")

    def connect(self, name):
        config = mcp_tools.load_config(self.mcp_config) if self.mcp_config else {}
        if name not in config:
            raise ValueError(f"no MCP server named {name}; available: {', '.join(config) or 'none'}")
        server = mcp_tools.Server(name, config[name])
        server.connect()
        self.servers[name] = server
        self.used = None  # the tools' descriptions add to the prompt
        print(f"  connected to {name}: {', '.join(server.tools) or 'no tools'}")
        if not self.can_call_tools:
            print(f"  WARNING: {self.model} can't call tools, so it can't use {name}. "
                  "Switch to another model with /model NAME.")

    def disconnect(self, name):
        if name not in self.servers:
            raise ValueError(f"not connected to {name}")
        del self.servers[name]
        self.approved = {tool for tool in self.approved if not tool.startswith(name + "__")}
        self.used = None
        print(f"  disconnected from {name}")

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
        made = []  # tool calls made for this question
        try:
            for calls_left in reversed(range(MAX_TOOL_ROUNDS)):
                prompt = self.prompt()
                if not calls_left:  # without tools, the model has to answer with what it has
                    prompt.append({"role": "user", "content":  # sent once, not kept
                                   "You can't use any more tools. Answer my question now with "
                                   "what you have found, and say what is still uncertain."})
                    print(dim(f"[{MAX_TOOL_ROUNDS - 1} rounds of tools used, asking for an answer]"))
                reply, self.last = self.call(prompt, self.tool_schemas() if calls_left else None)
                if not calls_left and reply.pop("tool_calls", None) and not reply["content"].strip():
                    raise RuntimeError("the model kept asking for tools and gave no answer; "
                                       "try again, or ask something more specific")
                self.messages.append(reply)
                self.used = self.last["used"]
                if self.last["finish"] == "length":
                    print(dim("[reply cut off: raise num_predict or num_ctx]"))
                if not reply.get("tool_calls"):
                    return
                for call in reply["tool_calls"]:
                    key = (call["function"]["name"], call["function"].get("arguments"))
                    self.messages.append(self.run_tool(call, repeated=key in made))
                    made.append(key)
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
        num_ctx = max(self.params["num_ctx"], estimate_tokens(request) + 1024)
        reply, _ = self.call(request, show=False, think=False, temperature=0.2,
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

    def show_models(self):
        """List the models, with a star by the active one."""
        models = sorted(self.models(), key=lambda m: m["name"])
        active = self.full_name(self.model)
        if active not in [m["name"] for m in models]:
            print(f"* {self.model}  (not downloaded)")
        width = max((len(m["name"]) for m in models), default=0)
        for m in models:
            print(f"{'*' if m['name'] == active else ' '} {m['name']:{width}}  "
                  f"{m['size'] / 1e9:5.1f} GB{'' if m['tools'] else '  (cannot call tools)'}")

    def switch_model(self, name):
        if self.full_name(name) not in [m["name"] for m in self.models()]:
            raise ValueError(f"{name} is not downloaded. /model lists those that are; "
                             f"to get it, run: ollama pull {name}")
        self.model, self.used = name, None
        print(f"  now using {name}")
        self.check_model()

    def check_model(self):
        """Find out whether the model can call tools, and warn if it can't."""
        try:
            found = {m["name"]: m["tools"] for m in self.models()}
        except (OSError, ValueError, KeyError):
            found = {}  # the next question will report the problem
        self.can_call_tools = found.get(self.full_name(self.model), True)
        if not self.can_call_tools:
            print(f"  WARNING: {self.model} can't call tools. You can chat with it, but these won't work:\n"
                  "    - MCP servers, including clickhouse: it can't query your database\n"
                  "    - built-in tools, such as get_time\n"
                  "    - loading skills by itself\n"
                  "  It may make up answers instead. /model lists the models you have.")

    @staticmethod
    def full_name(model):
        return model if ":" in model else model + ":latest"  # as Ollama lists it

    def show_skills(self):
        for s in self.skills.values():
            print(f"  {s.name}{' [loaded]' if s.name in self.loaded else ''}: {s.description}")
            if not self.can_call_tools:
                print(f"    not offered to the model, because {self.model} can't call tools")
            elif s.name not in self.offered_skills():
                print(f"    not offered to the model until a server with {s.needs_tool} is connected")
        for problem in self.skill_problems:
            print(f"  skipped {problem}")
        if not self.skills and not self.skill_problems:
            print("  no skills found")

    def mcp(self, arg):
        action, _, name = arg.partition(" ")
        if action in ("connect", "disconnect") and name.strip():
            (self.connect if action == "connect" else self.disconnect)(name.strip())
            return
        if arg:
            raise ValueError("usage: /mcp, /mcp connect NAME or /mcp disconnect NAME")
        config = mcp_tools.load_config(self.mcp_config) if self.mcp_config else {}
        if config and not self.can_call_tools:
            print(f"  WARNING: {self.model} can't call tools, so it can't use these servers.")
        for name in config:
            server = self.servers.get(name)
            print(f"  {name}: {'connected' if server else 'not connected'}, {config[name]['url']}")
            for tool in server.tools if server else ():
                allowed = (tool in server.settings.get("trusted", [])
                           or f"{name}__{tool}" in self.approved)
                print(f"    {tool} ({'runs without asking' if allowed else 'asks first'})")
        if not config:
            print("  no MCP servers configured")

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
        current = {**self.params, "verbose": self.verbose}
        if not arg:
            for name in PARAM_TYPES:
                print(f"  {name:17}{current.get(name, '(model default)')}")
            return
        name, _, raw = arg.partition(" ")
        kind = PARAM_TYPES.get(name)
        if not kind:
            raise ValueError("usage: /set [name [value]]; names: " + ", ".join(PARAM_TYPES))
        if not raw.strip():
            print(f"  {name} = {current.get(name, '(model default)')}")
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
        if name == "verbose":
            self.verbose = value
        else:
            self.params[name] = value
        print(f"  {name} = {value}")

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
        self.check_model()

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
            self.switch_model(arg) if arg else self.show_models()
        elif name == "/skills":
            self.show_skills()
        elif name == "/skill":
            self.use_skill(arg)
        elif name == "/mcp":
            self.mcp(arg)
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
    p.add_argument("--mcp", metavar="NAME", action="append", default=[],
                   help="connect to an MCP server at startup; may be repeated")
    p.add_argument("--mcp-config", metavar="FILE", default=str(MCP_CONFIG), help="list of MCP servers")
    p.add_argument("--verbose", action="store_true",
                   help="show each HTTP request to Ollama and its response, on standard error "
                        "(default: off; same as /set verbose true)")
    p.add_argument("query", nargs="?", help="ask one question and exit")
    a = p.parse_args()
    if a.skills != str(SKILLS_DIR) and not Path(a.skills).is_dir():
        p.error(f"no such folder: {a.skills}")
    if a.mcp_config != str(MCP_CONFIG) and not Path(a.mcp_config).is_file():
        p.error(f"no such file: {a.mcp_config}")
    agent = agent_class(a.model, a.host, a.skills, a.mcp_config)
    if a.system:
        agent.system = a.system
    if not a.query:
        print(f"{agent.model} | {len(agent.skills)} skill(s) | /help for commands, Ctrl-D to exit")
        for problem in agent.skill_problems:
            print(f"Skipped skill {problem}")
    agent.check_model()
    agent.verbose = a.verbose  # set after the check, so the log starts with the first question
    for name in a.mcp:
        try:
            agent.connect(name)
        except (ValueError, RuntimeError) as e:
            p.exit(1, f"Error: {e}\n")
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
            print(f"Ollama error {e.code}: {e.read().decode(errors='replace')}")
        except urllib.error.URLError as e:
            print(f"Cannot reach Ollama at {agent.host}: {e.reason}")
        except (OSError, ValueError, KeyError, RuntimeError) as e:
            print(f"Error: {e}")
        if a.query:
            break
