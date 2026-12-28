# Altinity Agent Lab

Learn to run an AI agent with a local model and
[ClickHouse](https://clickhouse.com) on your laptop or development host.
The model, the agent and the database all run on your own computer.

```
agent (Python) --HTTP--> Ollama (runs the model on the GPU)
      |
      +--MCP over HTTP--> MCP server --> ClickHouse
```

You need Linux or macOS, Python 3.9 or newer, and ideally a GPU and
16 GiB of free memory. An integrated GPU is fine.

There are two ways to use this project:

- [Quick start](#quick-start): get everything running and ask a question
- [Lab](#lab): set up each part in turn and learn how it works

## Quick start

Install [Ollama](https://ollama.com/download) and
[Docker](https://docs.docker.com/get-started/get-docker/) with Compose,
and start both. Then, from this directory:

1. Download a model (3.3 GB):

   ```bash
   ollama pull qwen3.5:4b
   ```

2. Start ClickHouse, with sample data and an MCP server. The first
   command creates a random password, and is needed only once:

   ```bash
   cd clickhouse
   sed "s/^AGENT_PASSWORD=.*/AGENT_PASSWORD=$(openssl rand -hex 16)/" .env.example > .env && chmod 600 .env
   docker compose up -d --wait
   ```

3. Start the agent:

   ```bash
   cd ../agent
   python3 agent.py --mcp clickhouse
   ```

4. Ask a question, and answer `y` when the agent asks to run a query:

   ```
   > Something went wrong in our online shop on 5 December 2026. Use ClickHouse to find out what happened and why, then write an incident report.
   ```

Small models make mistakes, so check the queries before you trust the
answer. Type `/help` for commands and `/quit` to leave. To stop
ClickHouse, run `docker compose down` in the `clickhouse` directory.

## Lab

Follow the steps in order:

| Step | What you do |
|---|---|
| 1. [Model](model/README.md) | Check your hardware, install Ollama, and run and measure a model |
| 2. [ClickHouse](clickhouse/README.md) | Start ClickHouse with sample data, and an MCP server that lets an agent query it |
| 3. [Agent](agent/README.md) | Try prompts, settings, tools, skills, ClickHouse queries and context management |

## Tests

See [model](model/README.md#tests) and [agent](agent/README.md#tests).
