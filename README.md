# Altinity Agent Lab for ClickHouse®

Learn to set up and run an AI agent with a local model and
[ClickHouse](https://clickhouse.com) on your laptop or development host.
The model, the agent and the ClickHouser server all run locally. 

```
agent (Python) --HTTP--> Ollama (runs the model on the GPU)
      |
      +--MCP over HTTP--> MCP server --> ClickHouse
```

[Ollama](https://ollama.com) is a *model server*, also called an inference
server: it loads models and runs them for other programs. The *MCP server*
gives the agent tools, in this case to query ClickHouse.

The Python agent interacts with the Ollama and MCP servers to solve
simple problems with ClickHouse servers that users commonly see in
production situations.

## Why this project

There are many ways to build AI agents that solve interesting problems.
Regardless of the path you take, it's important to understand basic
concepts, such as how models are packaged, how model server APIs work,
and how to build a working agent.

The code in this project leans toward transparency and insight rather
than production efficiency. It uses Python, simple HTTP calls, and tools
like Ollama and [Docker](https://docs.docker.com) that run on a laptop.
The goal is to help you reason about the design and behavior of agents
from simple examples.

Once you understand the principles you'll be able to scale up to bigger
problems. In the meantime, we hope the project demonstrates the surprising 
power of open source tooling combined with local AI models. You may even
find it's all you need for managing ClickHouse clusters. 

## Prerequisites

You need Linux or macOS, Python 3.9 or newer, and ideally a GPU and
16 GiB of free memory. An integrated GPU is fine. 

## Getting started

There are two ways to use this project:

- [Quick start](#quick-start): If you just want to get things running and 
  talk to the agent, follow these steps. 
- [Lab](#lab): If you want to learn how things work, enter the model,
  clickhouse, and agent directories in that order and follow the README.md
  file instructions.

## Quick start

Install [Ollama](https://ollama.com/download) and
[Docker](https://docs.docker.com/get-started/get-docker/) with Compose,
and start both. Then, from this directory:

1. Download a small model:

   ```bash
   ollama pull qwen3.5:4b
   ```

2. Start ClickHouse and an MCP server. The first
   command creates random passwords, and is needed only once:

   ```bash
   cd clickhouse
   printf "AGENT_PASSWORD=%s\nAPP_PASSWORD=%s\n" $(openssl rand -hex 16) $(openssl rand -hex 16) > .env
   docker compose up -d --wait
   ```

3. Start a simple web commerce simulation that uses ClickHouse, and leave it
   running:

   ```bash
   cd ../agent
   python3 webshop.py run
   ```

4. In a second terminal, also in the `agent` directory, release a bad
   materialized view to the webshop, and start the agent. This is a real
   case from Altinity support. The webshop.py script reports failed page views in
   about 15 seconds:

   ```bash
   python3 webshop.py break mv
   python3 agent.py --mcp clickhouse
   ```

5. Once webshop.py reports the failure, ask the agent about it. Answer `y`
   when it asks to run a query on the MCP server:

   ```
   > Our shop application has started to report errors. Find out what is wrong in ClickHouse and how to fix it.
   ```

Small models make mistakes, so check the evidence before you trust the
answer. The [agent README](agent/README.md#6-diagnose-a-problem-with-a-skill)
shows how to apply the fix, and has three more problems to try.

Type `/help` for commands and `/quit` to leave. To stop ClickHouse, run
`docker compose down` in the `clickhouse` directory. Terminate the ollama process
to free up memory used by the active model. 

## Lab

Follow the steps in order:

| Step | What you do |
|---|---|
| 1. [Model](model/README.md) | Check your hardware, install Ollama, and run and measure a model. |
| 2. [ClickHouse](clickhouse/README.md) | Start ClickHouse, and an MCP server that lets an agent query it |
| 3. [Agent](agent/README.md) | Switch models, see what agents and models remember, and use tools, ClickHouse and skills. Break an application that uses ClickHouse, and have the agent find the cause. |

## Tests

See [model](model/README.md#tests) and [agent](agent/README.md#tests).

## Tested systems

The lab has been run on these systems with `qwen3.5:4b`, entirely on the GPU:

| System | CPU | Memory | GPU | Setup notes |
|---|---|---|---|---|
| Windows 11 laptop, Ubuntu 26.04 in WSL2 | Intel Core Ultra 7 255H | 16 GB available to WSL2 | NVIDIA RTX PRO 2000 Blackwell Laptop, 8 GB of its own memory | None needed for the GPU |
| Ubuntu 26.04 laptop | AMD Ryzen AI 7 PRO 350 | 53.6 GiB usable | AMD Radeon 860M (integrated), can use up to 34.8 GiB of the computer's memory | Set `OLLAMA_IGPU_ENABLE=1`; Ollama uses Vulkan. See [GPU setup](model/README.md#gpu-setup). |

To see the same details for your computer, run `python3 model/hardware.py`.

## Notices

This project was developed with the help of Claude Code (Opus and Sonnet
models). Errors or lacunae are entirely the responsibility of the [human]
contributors. ClickHouse® is a registered trademark of ClickHouse, Inc.;
The project and its contributors are not affiliated with or associated
with ClickHouse, Inc.
