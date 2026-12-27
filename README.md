# Local agent demo

A small command-line agent that runs on a local model through
[Ollama](https://ollama.com). There are two versions with the same
commands, and no packages to install:

| File | Contents |
|---|---|
| `agent-ollama.py` | Agent using Ollama's own API (`/api/chat`) |
| `agent-openai.py` | Agent using the OpenAI-compatible API (`/v1/chat/completions`) |
| `agent_core.py` | What both share: tools, history, compaction, commands |
| `skills.py` | Finds and reads skills |
| `skills/` | The skills themselves |

They demonstrate:

- changing the system prompt and model parameters mid-session
- streaming replies and calling tools (one example, `get_time`)
- loading skills: instructions the model reads only when it needs them
- managing context: usage stats, manual and automatic compaction, save
  and load

## Requirements

- Python 3
- Ollama, running, with a model that supports tool calling:

  ```bash
  ollama pull qwen3.5:4b
  ```

### AMD integrated GPU

Ollama ignores integrated GPUs by default. To enable a Radeon 840M/860M, run `sudo systemctl edit --full ollama` and add this under `[Service]`:

```ini
Environment="OLLAMA_IGPU_ENABLE=1"
```

Don't set `HSA_OVERRIDE_GFX_VERSION`; without it, Ollama uses its Vulkan backend. Then restart:

```bash
sudo systemctl daemon-reload && sudo systemctl restart ollama
```

After a query, `ollama ps` should show `100% GPU`.

## Run

```bash
python3 agent-ollama.py                              # interactive
python3 agent-ollama.py "What time is it?"           # one question, then exit
python3 agent-ollama.py --system "You are a pirate." # custom system prompt
```

`agent-openai.py` takes the same options. Use `--model` to choose another model, `--host` for another server address, and `--skills` for another folder of skills.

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
```

Add `--offline` to run only the tests that need no model. See [tests/README.md](tests/README.md) for details and for what a new agent must provide.
