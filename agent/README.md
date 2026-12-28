# Step 3: Build the agent

In this step you run a small command-line agent and try each thing it
can do. It is plain Python with no packages to install, and talks to
Ollama over HTTP, so you can see exactly what is sent. [Step 1](../model/README.md#ollamas-http-api) describes the API.

You need Python 3.9 or newer, and Ollama running `qwen3.5:4b` (or a
comparable model) from [step 1](../model/README.md). Section 5 also needs
ClickHouse from [step 2](../clickhouse/README.md).

- [Quick start](#quick-start): a tour of the agent
- [Reference](#reference): commands, how it works, and how to extend it

## Quick start

Run all commands from this `agent` directory.

### 1. Start the agent and ask a question

```bash
python3 agent.py
```

If you chose another model in step 1, add `--model NAME`. Type at the `>` prompt:

```
> What is ClickHouse good at?
> Which of those matters most for typical applications like web analytics?
```

The second question works because the agent sends the whole conversation each time. The model itself remembers nothing.

### 2. Change its instructions and settings

The system prompt tells the model how to behave. `/clear` starts a new conversation, so that earlier answers don't influence the next one:

```
> /clear
> /system Talk like a pirate. Answer in one sentence.
> What is ClickHouse good at?
> /system You are a helpful assistant. Be concise.
```

Settings control how the model writes its replies. For example, turn on `think` to see its chain of thought, shown dimmed before the answer:

```
> /set think true
> Is 91 a prime number?
> /set think false
> /set temperature 0
```

`/set` alone shows the current values. These are the ones you are most likely to change:

| Setting | Default | What it does |
|---|---|---|
| `think` | `false` | When `true`, the model reasons step by step before it answers. This can help with harder questions, but replies take longer. |
| `temperature` | 0.7 | How much the wording varies. At 0, you get much the same answer each time, which suits queries and facts. Higher values are more varied. |
| `num_ctx` | 32768 | The context size: how many tokens the model can take into account, including its reply. Larger values use more memory. |
| `num_predict` | 1024 | The longest reply allowed, in tokens. Reasoning counts too, so raise this if `think` is on and replies are cut off. |

The [reference](#all-settings) describes the rest.

### 3. Watch it use a tool

A model can't know the time, so the agent offers it a tool:

```
> What time is it?
[tool get_time({}) -> Sunday 2026-12-27 11:55:25 PST]
```

The model asks for the tool, the agent runs it and sends back the result,
and the model answers. Every agent is built on this loop.

### 4. Give it a skill

A skill is a file of instructions that the model reads only when it needs them. Skills are located in the skills directory along with agent.py. You can 
list them with /skills. The agent will invoke them automatically when 
they are relevant. Use `/set think True` to see the invocation process. 

```
> /skills
> Write this up. After a bad Postgres upgrade, eCommerce orders were down for 45 minutes. Problem was solved by rolling back the changes. 
```

The model loads the `incident-report` skill and follows its format. You
can read it in [skills/incident-report](skills/incident-report/SKILL.md).

### 5. Query ClickHouse

MCP servers give an agent tools from other programs. Connect to the one
you started in step 2. Use `/clear` first, because a small model can
confuse a new task with an earlier one:

```
> /clear
> /mcp connect clickhouse
> How many requests were there on 3 December 2026?
```

The agent shows each query and asks before it runs. Answer `y`. The right
answer is 28,800.

Now try a harder question, which uses both skills:

```
> Something went wrong in our online shop on 5 December 2026. Use ClickHouse to find out what happened and why, then write an incident report.
```

Small models make mistakes, so check the queries before you trust the
answer.

### 6. Manage the context

Everything so far is sent with each question, and the model can take
only so much:

```
> /stats
> /compact
> What caused the problem in the shop?
> /history
```

`/compact` replaces older turns with a summary. `/history` shows exactly what the model now receives. The agent also compacts by itself when the context is nearly full.

Type `/quit` to leave.

## Reference

### Files

| File | Contents |
|---|---|
| `agent.py` | The agent: sends requests to Ollama's `/api/chat`, reads the replies and lists the models. Start reading here. |
| `agent_core.py` | Everything else: tools, approval, history, compaction, commands |
| `skills.py` | Finds and reads skills |
| `skills/` | The skills themselves |
| `mcp_tools.py` | Connects to MCP servers and calls their tools |
| `mcp.json` | The list of MCP servers |
| `example_mcp.py` | The example MCP server |

### Command line

```bash
python3 agent.py "What time is it?"            # one question, then exit
python3 agent.py --system "Talk like a pirate."    # start with another system prompt
```

| Option | Action |
|---|---|
| `--model NAME` | Use another model |
| `--host URL` | Use another Ollama address |
| `--system TEXT` | Set the system prompt |
| `--skills DIR` | Use another folder of skills |
| `--mcp NAME` | Connect to an MCP server; may be repeated |
| `--mcp-config FILE` | Use another list of MCP servers |
| `--verbose` | Show each HTTP request to Ollama and its response; same as `/set verbose true` |

### Commands

| Command | Action |
|---|---|
| `/system [text]` | Show or replace the system prompt |
| `/set [name [value]]` | Show all parameters, show one, or change one, e.g. `/set temperature 0.2` |
| `/model [name]` | List the downloaded models, with a star by the active one, or switch to another |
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

### All settings

Change these with `/set NAME VALUE`. The first four are explained in the [quick start](#2-change-its-instructions-and-settings).

| Setting | Default | What it does |
|---|---|---|
| `think` | `false` | Show the model's reasoning, if the model supports it |
| `temperature` | 0.7 | How much replies vary. |
| `num_ctx` | 32768 | Context size in tokens, at least 1024 |
| `num_predict` | 1024 | Longest reply in tokens |
| `top_k` | The model's own | Choose each token from only this many of the likeliest. Lower is more predictable. |
| `top_p` | The model's own | Choose each token from the likeliest ones that together reach this probability, from 0 to 1. Lower is more predictable. |
| `min_p` | The model's own | Ignore tokens much less likely than the best one. At 0.05, a token needs at least 5% of the best one's probability. |
| `repeat_penalty` | The model's own | Values above 1 discourage repeating recent tokens |
| `presence_penalty` | The model's own | Values above 0 discourage reusing any token that has already appeared |
| `seed` | Random | A fixed number makes replies to the same prompt more alike, though not always identical |
| `verbose` | `false`, or `true` with `--verbose` | Show each HTTP request to Ollama and its response. See [See what is sent](#see-what-is-sent). Lives up to its name as far as the amount of information generated|

`verbose` is for the agent itself: it isn't sent to the model or saved by `/save`. It also does not affect the size of the context. 

Change `temperature` first, and leave the others alone unless you have a reason. To see a model's own defaults, run `ollama show qwen3.5:4b`. Where the model sets none, Ollama's apply.

### See what is sent

`/set verbose true`, or starting with `--verbose`, shows each HTTP
request to Ollama and its response. Ask "What time is it?" with it on to
see the tool loop: one request where the model asks for the tool, and a
second that includes the result.

Ollama streams a reply as many small pieces. The log joins them into one
and adds Ollama's timings and token counts. 

The log goes to standard error, so you can save it to a file:

```bash
python3 agent.py --verbose "What time is it?" 2> agent.log
```

It holds the full conversation, including any query results, so check it
before you share it. Requests to MCP servers aren't included.

### Tools

No single specification covers how an agent works. The loop in
`agent_core.py`, asking for approval and compaction are this agent's own
design, though many agents work in a similar way. The parts that connect
to other software do follow published formats:

| Part | Defined by |
|---|---|
| How tools are described to the model, and how it asks for them | [Ollama's tool calling guide](https://docs.ollama.com/capabilities/tool-calling). The format resembles OpenAI's [function calling](https://developers.openai.com/api/docs/guides/function-calling). |
| A tool's parameters | [JSON Schema](https://json-schema.org/specification) |
| Tools from other programs | [Model Context Protocol](#mcp-servers) |
| Skills | [Agent Skills](#skills) |

To add a tool, add an entry to `TOOLS` in `agent_core.py`, using
`get_time` as the pattern:

- `description` tells the model what the tool does and when to use it.
- `parameters` is a JSON Schema for the arguments.
- `run` is the Python function to call. It stays in the agent and is never sent to the model.

### Skills

Skills are defined in the [skills](skills) folder. Each one is a folder with a
`SKILL.md` file, and optionally other text files it refers to:

```markdown
---
name: incident-report
description: Write an incident report in the standard format. Use when the user describes an outage.
---
Instructions for the model go here.
```

The format follows the [Agent Skills specification](https://agentskills.io/specification),
which many other agents use too.

Only the name and description are in the system prompt at first. When a
request matches, the model calls `load_skill` to get the instructions,
and `read_skill_file` for any other files. To choose a skill yourself,
use `/skill`.

- Names use lowercase letters, digits and hyphens, and should match the folder's name. Skills with errors are skipped, with a message at startup.
- A skill that is useless without a certain MCP tool can say so with `needs-tool` under `metadata` in its header, as [clickhouse](skills/clickhouse/SKILL.md) does. The model is offered it only while a server with that tool is connected. Other agents ignore this setting.
- Loaded skills are kept in full through compaction, so they keep using context until `/clear`.
- The agent reads skill files but never runs scripts from them. It ignores the specification's other optional settings, such as `allowed-tools`.
- A skill's text steers the model, so only add skills you have read.

### MCP servers

MCP servers give the agent tools for other systems. They follow the
[Model Context Protocol specification](https://modelcontextprotocol.io/specification).
This agent uses the [2025-06-18 version](https://modelcontextprotocol.io/specification/2025-06-18),
and only the parts it needs to list and call tools.

Connect with `/mcp connect NAME`, or at startup with `--mcp NAME`.
`mcp.json` lists three:

| Name | Server |
|---|---|
| `clickhouse` | The local ClickHouse from [step 2](../clickhouse/README.md) |
| `altinity` | An [Altinity.Cloud cluster](../clickhouse/README.md#use-an-altinitycloud-cluster) |
| `computer` | The [example server](#write-an-mcp-server) in this directory |

Before each call, the agent shows what the model wants to run and asks
you. Answer `y` for yes, `n` for no, or `a` to stop asking about that
tool until you quit or disconnect. If there is no terminal to ask on,
such as in a script, calls are refused.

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

Results longer than 8,000 characters are cut to protect the context. Only
servers that use HTTP are supported, and there is no browser sign-in
(OAuth) yet.

Text from a server, such as a value in a table, is read by the model
and could mislead it. Check what it asks to run.

A question can use up to 11 rounds of tools; after that, the model must
answer with what it has found. If the model repeats a call it has already
made for the same question, the agent doesn't run it again, and tells the
model to move on.

### Write an MCP server

`example_mcp.py` is a complete server in about 120 lines, which reports
on your computer. Start it in a second terminal:

```bash
python3 example_mcp.py
```

Then, in the agent:

```
> /mcp connect computer
> How much memory does this computer have free, and is it busy?
```

To add a
tool, add an entry to its `TOOLS`: a description, a JSON Schema for
the arguments, and the function to run. Restart it, then disconnect and
reconnect the agent.

Return results a small model can't misread. This tool first gave the raw
load average, and the model called 0.99 on a 16-thread computer "nearly
at full capacity". A percentage fixed that.

The server accepts connections only from this computer and has no sign-in.

### Compaction

When the next prompt would pass 75% of the context window (`num_ctx`,
32768 tokens by default), the agent asks the model to summarize older
turns. The summary is added to the system prompt, and the last two turns
are kept word for word. Small details from older turns can be lost.

To see automatic compaction after only a few turns, use `/set num_ctx 4096`.

A single message too big for the context window gives an error. Raise
the limit with `/set num_ctx 65536`.

### Troubleshooting

| Problem | What to do |
|---|---|
| `Cannot reach Ollama` | Start Ollama; see [step 1](../model/README.md#troubleshooting) |
| `Ollama error 404` | Download the model: `ollama pull qwen3.5:4b` |
| `cannot reach clickhouse` | Start ClickHouse; see [step 2](../clickhouse/README.md#start) |
| `cannot reach computer` | Start `python3 example_mcp.py` in another terminal |
| `Cannot use port 8082` | Use `--port` with another number, and change the address in `mcp.json` |
| The model ignores a new system prompt | Use `/clear`: it tends to copy its earlier answers |
| `the model kept asking for tools` | Use `/clear` and ask again, or ask something more specific |
| Wrong or invented answers | Try `/set temperature 0` or a larger model |

### Tests

```bash
python3 tests/test_agent.py agent.py
python3 tests/test_skills.py
python3 tests/test_mcp.py
python3 tests/test_example_mcp.py
```

Add `--offline` to the first to run only the tests that need no model. See [tests/README.md](tests/README.md) for details and for what a new agent must provide.
