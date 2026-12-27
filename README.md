# Local agent demo

A small AI agent that runs entirely on your own machine. It demonstrates:

- changing the system prompt and model parameters mid-session
- streaming replies and calling tools (one example, `get_time`)
- loading skills: instructions the model reads only when it needs them
- managing context: usage stats, manual and automatic compaction, save
  and load

## Components

| Directory | Contents |
|---|---|
| [agent](agent/README.md) | The command-line agent, its skills and its tests |
| [ollama](ollama/README.md) | Setting up Ollama, the GPU and models |

```
agent (Python) --HTTP--> Ollama (runs the model on the GPU)
```

## Quick start

With [Ollama set up](ollama/README.md):

```bash
ollama pull qwen3.5:4b
cd agent
python3 agent-ollama.py
```

Type a question, or `/help` for commands.

## Test

```bash
cd agent
python3 tests/test_skills.py
python3 tests/test_agent.py agent-ollama.py
```

See [agent/tests](agent/tests/README.md) for details.
