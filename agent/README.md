# The agent

A small command-line agent with no packages to install. There are two versions with the same commands:

| File | Contents |
|---|---|
| `agent-ollama.py` | Agent using Ollama's own API (`/api/chat`) |
| `agent-openai.py` | Agent using the OpenAI-compatible API (`/v1/chat/completions`) |
| `agent_core.py` | What both share: tools, approval, history, compaction, commands |
| `skills.py` | Finds and reads skills |
| `skills/` | The skills themselves |
| `mcp_tools.py` | Connects to MCP servers and calls their tools |
| `mcp.json` | The list of MCP servers |

It needs Python 3 and a running Ollama; see [../ollama](../ollama/README.md). Run all commands below from this `agent` directory.

## Run

```bash
python3 agent-ollama.py                              # interactive
python3 agent-ollama.py "What time is it?"           # one question, then exit
python3 agent-ollama.py --system "You are a pirate." # custom system prompt
```

`agent-openai.py` takes the same options. Use `--model` to choose another model, `--host` for another server address, `--skills` for another folder of skills, and `--mcp NAME` to connect to an MCP server.

### Differences between the versions

- **Context size:** `agent-ollama.py` asks Ollama for the size set by `num_ctx`. The OpenAI-compatible API has no such setting, so `agent-openai.py` enforces `num_ctx` itself, using an estimate.
- **`top_k`, `min_p`, `repeat_penalty`:** these are not in the OpenAI API, and `agent-openai.py` warns that Ollama ignores them there.
- **Saved sessions:** the file formats differ, so load a session with the version that saved it.

## Commands

| Command | Action |
|---|---|
| `/system [text]` | Show or replace the system prompt |
| `/set [name [value]]` | Show all parameters, show one, or change one, e.g. `/set temperature 0.2` |
| `/model [name]` | Show or switch the model |
| `/skills` | List skills and which are loaded |
| `/skill NAME [text]` | Load a skill, and optionally ask something |
| `/mcp` | List MCP servers and their tools |
| `/mcp connect NAME`, `/mcp disconnect NAME` | Start or stop using a server |
| `/stats` | Show context use, loaded skills and speed |
| `/compact` | Summarize older turns now |
| `/history` | Show the messages sent to the model |
| `/clear` | Forget the conversation, keeping the system prompt and settings |
| `/save FILE`, `/load FILE` | Write or read the session as JSON |
| `/quit` | Exit (or Ctrl-D) |

`/set think true` shows the model's reasoning, if the model supports it.

## Skills

A skill is a folder in `skills/` with a `SKILL.md` file, and optionally other text files it refers to:

```markdown
---
name: incident-report
description: Write an incident report in the standard format. Use when the user describes an outage.
---
Instructions for the model go here.
```

Only the name and description are in the system prompt at first. When a request matches, the model calls `load_skill` to get the instructions, and `read_skill_file` for any other files. To choose a skill yourself, use `/skill`. Try the example:

```bash
python3 agent-ollama.py "Write this up: checkout was down for all customers for 40 minutes after a bad deploy."
```

- Names use lowercase letters, digits and hyphens. Skills with errors are skipped, with a message at startup.
- Loaded skills are kept in full through compaction, so they keep using context until `/clear`.
- The agent reads skill files but never runs scripts from them.
- A skill's text steers the model, so only add skills you have read.

## MCP servers

MCP servers give the agent tools for other systems. `mcp.json` lists two: `clickhouse`, the local one from [../clickhouse](../clickhouse/README.md), and `altinity`, for an Altinity.Cloud cluster. Connect with `/mcp connect clickhouse`, or at startup:

```bash
python3 agent-ollama.py --mcp clickhouse
```

Before each call, the agent shows what the model wants to run and asks you. Answer `y` for yes, `n` for no, or `a` to stop asking about that tool until you quit or disconnect. If there is no terminal to ask on, such as in a script, calls are refused.

To add a server, add it to `mcp.json`. Only `url` is required:

```json
{"servers": {"example": {
  "url": "https://example.com/mcp",
  "headers": {"Authorization": "Bearer ${EXAMPLE_TOKEN}"},
  "tools": ["search", "read"],
  "trusted": ["search"]
}}}
```

- `headers` can read environment variables, so keep tokens there and not in the file.
- `tools` limits which tools the model sees. Small models do better with few.
- `trusted` tools run without asking. Use it only for tools that can do no harm.

Results longer than 8,000 characters are cut to protect the context. Only servers that use HTTP are supported, and there is no browser sign-in (OAuth) yet.

Text from a server, such as a value in a table, is read by the model and could mislead it. Check what it asks to run.

A question can use up to 11 rounds of tools; after that, the model must answer with what it has found.

## Compaction

When the next prompt would pass 75% of the context window (`num_ctx`, 32768 tokens by default), the agent asks the model to summarize older turns. The summary is added to the system prompt, and the last two turns are kept word for word. Small details from older turns can be lost.

To see automatic compaction after only a few turns, use `/set num_ctx 4096`.

A single message too big for the context window gives an error. Raise the limit with `/set num_ctx 65536`. With `agent-openai.py`, going above 32768 also requires `OLLAMA_CONTEXT_LENGTH` to be raised in the Ollama service.

## Add a tool

Add an entry to `TOOLS` in `agent_core.py`, using `get_time` as the pattern: a description, a JSON Schema for the parameters, and the function to run.

## Test

```bash
python3 tests/test_agent.py agent-ollama.py
python3 tests/test_agent.py agent-openai.py
python3 tests/test_skills.py
python3 tests/test_mcp.py
```

Add `--offline` to run only the tests that need no model. See [tests/README.md](tests/README.md) for details and for what a new agent must provide.
