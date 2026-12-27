# Agent tests

A basic check that an agent implementation works. The same tests run against any agent file. Only the Python standard library is needed.

## Run

From the `agent` directory, give the agent's file:

```bash
python3 tests/test_agent.py agent-openai.py
python3 tests/test_agent.py agent-ollama.py
```

Two more files test the shared parts: how skill files are read, and the MCP client, using the small server in `fake_mcp.py`. They need no model, agent or ClickHouse:

```bash
python3 tests/test_skills.py
python3 tests/test_mcp.py
```

The exit code is 0 if everything passes. A full run takes about 40 seconds on a Radeon 860M, and needs Ollama running with `qwen3.5:4b`.

| Option | Effect |
|---|---|
| `--offline` | Run only the tests that need no model (under a second) |
| `-k TEXT` | Run only tests whose name contains `TEXT`, e.g. `-k compaction` |
| `--model NAME` | Test with another model |
| `--host URL` | Use another server address |

Run one agent at a time: they load the model with different context sizes, so running both at once makes Ollama keep reloading it.

## What is tested

- **Offline:** skill commands, MCP commands and approval, `/set`, `/system`, `/history`, `/clear`, `/save`, `/load` and `/quit`, bad input, and an unreachable server.
- **Live:** the model loading a skill, using an MCP tool, answering when it runs out of tool calls, skills surviving compaction, replies, system prompt, memory of earlier turns, reply length limit, tool calls, manual and automatic compaction, oversized messages, and the command line.

Live tests depend on what the model says. They use temperature 0 and simple questions, but a different or smaller model may fail some of them.

## What an agent must provide

The easiest way is to subclass `BaseAgent` from `agent_core.py` and write `call()`, as `agent-ollama.py` does. That provides everything below.

A Python file that can be run as a script and defines:

- `TOOLS`: a dict that includes `get_time`, whose `"run"` entry is the function to call
- `Agent(model, host, skills_dir=None, mcp_config=None)`, with no skills or MCP servers if they are not given:

| Member | Meaning |
|---|---|
| `model`, `system`, `summary` | Strings; `summary` is empty until compaction |
| `params` | Dict with at least `temperature`, `seed` (once set), `num_ctx`, `num_predict`, `think` |
| `messages` | List of `{"role", "content"}` dicts, without the system prompt |
| `loaded` | Dict of loaded skills: name to instructions |
| `ask(query)` | Answer a query, print the reply and record the turn; on failure, raise and leave `messages` unchanged |
| `command(line)` | Run a slash command; return `False` only to exit; raise `ValueError` for bad input |
| `prompt()` | The messages to send, starting with the system prompt, skills and summary |
| `context_used()` | Tokens in use, exact or estimated |

Compaction must keep the last two turns unchanged. As a script, it must accept `--model`, `--host`, `--system` and an optional question.
