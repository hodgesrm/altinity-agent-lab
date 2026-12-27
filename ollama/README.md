# Ollama

[Ollama](https://ollama.com) runs the models. It runs directly on the host so it can use the GPU.

## Prerequisites

Install the following packages to get started. See [Install
Ollama](https://ollama.com/download/linux) for details.

```
# Install Ollama. 
curl -fsSL https://ollama.com/install.sh | sh
# Install performance for GPUs tools. 
sudo apt update 
sudo apt install nvtop
sudo apt install htop
```

## Models

The agent needs a model that supports tool calling. The default is small
and quick:

```bash
ollama pull qwen3.5:4b
```

Speeds measured on a Radeon 860M, with a 2,048-token context:

| Model | Size | Reads prompts at | Writes replies at |
|---|---|---|---|
| `qwen3.5:4b` | 3.3 GB | 430 tokens/s | 23 tokens/s |
| `qwen3.8:latest` (27B) | 17 GB | 73 tokens/s | 6 tokens/s |

Use another model with the agent's `--model` option.

## AMD integrated GPU Settings

Ollama ignores some integrated GPUs by default, e.g. Radeon 840M/860M.
Suppose you are running on an AMD Ryzen with a Radeon 840M/860M iGPU.
To enable it to run, issue `sudo systemctl edit --full ollama` and
add the following under `[Service]`:

```ini
Environment="OLLAMA_IGPU_ENABLE=1"
```

Don't set `HSA_OVERRIDE_GFX_VERSION`; without it, Ollama uses its Vulkan
backend. Then restart:

```bash
sudo systemctl daemon-reload && sudo systemctl restart ollama
```

After a query, `ollama ps` should show `100% GPU`.

## Setting Ollama Context size

`agent-ollama.py` asks for the context size it needs. `agent-openai.py`
can't, so it uses Ollama's default, which was 32,768 tokens on this
hardware. To raise it, add this to the service in the same way, then
restart:

```ini
Environment="OLLAMA_CONTEXT_LENGTH=65536"
```

A larger context uses more memory: `qwen3.5:4b` takes 4.2 GB at 32,768 tokens and 5.7 GB at 65,536.
