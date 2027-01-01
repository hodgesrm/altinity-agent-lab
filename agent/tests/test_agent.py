#!/usr/bin/env python3
"""Basic validation for any agent implementation. See tests/README.md.

    python3 tests/test_agent.py agent.py
"""
import argparse
import contextlib
import copy
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from fake_mcp import FakeMCP

sys.dont_write_bytecode = True  # keep __pycache__ out of the project

DEAD_HOST = "http://127.0.0.1:1"  # nothing listens here
CONFIG = None                     # command-line arguments, set by main()
agent_module = None               # the implementation under test, set by main()


def load_agent(path):
    sys.path.insert(0, os.path.dirname(path))  # so the agent can import its shared modules
    spec = importlib.util.spec_from_file_location("agent_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def quiet(func, *args):
    """Call func, returning (result, what it printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = func(*args)
    return result, out.getvalue()


def turns(count, filler=""):
    """A made-up conversation whose first turn holds a fact worth remembering."""
    messages = [{"role": "user", "content": "My project is called Bluebird. " + filler},
                {"role": "assistant", "content": "Noted: your project is called Bluebird."}]
    for i in range(1, count):
        messages += [{"role": "user", "content": f"Question {i}. {filler}"},
                     {"role": "assistant", "content": f"Answer {i}."}]
    return messages


def make_skill(folder, name, description, body, header="", **files):
    """Write a skill folder. Extra files are given as name="text" and saved as name.md."""
    path = os.path.join(folder, name)
    os.makedirs(path)
    files["SKILL"] = f"---\nname: {name}\ndescription: {description}\n{header}---\n{body}\n"
    for stem, text in files.items():
        with open(os.path.join(path, stem + ".md"), "w") as f:
            f.write(text)


def make_door_skill(test):
    """A folder with one skill holding a fact no model could guess."""
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    make_skill(folder.name, "door-codes", "Door codes for the office. Use for any question about doors.",
               "The front door code is 7421.", garage="The garage code is 9035.")
    return folder.name


class OfflineTests(unittest.TestCase):
    """Commands and state. These never contact a model."""

    def setUp(self):
        self.agent = agent_module.Agent("no-model", DEAD_HOST)

    def test_set_changes_parameters(self):
        for line, name, value in [("/set temperature 0.2", "temperature", 0.2),
                                  ("/set num_ctx 8192", "num_ctx", 8192),
                                  ("/set think true", "think", True)]:
            with self.subTest(line):
                quiet(self.agent.command, line)
                self.assertEqual(self.agent.params[name], value)

    def test_set_name_shows_current_value(self):
        quiet(self.agent.command, "/set num_ctx 8192")
        before = dict(self.agent.params)
        _, out = quiet(self.agent.command, "/set num_ctx")
        self.assertIn("num_ctx", out)
        self.assertIn("8192", out)
        _, out = quiet(self.agent.command, "/set top_p")  # never set, so no value to show
        self.assertIn("default", out)
        self.assertEqual(self.agent.params, before, "showing a value must not change it")

    def test_set_rejects_bad_input(self):
        before = dict(self.agent.params)
        for line in ("/set temperature warm", "/set no_such_parameter 1", "/set no_such_parameter", "/set think maybe"):
            with self.subTest(line), self.assertRaises(ValueError):
                quiet(self.agent.command, line)
        self.assertEqual(self.agent.params, before)

    def test_system_and_history(self):
        quiet(self.agent.command, "/system You are a pirate.")
        self.assertEqual(self.agent.system, "You are a pirate.")
        _, out = quiet(self.agent.command, "/history")
        self.assertIn("You are a pirate.", out)

    def test_clear_keeps_settings(self):
        quiet(self.agent.command, "/system Keep me.")
        quiet(self.agent.command, "/set temperature 0.2")
        self.agent.messages, self.agent.summary = turns(2), "old notes"
        quiet(self.agent.command, "/clear")
        self.assertEqual((self.agent.messages, self.agent.summary), ([], ""))
        self.assertEqual((self.agent.system, self.agent.params["temperature"]), ("Keep me.", 0.2))

    def test_save_and_load(self):
        quiet(self.agent.command, "/system Saved prompt.")
        quiet(self.agent.command, "/set temperature 0.2")
        self.agent.messages, self.agent.summary = turns(2), "saved notes"
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "session.json")
            quiet(self.agent.command, "/save " + path)
            other = agent_module.Agent("other-model", DEAD_HOST)
            quiet(other.command, "/load " + path)
        for name in ("model", "system", "params", "messages", "summary"):
            self.assertEqual(getattr(other, name), getattr(self.agent, name), name)

    def test_failed_load_changes_nothing(self):
        self.agent.messages = turns(1)
        with self.assertRaises(OSError):
            quiet(self.agent.command, "/load /no/such/file.json")
        self.assertEqual(self.agent.messages, turns(1))

    def test_compact_needs_two_turns(self):
        self.agent.messages = turns(1)
        quiet(self.agent.command, "/compact")
        self.assertEqual((self.agent.messages, self.agent.summary), (turns(1), ""))

    def test_unreachable_server_leaves_history_unchanged(self):
        self.agent.messages = turns(1)
        with self.assertRaises(OSError):
            quiet(self.agent.ask, "hello")
        self.assertEqual(self.agent.messages, turns(1))

    def test_model_lists_and_switches(self):
        models = [{"name": "small:latest", "size": 2 * 10**9, "tools": False},
                  {"name": "big:27b", "size": 17 * 10**9, "tools": True}]
        with mock.patch.object(self.agent, "models", return_value=models):
            _, out = quiet(self.agent.command, "/model")
            self.assertRegex(out, r"(?m)^\* no-model +\(not downloaded\)$")
            quiet(self.agent.command, "/model small")  # short for small:latest
            _, out = quiet(self.agent.command, "/model")
            self.assertEqual(out.splitlines(), ["  big:27b        17.0 GB",
                                                "* small:latest    2.0 GB  (cannot call tools)"])
            with self.assertRaisesRegex(ValueError, "ollama pull tpyo"):
                quiet(self.agent.command, "/model tpyo")
        with self.assertRaises(OSError):  # nothing is listening
            quiet(self.agent.command, "/model big:27b")
        self.assertEqual(self.agent.model, "small")

    def test_warns_about_a_model_that_cannot_call_tools(self):
        models = [{"name": "chat:2b", "size": 1, "tools": False}, {"name": "full:4b", "size": 1, "tools": True}]
        self.assertIn("get_time", self.agent.tools())
        with mock.patch.object(self.agent, "models", return_value=models):
            _, out = quiet(self.agent.command, "/model chat:2b")
            self.assertRegex(out, "WARNING: chat:2b can't call tools")
            self.assertIn("clickhouse", out)
            self.assertEqual(self.agent.tool_schemas(), [])
            _, out = quiet(self.agent.command, "/model full:4b")
            self.assertNotIn("WARNING", out)
            self.assertIn("get_time", self.agent.tools())

    def test_only_quit_ends_the_session(self):
        for line, expected in (("/quit", False), ("/stats", True), ("/help", True)):
            with self.subTest(line):
                self.assertIs(quiet(self.agent.command, line)[0], expected)


class FakeOllama(BaseHTTPRequestHandler):
    """Streams a fixed reply, or fails if the model is named "missing"."""

    def do_GET(self):
        self.answer(200, [{"models": [{"name": "chat:2b", "size": 1, "capabilities": ["completion"]},
                                      {"name": "full:4b", "size": 1, "capabilities": ["completion", "tools"]}]}])

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.received = body
        if body["model"] == "missing":
            self.answer(404, [{"error": "no such model"}])
        else:
            self.answer(200, [{"message": {"thinking": "Hmm."}}, {"message": {"content": "Good "}},
                              {"message": {"content": "day"}},
                              {"message": {"content": ""}, "done": True, "done_reason": "stop",
                               "prompt_eval_count": 5, "eval_count": 2, "eval_duration": 10**9}])

    def answer(self, status, lines):
        self.send_response(status)
        self.end_headers()
        self.wfile.write("".join(json.dumps(line) + "\n" for line in lines).encode())

    def log_message(self, *args):
        pass


class OfflineVerboseTests(unittest.TestCase):
    """The log of HTTP requests and responses, with a fake Ollama."""

    def setUp(self):
        http = HTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        self.agent = agent_module.Agent("m", f"http://127.0.0.1:{http.server_port}")

    def ask(self):
        """Returns what was printed, and what was logged."""
        with contextlib.redirect_stderr(io.StringIO()) as log:
            _, out = quiet(self.agent.ask, "hello")
        return out, log.getvalue()

    def test_off_by_default_and_can_be_switched(self):
        self.assertIn("verbose          False", quiet(self.agent.command, "/set")[1])
        plain, log = self.ask()
        self.assertEqual(log, "")
        quiet(self.agent.command, "/set verbose True")
        self.assertIn("verbose = True", quiet(self.agent.command, "/set verbose")[1])
        out, log = self.ask()
        self.assertEqual(out, plain)
        self.assertIn(f"--> POST {self.agent.host}/api/chat", log)
        self.assertIn('"content": "hello"', log)
        self.assertIn("<-- 200", log)
        self.assertIn('"content": "Good day"', log)  # joined, not piece by piece
        self.assertIn('"thinking": "Hmm."', log)
        self.assertIn('"eval_count": 2', log)
        self.assertNotIn("verbose", FakeOllama.received["options"])
        quiet(self.agent.command, "/set verbose false")
        self.assertEqual(self.ask()[1], "")

    def test_tools_are_sent_only_to_models_that_can_call_them(self):
        for model, expected in (("chat:2b", False), ("full:4b", True)):
            with self.subTest(model):
                quiet(self.agent.command, "/model " + model)
                self.ask()
                self.assertEqual("tools" in FakeOllama.received, expected)

    def test_errors_are_logged_and_still_reported(self):
        quiet(self.agent.command, "/set verbose true")
        self.agent.model = "missing"
        with contextlib.redirect_stderr(io.StringIO()) as log, \
                self.assertRaises(urllib.error.HTTPError) as caught:
            quiet(self.agent.ask, "hello")
        self.assertIn("<-- 404", log.getvalue())
        self.assertIn("no such model", log.getvalue())
        with caught.exception as e:
            self.assertIn(b"no such model", e.read())


class OfflineSkillTests(unittest.TestCase):
    """Skill commands and state. These never contact a model."""

    def setUp(self):
        self.agent = agent_module.Agent("no-model", DEAD_HOST, make_door_skill(self))

    def system_text(self):
        return self.agent.prompt()[0]["content"]

    def test_only_the_description_is_in_the_prompt_until_loaded(self):
        self.assertIn("Door codes for the office", self.system_text())
        self.assertNotIn("7421", self.system_text())
        quiet(self.agent.command, "/skill door-codes")
        self.assertIn("7421", self.system_text())

    def test_no_skills_leaves_the_prompt_alone(self):
        agent = agent_module.Agent("no-model", DEAD_HOST)
        self.assertEqual(agent.prompt()[0]["content"], agent.system)

    def test_skills_lists_skills_and_marks_loaded_ones(self):
        self.assertNotIn("[loaded]", quiet(self.agent.command, "/skills")[1])
        quiet(self.agent.command, "/skill door-codes")
        _, out = quiet(self.agent.command, "/skills")
        self.assertIn("door-codes [loaded]", out)

    def test_skill_rejects_bad_input(self):
        for line in ("/skill", "/skill no-such-skill"):
            with self.subTest(line), self.assertRaises(ValueError):
                quiet(self.agent.command, line)
        self.assertEqual(self.agent.loaded, {})

    def test_clear_unloads_skills(self):
        quiet(self.agent.command, "/skill door-codes")
        quiet(self.agent.command, "/clear")
        self.assertNotIn("7421", self.system_text())

    def test_save_and_load_keeps_loaded_skills(self):
        quiet(self.agent.command, "/skill door-codes")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "session.json")
            quiet(self.agent.command, "/save " + path)
            other = agent_module.Agent("no-model", DEAD_HOST)
            quiet(other.command, "/load " + path)
        self.assertIn("7421", other.prompt()[0]["content"])


def connect_fake(test, agent_args, skills_dir=None, **settings):
    """An agent connected to a fake MCP server named "shop"."""
    fake = FakeMCP()
    test.addCleanup(fake.close)
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    path = os.path.join(folder.name, "mcp.json")
    with open(path, "w") as f:
        json.dump({"servers": {"shop": {"url": fake.url, **settings}}}, f)
    agent = agent_module.Agent(*agent_args, skills_dir, path)
    quiet(agent.command, "/mcp connect shop")
    return agent, fake


@contextlib.contextmanager
def user_answers(*answers):
    """Act as a user at a terminal. Yields the mock, to count the questions asked."""
    with mock.patch("sys.stdin") as stdin, mock.patch("builtins.input", side_effect=answers) as asked:
        stdin.isatty.return_value = True
        yield asked


class OfflineMCPTests(unittest.TestCase):
    """MCP commands and approval, with a fake MCP server and no model."""

    CALL = {"id": "1", "function": {"name": "shop__find_order", "arguments": {"order_id": 42}}}

    def connect(self, **settings):
        return connect_fake(self, ("no-model", DEAD_HOST), **settings)

    def run_call(self, agent):
        message, out = quiet(agent.run_tool, self.CALL)
        return message["content"], out

    def test_connect_and_disconnect(self):
        agent, _ = self.connect()
        self.assertIn("shop__find_order", agent.tools())
        self.assertIn("shop: connected", quiet(agent.command, "/mcp")[1])
        quiet(agent.command, "/mcp disconnect shop")
        self.assertNotIn("shop__find_order", agent.tools())
        self.assertIn("shop: not connected", quiet(agent.command, "/mcp")[1])

    def test_mcp_rejects_bad_input(self):
        agent, _ = self.connect()
        for line in ("/mcp connect", "/mcp connect nowhere", "/mcp disconnect nowhere", "/mcp dance"):
            with self.subTest(line), self.assertRaises(ValueError):
                quiet(agent.command, line)

    def test_skill_is_offered_only_with_the_tool_it_needs(self):
        with tempfile.TemporaryDirectory() as folder:
            make_skill(folder, "orders", "How to look up orders.", "Ask for the number.",
                       header="metadata:\n  needs-tool: find_order\n")
            agent, _ = self.connect(skills_dir=folder)
            self.assertIn("How to look up orders", agent.prompt()[0]["content"])
            self.assertIn("load_skill", agent.tools())
            quiet(agent.command, "/mcp disconnect shop")
            self.assertEqual(agent.prompt()[0]["content"], agent.system)
            self.assertNotIn("load_skill", agent.tools())
            self.assertIn("not offered", quiet(agent.command, "/skills")[1])
            quiet(agent.command, "/skill orders")  # the user can still load it
            self.assertIn("Ask for the number", agent.prompt()[0]["content"])

    def test_model_that_cannot_call_tools(self):
        agent, _ = self.connect(skills_dir=make_door_skill(self))
        agent.can_call_tools = False
        self.assertEqual(agent.tools(), {})
        self.assertEqual(agent.prompt()[0]["content"], agent.system)
        self.assertIn("can't call tools", quiet(agent.command, "/skills")[1])
        self.assertIn("WARNING", quiet(agent.command, "/mcp")[1])
        quiet(agent.command, "/mcp disconnect shop")
        self.assertIn("it can't use shop", quiet(agent.command, "/mcp connect shop")[1])
        quiet(agent.command, "/skill door-codes")  # the user can still load it
        self.assertIn("7421", agent.prompt()[0]["content"])

    def test_yes_allows_one_call(self):
        agent, fake = self.connect()
        with user_answers("y", "n") as asked:
            self.assertIn("falcon-7731", self.run_call(agent)[0])
            self.assertNotIn("falcon-7731", self.run_call(agent)[0])
        self.assertEqual((asked.call_count, len(fake.calls)), (2, 1))

    def test_always_asks_once_until_disconnected(self):
        agent, fake = self.connect()
        with user_answers("a", "n") as asked:
            self.run_call(agent)
            self.run_call(agent)
            self.assertEqual((asked.call_count, len(fake.calls)), (1, 2))
            quiet(agent.command, "/mcp disconnect shop")
            quiet(agent.command, "/mcp connect shop")
            self.run_call(agent)
        self.assertEqual((asked.call_count, len(fake.calls)), (2, 2))

    def test_anything_but_yes_is_a_refusal(self):
        agent, fake = self.connect()
        for answer in ("", "n", "maybe", EOFError()):
            with self.subTest(repr(answer)), user_answers(answer):
                self.assertIn("did not allow", self.run_call(agent)[0])
        self.assertEqual(fake.calls, [])

    def test_refuses_without_a_terminal(self):
        agent, fake = self.connect()
        with mock.patch("sys.stdin", io.StringIO("y\n")):
            self.assertIn("did not allow", self.run_call(agent)[0])
        self.assertEqual(fake.calls, [])

    def test_trusted_tools_run_without_asking(self):
        agent, fake = self.connect(trusted=["find_order"])
        with user_answers() as asked:
            self.assertIn("falcon-7731", self.run_call(agent)[0])
        self.assertEqual((asked.call_count, len(fake.calls)), (0, 1))

    def script(self, agent, *replies):
        """Make the agent's model give these replies: text, or a tool call."""
        def call(messages, tools=None, show=True, **overrides):
            reply = replies[min(len(offered), len(replies) - 1)]
            offered.append(bool(tools))
            last_messages.append(messages[-1]["content"])
            message = {"role": "assistant", "content": reply if isinstance(reply, str) else ""}
            if not isinstance(reply, str):
                message["tool_calls"] = [reply]
            return message, {"finish": "stop", "generated": 1, "used": 10, "speed": 1, "seconds": 1}
        offered, last_messages = [], []
        self.last_messages = last_messages
        agent.call = call
        return offered

    def test_repeated_call_is_not_run_again(self):
        agent, fake = self.connect(trusted=["find_order"])
        other = {"id": "2", "function": {"name": "shop__find_order", "arguments": {"order_id": 7}}}
        self.script(agent, self.CALL, self.CALL, other, "Done.")
        quiet(agent.ask, "Where is my order?")
        self.assertEqual([args["order_id"] for _, args in fake.calls], [42, 7])
        self.assertIn("already made this exact call", agent.messages[4]["content"])
        self.script(agent, self.CALL, "Done.")  # a new question may make the call again
        quiet(agent.ask, "And now?")
        self.assertEqual(len(fake.calls), 3)

    def test_model_that_never_answers_is_an_error(self):
        agent, fake = self.connect(trusted=["find_order"])
        offered = self.script(agent, self.CALL)
        with self.assertRaisesRegex(RuntimeError, "gave no answer"):
            quiet(agent.ask, "Where is my order?")
        self.assertEqual((len(fake.calls), agent.messages), (1, []))
        self.assertEqual((offered[-2], offered[-1]), (True, False))
        self.assertIn("any more tools", self.last_messages[-1])
        self.assertNotIn("any more tools", self.last_messages[-2])

    def test_question_shows_hidden_characters(self):
        agent, _ = self.connect()
        call = {"id": "1", "function": {"name": "shop__find_order", "arguments": {"q": "DROP\x1b[2K\rSELECT"}}}
        with user_answers("n"):
            _, out = quiet(agent.run_tool, call)
        self.assertNotIn("\r", out)
        self.assertIn("DROP\\x1b[2K\\x0dSELECT", out)

    def test_server_failure_is_reported_to_the_model(self):
        agent, fake = self.connect(trusted=["find_order"])
        fake.close()
        self.assertIn("cannot reach shop", self.run_call(agent)[0])


class LiveTests(unittest.TestCase):
    """Real requests to the model server."""

    def setUp(self):
        self.agent = agent_module.Agent(CONFIG.model, CONFIG.host)
        # The same num_ctx throughout, so Ollama doesn't reload the model between tests.
        for setting in ("temperature 0", "seed 1", "num_ctx 2048", "num_predict 120"):
            quiet(self.agent.command, "/set " + setting)

    def test_model_command_marks_the_active_model(self):
        _, out = quiet(self.agent.command, "/model")
        self.assertEqual([line.split()[1] for line in out.splitlines() if line.startswith("*")],
                         [CONFIG.model if ":" in CONFIG.model else CONFIG.model + ":latest"])
        quiet(self.agent.command, "/model " + CONFIG.model)

    def test_reply_is_printed_and_recorded(self):
        _, out = quiet(self.agent.ask, "Say hello.")
        self.assertEqual([m["role"] for m in self.agent.messages], ["user", "assistant"])
        reply = self.agent.messages[-1]["content"]
        self.assertTrue(reply.strip(), "empty reply")
        self.assertIn(reply, out)
        self.assertGreater(self.agent.context_used(), 0)

    def test_system_prompt_is_used(self):
        quiet(self.agent.command, "/system Whatever the user says, reply with only the word BANANA.")
        quiet(self.agent.ask, "Hi, how are you?")
        self.assertIn("banana", self.agent.messages[-1]["content"].lower())

    def test_remembers_earlier_turns(self):
        self.agent.messages = turns(1)
        quiet(self.agent.ask, "What is my project called?")
        self.assertIn("bluebird", self.agent.messages[-1]["content"].lower())

    def test_num_predict_limits_the_reply(self):
        quiet(self.agent.command, "/set num_predict 5")
        quiet(self.agent.ask, "Write a long story about a river.")
        self.assertLess(len(self.agent.messages[-1]["content"]), 80)

    def test_tool_call(self):
        tool = {**agent_module.TOOLS["get_time"], "run": lambda: "Saturday 2001-02-03 04:05:06"}
        with mock.patch.dict(agent_module.TOOLS, {"get_time": tool}):
            quiet(self.agent.ask, "What year is it? Use the get_time tool.")
        results = [m["content"] for m in self.agent.messages if m["role"] == "tool"]
        self.assertIn("Saturday 2001-02-03 04:05:06", results, "the tool was not called")
        self.assertEqual(self.agent.messages[-1]["role"], "assistant")
        self.assertIn("2001", self.agent.messages[-1]["content"])

    def test_model_loads_a_skill_and_compaction_keeps_it(self):
        agent = agent_module.Agent(CONFIG.model, CONFIG.host, make_door_skill(self))
        agent.params = dict(self.agent.params)
        quiet(agent.ask, "What is the front door code?")
        self.assertIn("door-codes", agent.loaded, "the model did not load the skill")
        self.assertIn("7421", agent.messages[-1]["content"])
        self.assertNotIn("7421", agent.prompt()[0]["content"], "in the history, so not repeated")
        agent.messages += turns(3)
        quiet(agent.command, "/compact")
        self.assertFalse([m for m in agent.messages if m["role"] == "tool"])
        self.assertIn("The front door code is 7421.", agent.prompt()[0]["content"])

    def test_skill_command_with_a_question(self):
        agent = agent_module.Agent(CONFIG.model, CONFIG.host, make_door_skill(self))
        agent.params = dict(self.agent.params)
        quiet(agent.command, "/skill door-codes What is the garage code? It is in garage.md.")
        self.assertIn("9035", agent.messages[-1]["content"])

    def test_model_uses_an_mcp_tool(self):
        agent, fake = connect_fake(self, (CONFIG.model, CONFIG.host))
        agent.params = dict(self.agent.params)
        with user_answers("y", "y", "y"):
            quiet(agent.ask, "What is the tracking code of order 42? Look it up.")
        self.assertEqual(fake.calls[0], ("find_order", {"order_id": 42}))
        self.assertIn("falcon-7731", agent.messages[-1]["content"].lower())

    def test_model_answers_when_out_of_tool_calls(self):
        import agent_core
        with mock.patch.object(agent_core, "MAX_TOOL_ROUNDS", 2):
            quiet(self.agent.ask, "What time is it? Use the get_time tool.")
        self.assertEqual(self.agent.messages[-1]["role"], "assistant")
        self.assertTrue(self.agent.messages[-1]["content"].strip(), "empty reply")

    def test_manual_compaction(self):
        self.agent.messages = turns(5)
        recent, system = copy.deepcopy(self.agent.messages[-4:]), self.agent.system
        quiet(self.agent.command, "/compact")
        self.assertIn("bluebird", self.agent.summary.lower())
        self.assertEqual(self.agent.messages, recent, "the last two turns should be kept as is")
        self.assertEqual(self.agent.system, system)
        self.assertIn(self.agent.summary, self.agent.prompt()[0]["content"])

    def test_automatic_compaction(self):
        self.agent.messages = turns(6, filler="The quick brown fox jumps over the lazy dog. " * 25)
        before = self.agent.context_used()
        quiet(self.agent.ask, "Say OK.")
        self.assertTrue(self.agent.summary, "history was not compacted")
        self.assertLess(self.agent.context_used(), before)
        self.assertTrue(self.agent.messages[-1]["content"].strip(), "empty reply")

    def test_oversized_message_is_refused(self):
        with self.assertRaises((OSError, RuntimeError)) as caught:
            quiet(self.agent.ask, "word " * 6000)
        if hasattr(caught.exception, "close"):
            caught.exception.close()
        self.assertEqual(self.agent.messages, [])

    def run_cli(self, *args, **kwargs):
        return subprocess.run(
            [sys.executable, CONFIG.agent, "--model", CONFIG.model, "--host", CONFIG.host, *args],
            capture_output=True, text=True, timeout=120, **kwargs)

    def test_command_line_one_question(self):
        done = self.run_cli("--system", "Reply with only the word BANANA.", "Hello")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("banana", done.stdout.lower())

    def test_command_line_interactive(self):
        done = self.run_cli(input="/system Reply with only the word BANANA.\nHello\n/quit\n")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        # Once when /system echoes the prompt, once in the reply.
        self.assertGreaterEqual(done.stdout.lower().count("banana"), 2)


def main():
    global CONFIG, agent_module
    p = argparse.ArgumentParser(description="Validate an agent implementation.")
    p.add_argument("agent", help="the agent's Python file, e.g. agent.py")
    p.add_argument("--model", default="qwen3.5:4b")
    p.add_argument("--host", default="http://127.0.0.1:11434")
    p.add_argument("--offline", action="store_true", help="skip tests that need the model")
    p.add_argument("-k", metavar="TEXT", help="run only tests whose name contains TEXT")
    CONFIG = p.parse_args()
    CONFIG.agent = os.path.abspath(CONFIG.agent)
    if not os.path.isfile(CONFIG.agent):
        p.error(f"no such file: {CONFIG.agent}")
    agent_module = load_agent(CONFIG.agent)

    loader = unittest.TestLoader()
    if CONFIG.k:
        loader.testNamePatterns = [f"*{CONFIG.k}*"]
    suite = unittest.TestSuite(loader.loadTestsFromTestCase(case)
                               for case in [OfflineTests, OfflineVerboseTests, OfflineSkillTests, OfflineMCPTests] + [LiveTests] * (not CONFIG.offline))
    if not suite.countTestCases():
        p.error("no tests match")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())


if __name__ == "__main__":
    main()
