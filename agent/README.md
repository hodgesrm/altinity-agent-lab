# Agent Lab Step 3: Build the agent

In this step you run a small command-line agent and try each thing it
can do. It is plain Python with no packages to install, and talks to
Ollama over HTTP, so you can see exactly what is sent. [Step 1](../model/README.md#ollamas-http-api) describes the API.

You need Python 3.9 or newer, and Ollama running `qwen3.5:4b` (or a
comparable model) from [step 1](../model/README.md). Sections 5 and 6 need
ClickHouse from [step 2](../clickhouse/README.md).

- [Quick start](#quick-start): a tour of the agent
- [Reference](#reference): commands, how the agent works, and how to extend it

## Quick start

Run all commands from this `agent` directory.

### 1. Start the agent and switch models

```bash
python3 agent.py
```

If you chose another model in step 1, add `--model NAME`. Type at the `>` prompt:

```
> What is ClickHouse good at?
```

The model isn't part of the agent. Ollama runs it, and the agent only
sends it text, so you can change models at any time. To have two to
choose from, download a small one in a second terminal:

```bash
ollama pull qwen3.5:2b
```

Then list your models and switch. The star marks the one in use:

```
> /model
  qwen3.5:2b     2.7 GB
* qwen3.5:4b     3.3 GB
> /model qwen3.5:2b
> What is ClickHouse good at?
> /model qwen3.5:4b
```

Compare the answers and the speed; `/stats` shows the speed of the last
reply. The first reply after a switch is slower, because Ollama has to load
the model.

> **Note:** Some models don't support tools. You can chat with them, but
> they can't use the agent's built-in tools, such as `get_time`, or any
> tools from MCP servers. That means they can't query ClickHouse, so
> sections 4 to 6 won't work. They can't load skills by themselves either.
>
> The agent warns you when you start it with such a model or switch to
> one, and doesn't offer it any tools:
>
> ```
> > /model gemma2:2b
>   now using gemma2:2b
>   WARNING: gemma2:2b can't call tools. You can chat with it, but these won't work:
>     - MCP servers, including clickhouse: it can't query your database
>     - built-in tools, such as get_time
>     - loading skills by itself
>   It may make up answers instead. /model lists the models you have.
> ```
>
> `/model` marks these models with `(cannot call tools)`. You can also run
> `ollama show NAME` and look for `tools` under `Capabilities`, as described in
> [step 1](../model/README.md#5-look-at-the-models-properties).

### 2. Context, or how agents remember conversations

The *context* is all the text the model receives with a request: the system
prompt, the conversation so far and your new question. It is the only thing
the model knows about you. Tell the agent your name, then ask for it:

```
> /clear
> My name is Ada, and I look after a ClickHouse server.
> What is my name?
```

The model seems to remember, but it doesn't. The agent keeps the
conversation, and sends all of it each time. See for yourself:

```
> /history
> /stats
```

`/history` shows exactly what is sent, and `/stats` how much of the
context is used. Now ask a model that has never heard your name:

```
> /model qwen3.5:2b
> What is my name?
> /model qwen3.5:4b
```

The model "answers" correctly, because the agent sent it the same
conversation.

The context has a limit, so an agent can't keep everything word for word.
`/compact` replaces older turns with a summary. The agent also does this by
itself when the context is nearly full:

```
> /compact
> /history
```

Finally, have the agent forget, and ask the first model again:

```
> /clear
> What is my name?
```

It has no idea, although you told it a minute ago. **Agents have memory.
Models don't.**

### 3. Modifying behavior with settings

A model is run by an *inference engine*: text goes in, and the likeliest
next words come out. It does what each request tells it to, and keeps no
settings from one request to the next. The agent by contrast preserves
settings, and resends them every time. Limit the length of replies, and
ask twice:

```
> /clear
> /set num_predict 20
> What is ClickHouse good at?
> /clear
> What is ClickHouse good at?
```

Both replies are cut off. `/clear` made the agent forget the conversation,
but not its settings. To see them being sent, turn on verbose logging
and look at `options` in the request:

```
> /set num_predict 1024
> /set temperature 0
> /set verbose true
> Is 91 a prime number?
> /set verbose false
```

The system prompt, which tells the model how to behave, works in the same
way. The agent keeps it, and puts it first in every request:

```
> /clear
> /system Talk like Chaucer. Answer in one sentence.
> What is ClickHouse good at?
> /system You are a helpful assistant. Be concise.
```

Use `/clear` when you change it, so that earlier answers don't influence the
next one.

`/set` alone shows the current values. These are the ones you are most likely to change:

| Setting | Default | What it does |
|---|---|---|
| `think` | `false` | When `true`, the model reasons step by step before it answers. This can help with harder questions, but replies take longer. |
| `temperature` | 0.7 | How much the wording varies. At 0, you get much the same answer each time, which suits queries and facts. Higher values are more varied. |
| `num_ctx` | 32768 | The context size: how many tokens the model can take into account, including its reply. Larger values use more memory. |
| `num_predict` | 1024 | The longest reply allowed, in tokens. Reasoning counts too, so raise this if `think` is on and replies are cut off. |

To see the model's chain of thought, shown dimmed before the answer,
use `/set think true`. The [reference](#all-settings) describes the
other settings.

### 4. Watch the agent use a tool

A model can't know the time, so the agent offers it a tool:

```
> What time is it?
[tool get_time({}) -> Sunday 2026-12-27 11:55:25 PST]
```

The model asks for the tool, the agent runs it and sends back the result,
and the model answers. Every agent is built on this loop.

To follow one question from start to finish, show the HTTP requests:

```
> /clear
> /set verbose true
> What time is it?
> /set verbose false
```

There are two requests, marked `-->`, each followed by the model's reply:

| | What to look for |
|---|---|
| Request 1 | `messages` holds the system prompt and your question. `tools` describes `get_time`. |
| Reply 1 | `content` is empty. Instead, `tool_calls` asks for `get_time`. |
| *The agent* | It runs the function on your computer. The model never runs anything itself. |
| Request 2 | `messages` has grown: it now includes the model's tool call, and a `tool` message with the time. |
| Reply 2 | `content` holds the answer, and there are no `tool_calls`, so the loop ends. |

### 5. Connect to ClickHouse

So far, the model knows nothing about your database. Ask it anyway:

```
> /clear
> How many orders are in the shop.orders table?
```

It may say that it can't execute SQL, or it may make up a number.

An MCP server gives an agent tools from another program. You started one
for ClickHouse in step 2. First, give ClickHouse some data. In a second
terminal, start a small web shop from this directory, and leave it running:

```bash
python3 webshop.py run
```

It records orders and page views, and prints a line when something changes.
Now connect the agent to the MCP server, and see what it offers:

```
> /clear
> /mcp connect clickhouse
> /mcp
```

The model now has a tool, `execute_query`. Ask in plain English, and it
writes the queries it needs to answer. Try questions like the following to 
see how the MCP server enables the agent to converse with ClickHouse. 

```
> What tables are in the shop database, and what is in them?
> How many orders are in the shop.orders table, and what are the total sales for each product?
> Which page is viewed most often?
```

The agent shows each query and asks before it runs. Answer `y`, or `a`
to stop asking. If a query fails, for example because the model guessed
a column name, watch how it reads the error and tries again.

### 6. Diagnose a problem with a skill

A skill is a file of instructions that the model reads only when it needs
them. Skills are located in the skills directory along with agent.py. You
can list them with /skills. The agent will invoke them automatically when
they are relevant. Use `/set think True` to see the invocation process.

The [clickhouse-errors](skills/clickhouse-errors/SKILL.md) skill explains
how to find the cause of an error.

Try it on a real case from Altinity support. A new release of the shop adds a
materialized view, which summarizes page views per minute. It looks
harmless. Release it from a third terminal, also in this directory:

```bash
python3 webshop.py break mv
```

In about 15 seconds, the shop reports that page views have failed. Then ask
the agent. Use `/clear` first, because a small model can confuse a new task
with an earlier one:

```
> /clear
> /skills
> Our shop application has started to report errors. Find out what is wrong in ClickHouse and how to fix it.
```

The model loads the skill, runs queries to prove the cause, and suggests
SQL to fix it. Small models make mistakes, so check the evidence and
the SQL.

The agent can only read, so applying the fix is up to you. In the third
terminal, open a ClickHouse client and paste the SQL:

```bash
cd ../clickhouse
docker compose exec clickhouse clickhouse-client
```

The shop should report that page views are `ok` again.

You can make ClickHouse go wrong in other ways: `parts`, `upgrade` and
`rollback`. `python3 webshop.py break --help` explains them. Use
`/clear` in the agent before each one. `python3 webshop.py reset` gives
you healthy web shop data at any time.

### 7. Leaving and tidying up

Type `/quit` to leave the agent at any time. Press Ctrl-C to stop the
web shop application. Clean up data by executing `DROP DATABASE shop' 
on ClickHouse. 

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
| `webshop.py` | The application that you break and the agent diagnoses |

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

Change these with `/set NAME VALUE`. The first four are explained in the [quick start](#3-modifying-behavior-with-settings).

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
request to Ollama and its response. The [quick start](#4-watch-the-agent-use-a-tool)
explains what to look for.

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
name: slow-queries
description: How to find slow queries in ClickHouse. Use when the user says that queries are slow.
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
- A skill that is useless without a certain MCP tool can say so with `needs-tool` under `metadata` in its header, as [clickhouse-errors](skills/clickhouse-errors/SKILL.md) does. The model is offered it only while a server with that tool is connected. Other agents ignore this setting.
- Loaded skills are kept in full through compaction, so they keep using context until `/clear`.
- The agent reads skill files but never runs scripts from them. It ignores the specification's other optional settings, such as `allowed-tools`.
- A skill's text steers the model, so only add skills you have read.

The [clickhouse-errors](skills/clickhouse-errors/SKILL.md) skill tells the
model how to diagnose a problem:

1. Find the latest error in ClickHouse's query log.
2. Read the guide for that kind of error.
3. Run the guide's queries, which prove or disprove the cause.
4. Report the problem, cause, evidence and fix.

Small models do much better with exact queries than with general advice.
With a first version of this skill, `qwen3.5:4b` guessed the cause without
checking it, or explained an older problem. With exact queries it found the
right cause in all 18 trials, although some details of its reports
were wrong. That covers only the shop's four problems; expect less for others.

To cover another error, add a guide to the skill's folder and list it in
its `SKILL.md`. The existing guides are a good pattern.

### The shop

`webshop.py` is a small online shop that writes orders and page views to the
`shop` database, and runs two reports. `break` releases a bad change. Try
to solve these before you read this table:

| Release | What it does | What goes wrong |
|---|---|---|
| `mv` | Adds a materialized view that summarizes page views per minute, in a table partitioned by `user_id` | Each user gets a partition, and parts in different partitions never merge, so the view's table gets too many parts. Each insert into `page_views` also fills that table, so it fails too. |
| `parts` | Partitions page views by `user_id` | The same happens, but in `page_views` itself. Inserts fail with `TOO_MANY_PARTS`. |
| `upgrade` | Changes the `amount` column to a String | The sales report fails, because `sum()` needs a number. Orders still work. |
| `rollback` | Does the same, then changes `amount` back | One order has the amount `N/A`, so the change can never finish, and the sales report fails with `CANNOT_PARSE_TEXT`. |

`reset` deletes the shop's data and creates its tables again. The shop
limits these tables to 1,000 parts, so that the first two problems show quickly.
ClickHouse's default limit is 100,000.

### MCP servers

MCP servers give the agent tools for other systems. They follow the
[Model Context Protocol specification](https://modelcontextprotocol.io/specification).
This agent uses the [2025-06-18 version](https://modelcontextprotocol.io/specification/2025-06-18),
and only the parts it needs to list and call tools.

Connect with `/mcp connect NAME`, or at startup with `--mcp NAME`.
`mcp.json` lists two:

| Name | Server |
|---|---|
| `clickhouse` | The local ClickHouse from [step 2](../clickhouse/README.md) |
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

To add a tool, add an entry to its `TOOLS`: a description, a JSON Schema
for the arguments, and the function to run. Restart it, then disconnect
and reconnect the agent.

Return results a small model can't easily misread. This tool first gave
the raw load average, and the model called 0.99 on a 16-thread computer
"nearly at full capacity". A percentage fixed that.

The MCP server accepts connections only from this computer and has no 
authentication. 

### Compaction

When the next prompt would pass 75% of the context window (`num_ctx`,
32768 tokens by default), the agent asks the model to summarize older
turns. The summary is added to the system prompt, and the last two turns
are kept word for word. Small details from older turns can be lost.

To see automatic compaction after only a few turns, use `/set num_ctx
4096`.  This reduces the context size, so that compaction triggers
more quickly.

A single message too big for the context window gives an error. Raise
the limit with `/set num_ctx 65536`.

### Troubleshooting

| Problem | What to do |
|---|---|
| `Cannot reach Ollama` | Start Ollama; see [step 1](../model/README.md#troubleshooting) |
| `Ollama error 404` | Download the model: `ollama pull qwen3.5:4b` |
| `WARNING: ... can't call tools` | To use tools, skills or ClickHouse, switch to a model that can call tools; see [the note on models](#1-start-the-agent-and-switch-models) |
| `cannot reach clickhouse` | Start ClickHouse; see [step 2](../clickhouse/README.md#quick-start) |
| `cannot reach computer` | Start `python3 example_mcp.py` in another terminal |
| `Cannot use port 8082` | Use `--port` with another number, and change the address in `mcp.json` |
| The model ignores a new system prompt | Use `/clear`: it tends to copy its earlier answers |
| `the model kept asking for tools` | Use `/clear` and ask again, or ask something more specific |
| `No APP_PASSWORD` | Add one, from the `clickhouse` directory: `echo "APP_PASSWORD=$(openssl rand -hex 16)" >> .env`. Then run `docker compose up -d --wait`. |
| The agent finds no errors in the shop | Keep the shop running, and wait 10 seconds after the first failure. ClickHouse writes its log every few seconds. |
| The agent reports a problem you already fixed | Use `/clear`, and check that the shop is running and failing now |
| Wrong or invented answers | Try `/set temperature 0` or a larger model |

### Tests

```bash
python3 tests/test_agent.py agent.py
python3 tests/test_skills.py
python3 tests/test_mcp.py
python3 tests/test_example_mcp.py
python3 tests/test_webshop.py
```

Add `--offline` to the first to run only the tests that need no model.
See [tests/README.md](tests/README.md) for details and for what a new
agent must provide.
