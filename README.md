# Local agent demo

A small AI agent that runs entirely on your own machine. It demonstrates:

- changing the system prompt and model parameters mid-session
- streaming replies and calling tools (one example, `get_time`)
- loading skills: instructions the model reads only when it needs them
- using MCP servers: querying ClickHouse, with your approval
- managing context: usage stats, manual and automatic compaction, save
  and load

## Components

| Directory | Contents |
|---|---|
| [model](model/README.md) | Checking your hardware, installing Ollama and running a model |
| [agent](agent/README.md) | The command-line agent, its skills and its tests |
| [clickhouse](clickhouse/README.md) | ClickHouse with sample data and its MCP server, in Docker Compose |

```
agent (Python) --HTTP--> Ollama (runs the model on the GPU)
      |
      +--MCP over HTTP--> MCP server --> ClickHouse
```

## Quick start

With [Ollama and a model running](model/README.md):

```bash
cd agent
python3 agent.py
```

Type a question, or `/help` for commands.

To let the agent query ClickHouse, [start it](clickhouse/README.md) first, then:

```bash
python3 agent.py --mcp clickhouse "Something went wrong in our online shop on 5 December 2026. Use ClickHouse to find out what happened and why, then write an incident report."
```

## Test

```bash
python3 model/tests/test_model.py
cd agent
python3 tests/test_skills.py
python3 tests/test_mcp.py
python3 tests/test_agent.py agent.py
```

See [agent/tests](agent/tests/README.md) for details.
