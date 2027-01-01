# Agent Lab Step 1: Get a model running

In this step you find out what your computer can run, install
[Ollama](https://ollama.com), and start your first local model. Along the 
way you learn about basic properties of models. You need a Linux or macOS
computer with at least 8 GiB of free memory (16 GiB is better), ideally
a GPU, and Python 3. Integrated GPUs are fine.

- [Quick start](#quick-start): the steps to follow
- [Reference](#reference): how it works, other models, GPU setup and troubleshooting

## Quick start

Run all commands from this `model` directory.

### 1. Check your hardware

```bash
python3 hardware.py
```

It shows your CPU, memory and GPU, and suggests a model. For example:

```
CPU      AMD Ryzen AI 7 PRO 350 w/ Radeon 860M, 16 threads
Memory   53.6 GiB, 37.9 GiB free
GPU      AMD Radeon 840M / 860M Graphics
         shares the computer's memory, can use up to 34.8 GiB

A model can use about 34.8 GiB on the AMD Radeon 840M / 860M Graphics.
Start with:           qwen3.5:4b
Largest that may fit: qwen3.5:27b (slower)
```

The steps below use `qwen3.5:4b`. If the script suggests another model, use that name instead.

### 2. Install Ollama and monitoring tools

Ollama runs the models. `htop` shows what the CPU and memory are doing,
and `nvtop` does the same for the GPU.

**Linux** (Ubuntu or Debian; elsewhere, use your own package manager
for the tools):

```bash
curl -fsSL https://ollama.com/install.sh | sh
sudo apt update
sudo apt install htop nvtop
```

**macOS** (version 14 or newer; the tools need [Homebrew](https://brew.sh)):

1. Download [Ollama](https://ollama.com/download/mac), move it to Applications and open it. Let it add the `ollama` command if it asks.
2. Install the tools:

   ```bash
   brew install htop nvtop
   ```

Check that Ollama is running:

```bash
curl http://localhost:11434/api/version
```

### 3. Run your first model

Start with a small model that can fit on virtually any desktop. Before
you do anything else, start `htop` and `nvtop` in separate windows. Now
pull the model and connect to it.

```bash
ollama pull qwen3.5:4b      # a 3.3 GB download
ollama run qwen3.5:4b
```

Ask your model a question. 

```
>>> What is ClickHouse and how does it differ from other databases?
```

Watch the nvtop and htop windows while the model is working. You should
see activity on the [i]GPU (nvtop) while the CPU (htop) is virtually
idle. If you see no activity on the GPU that may mean Ollama is not
properly configured. Consult [GPU Setup](#gpu-setup) for help in diagnosing
why your GPU isn't running.

Type `/bye` to leave.

### 4. Learn how to estimate the maximum size of model you can run

An integrated GPU (iGPU) uses the computer's RAM, so the model shares it
with ClickHouse and your other programs. Run `python3 hardware.py` again to
see how much a model can use. Then estimate what a model needs:

**memory needed = download size + context + about 1 GB for Ollama itself**

For example, `qwen3.5:4b` with the agent's 32,768-token context needs
3.3 + 1 + 1 = about 5 GB. The same sum for each model:

| Model | Download | Context (32,768 tokens) | Memory needed | Suits a system with |
|---|---|---|---|---|
| `qwen3.5:4b` | 3.3 GB | 1 GB | 5 GB | 8 GiB available |
| `qwen3.5:9b` | 6.6 GB | 1 GB | 9 GB | 16 GiB available |
| `qwen3.5:27b` | 17 GB | 2 GB | 20 GB | 32 GiB available |
| `qwen3.5:35b` | 22 GB | 0.7 GB | 24 GB | 32 GiB available, or 64 GiB for a larger context |

These are estimates. Leave at least another 2 GB for ClickHouse and the MCP
server, which you start in [Lab Step 2](../clickhouse/README.md).

This lab starts with `qwen3.5:4b` because it runs just about anywhere
and lets us confirm that the GPU is accessible. Once we prove that works
we can start to consider trade-offs of larger models.

- **Quality or speed:** larger models usually give better answers and make fewer mistakes with tools, but an iGPU runs them slowly. `35b` uses only part of itself for each token, so it should be faster than `27b` despite its size.
- **Model or context:** both use the same memory. The context consumes space in the K/V cache, which holds the keys and values computed for each token seen so far, greatly speeding up inference. It scales linearly with the number of tokens you allocate to the context. Doubling the context doubles its column in the table. A larger context holds longer conversations and query results; a larger model makes better use of them.
- **Model or everything else:** if the model takes nearly all the memory, ClickHouse and your other programs slow down or fail.

To check a model while it is loaded, run `ollama ps`. `SIZE` is the model
plus its context, and `PROCESSOR` should be `100% GPU`. If it isn't, part
of the model is running on the CPU, so use a smaller model or context.

To learn more, see [How much VRAM do you need to run an LLM
locally?](https://flaviocopes.com/llm-vram-requirements/)

### 5. Look at the model's properties

As you've seen, models differ in size and in how much context they
can take into account. They also differ in what they can do.
`ollama show` gives details about models you have downloaded, so you
don't have to guess what they support:

```bash
ollama show qwen3.5:4b
```

The output includes these sections (some lines are left out here):

```
  Model
    architecture        qwen35
    parameters          4.2B
    context length      262144
    embedding length    2560
    quantization        Q4_K_M

  Capabilities
    completion
    vision
    tools
    thinking

  Parameters
    presence_penalty    1.5
    temperature         1
    top_k               20
    top_p               0.95
```

| Property | What it tells you |
|---|---|
| `parameters` (under `Model`) | The number of weights, here 4.2 billion. More usually means better answers, but more memory and slower replies. |
| `context length` | The most tokens the model supports. Ollama can run it with fewer to save memory; see [Context size](#context-size). |
| `quantization` | How the weights are compressed; see [Model files](#learn-more) |
| `Capabilities` | What the model can do: `completion` is writing text, `vision` is reading images, `tools` is calling tools, and `thinking` is reasoning before it answers |
| `Parameters` (the section) | The model's default settings, which a program can override in each request |

**Check for `tools` before you use a model with an agent.** Not every model
has it. Compare an older model:


```bash
ollama pull gemma2:2b      # a 1.6 GB download
ollama show gemma2:2b
```

```
  Capabilities
    completion
```

This model can chat, but it can't call tools. The agent in step 3 can
chat with it, but it can't query ClickHouse or use any other tool. Its
context length is also much smaller, at 8,192 tokens. To delete it, run
`ollama rm gemma2:2b`.

### 6. Measure model performance

The `benchmark.py` runs a simple prompt to test model performance. 

```bash
python3 benchmark.py
```

For example, on a laptop with an NVIDIA RTX PRO 2000 graphics card:

```
Model           qwen3.5:4b
Context         32,768 tokens
Memory used     4.1 GB
On the GPU      100%
Reads prompts   1831 tokens/s
Writes replies  75.5 tokens/s
Calls tools     yes
Typical turn    5.4 s
Test time       7.5 s
```

It prints a dot every 3 seconds while it works. `Typical turn` estimates
how long the agent would wait for a 5,000-token prompt and a 200-token
answer. `Test time` includes loading the model if it isn't already
in memory.

`On the GPU` should be 100%. If you have a GPU and see less, go to [GPU
setup](#gpu-setup). To try other models, see [Comparing models](#comparing-models).

### 7. Call it over HTTP

Programs invoke the model through Ollama's HTTP API. You can call it yourself
using `curl`, as shown in the following example: 

```bash
curl http://localhost:11434/api/chat -d '{
  "model": "qwen3.5:4b",
  "stream": false,
  "think": false,
  "messages": [{"role": "user", "content": "What is ClickHouse? Answer in one sentence."}]
}'
```

The answer comes back in the `message.content` field in the HTTP response.
It will look something like the following, but on a single line:

```
{
  "model": "qwen3.5:4b",
  "created_at": "2027-01-01T20:45:43.844847831Z",
  "message": {
    "role": "assistant",
    "content": "ClickHouse is an open-source, column-oriented relational database management system (RDBMS) optimized for fast and scalable data analytics, particularly for processing large datasets with high query throughput on modest hardware."
  },
  "done": true,
  "done_reason": "stop",
  "total_duration": 1027189333,
  "load_duration": 2250547,
  "prompt_eval_count": 22,
  "prompt_eval_cached_count": 18,
  "prompt_eval_duration": 489124000,
  "eval_count": 40,
  "eval_duration": 472874000
}
```

This is the principal API call used by agents. We will build on this in
[step 3](../agent/README.md) of the lab to create our own agent for ClickHouse.

**Next:** [Step 2, ClickHouse](../clickhouse/README.md).

## Reference

### What matters in your hardware

| Hardware | What it affects |
|---|---|
| Amount of memory the GPU can use | Which models and context sizes fit |
| Speed of that memory | How fast the model writes replies |
| GPU computing power | How fast the model reads prompts |

A graphics card has its own memory, and a model runs at full speed only
if it fits there. Integrated GPUs and Apple Silicon share the computer's
memory, so they can fit larger models but usually run them more slowly.
Other programs use that memory too.

An agent sends long prompts, because they include its instructions, the
conversation and any query results. That makes reading speed important,
and it's where a GPU helps most. On a laptop with an NVIDIA RTX PRO 2000
graphics card, `qwen3.5:4b` read the benchmark's prompt about 20 times
faster on the GPU:

| `qwen3.5:4b` | Reads prompts |
|---|---|
| GPU | 1,831 tokens/s |
| CPU only | 87 tokens/s |

An integrated GPU has less computing power, so expect a smaller gain. To
compare your own, run `benchmark.py` with and without `--cpu`. The CPU
test can take several minutes.

[Learn more](#learn-more) has links to introductions to GPUs, model files and Ollama itself.

### Choosing a model

The agent needs a model that can call tools; not all models can do
so. `benchmark.py` tells you whether yours can. `hardware.py` chooses
from these:

| Model | Download | Free memory to have |
|---|---|---|
| `qwen3.5:2b` | 2.7 GB | 4 GiB |
| `qwen3.5:4b` | 3.3 GB | 6 GiB |
| `qwen3.5:9b` | 6.6 GB | 10 GiB |
| `qwen3.5:27b` | 17 GB | 22 GiB |

The free memory allows for a 32,768-token context and some room to spare.
The figure for `4b` is based on measurement; the others are estimates.

Larger models usually give better answers but are slower. On
shared memory, start with `4b` even if a larger one fits. Be aware that
smaller models may make more mistakes when using tools.

### Comparing models

1. Find a model in Ollama's [library](https://ollama.com/library). Choose one marked `tools`; its Tags page shows the sizes available.
2. Download it:

   ```bash
   ollama pull qwen3.5:2b
   ```

3. List the models you have, and whether they can call tools:

   ```bash
   python3 benchmark.py --list
   ```

4. Measure one model, or several to compare them:

   ```bash
   python3 benchmark.py --model qwen3.5:2b
   python3 benchmark.py --model qwen3.5:2b qwen3.5:4b --output horizontal
   ```

This measures speed, not quality. To judge the answers, ask each model
the same questions with `ollama run NAME`, or use the agent's `--model`
option. Delete models you don't want with `ollama rm NAME`.

### Benchmark options

| Option | Action |
|---|---|
| `--model NAME ...` | Measure one or more models |
| `--list` | List downloaded models and whether they can call tools |
| `--output vertical` | One value per line (the default) |
| `--output horizontal` | One model per line |
| `--output csv` | One model per line, with a header, for a spreadsheet |
| `--quiet` | Show only results and errors |
| `--verbose` | Also show each prompt and the model's reply |
| `--context TOKENS` | Use another context size |
| `--cpu` | Use only the CPU, to compare |

To save results for a spreadsheet:

```bash
python3 benchmark.py --model qwen3.5:2b qwen3.5:4b --output csv > results.csv
```

Only results go into the file; progress and warnings go to stderr and
still appear on the screen.

The test sends about 1,500 tokens of made-up log lines and asks for a
story, which it stops at 128 tokens. Use `--verbose` to see both.

### Context size

The context is everything the model can take into account at once,
measured in tokens (a token is part of a word). A larger one uses more
memory: `qwen3.5:4b` takes 4.1 GB at 32,768 tokens and 5.2 GB at 65,536.
It's important to agents because it determines the total amount of 
text that an agent can submit to a model in a single call. Agents
remember conversations and keep adding to them as users ask new questions. 
They submit the entire stored conversation with each call. Models 
see the same text again and again, with new information appended each time. 

In contrast to agents, models remember nothing between calls. Instead,
the engine that runs the model keeps a cache of the keys and values that
the model computes for each token it sees. The amount of information per
token depends on the model structure, such as the number of layers that
use full attention and the number and size of the KV heads in each. It
also depends on the numeric precision of the cache. Ollama uses 16 bits
per value by default, and can use 8 or 4 to save memory.

Caching context information allows models to avoid constant recalculation
of keys and values for previously seen tokens, thereby speeding up processing.
The important point is that the cache size varies based on the model
design and also scales linearly with your context size. Doubling the
context size doubles the amount of cache that will be allocated.

The agent asks Ollama for 32,768 tokens by default. To change that, use
`/set num_ctx` in the agent. To measure a different size, use the
benchmark's `--context` option. Example: `python3 benchmark.py --context 65536`.

(In case you are wondering this is where models get complicated. To 
predict the memory you have to understand the model structure, including
how mechanisms like attention work. Look
[here](https://www.nvidia.com/en-us/glossary/kv-cache/) for more information
about what's going on inside.)

### GPU setup

First check whether the GPU is being used. Run a model, then while it is 
running execute:

```bash
ollama ps
```

`PROCESSOR` should show `100% GPU`. If it shows some CPU use, the model
may simply be too big, so try a smaller one. If it's all CPU, find your
GPU below. Ollama's [GPU page](https://docs.ollama.com/gpu) lists what
is supported.

**Apple Silicon:** works without setup. Don't run Ollama in Docker on
a Mac, because containers there can't use the GPU. Intel Macs use the
CPU only.

**NVIDIA:** needs NVIDIA's driver, version 550 or newer (570 for some
older cards). `nvidia-smi` should list your GPU. If Ollama goes back to
the CPU after the computer sleeps, run:

```bash
sudo rmmod nvidia_uvm && sudo modprobe nvidia_uvm
```

**AMD integrated GPUs on Linux:** Ollama ignores some of these by default, such as the Radeon 840M and 860M. To enable them, open the service settings:

```bash
sudo systemctl edit ollama
```

Add these lines where the file says to, and save. If there's already an 
Environment line, e.g., for PATH, add yours on a new line. 

```ini
[Service]
Environment="OLLAMA_IGPU_ENABLE=1"
```

Then restart Ollama:

```bash
sudo systemctl restart ollama
```

Don't set `HSA_OVERRIDE_GFX_VERSION`, although many guides suggest it. On the 860M, Ollama works through Vulkan without it.

**AMD graphics cards on Linux:** need AMD's ROCm 7 driver. Ollama can run some cards that ROCm doesn't support through Vulkan instead; see the GPU page.

**Intel GPUs on Linux:** Ollama uses Vulkan, which may need extra packages from your distribution.

Final note: Documentation on GPU setup for Ollama is somewhat sparse.
Frontier models like Claude Opus or OpenAI Astra can solve problems with
GPUs quickly, so lean on these if you run into trouble.

### Stuck on the CPU

Once Ollama has loaded a model for the CPU only, later requests with the
same context size use it that way too, even if they don't ask for the
CPU. `benchmark.py --cpu` avoids this by unloading the model when it
finishes or you press Ctrl-C. If it is killed outright, it can't, and the
model stays on the CPU.

The next run of `benchmark.py` without `--cpu` corrects this. The agent
doesn't: it uses the same context size, so it runs slowly on the CPU. To
fix it, unload the model. The next request loads it on the GPU again:

```bash
ollama stop qwen3.5:4b
```

### Changing Ollama's settings

Ollama reads its settings from environment variables when it starts.

- **Linux:** use `sudo systemctl edit ollama` as shown above. Avoid `--full`, because it changes a file that Ollama's installer replaces when you upgrade.
- **macOS:** run, for example, `launchctl setenv OLLAMA_KEEP_ALIVE 30m`, then quit and reopen Ollama.

### Troubleshooting

| Problem | What to do |
|---|---|
| `Cannot reach Ollama` | Linux: `sudo systemctl restart ollama`. macOS: open the Ollama app. |
| Slow replies | Check `ollama ps`, then see [GPU setup](#gpu-setup) |
| `ollama ps` shows `100% CPU`, but the GPU worked before | The model may still be loaded from a CPU-only run; see [Stuck on the CPU](#stuck-on-the-cpu). Run `ollama stop qwen3.5:4b` and try again. |
| The first reply is slow, later ones aren't | Normal: Ollama is loading the model. It unloads it after 5 idle minutes. |
| The computer slows down or runs out of memory | Use a smaller model or context, and free memory with `ollama stop qwen3.5:4b` |

Ollama's log shows which GPUs it found when it started:

```bash
journalctl -u ollama -b --no-pager | grep "inference compute"   # Linux
grep "inference compute" ~/.ollama/logs/server.log              # macOS
```

### Ollama's HTTP API

See the following to learn more about APIs for Ollama: 

- [API guide](https://docs.ollama.com/api): each call, with examples
- [OpenAPI specification](https://docs.ollama.com/openapi.yaml): the formal definition of every call and field

This project uses four of the calls:

| Call | Purpose | Used by |
|---|---|---|
| [`/api/chat`](https://docs.ollama.com/api/chat) | Send messages and get a reply, with its timings | The agent, `benchmark.py` |
| `/api/tags` | List downloaded models | The agent, `benchmark.py` |
| `/api/show` | Show a model's details, such as whether it can call tools | `benchmark.py` |
| `/api/ps` | List loaded models and how much of each is on the GPU | `benchmark.py` |

Ollama also offers an [OpenAI-compatible API](https://docs.ollama.com/api/openai-compatibility) under `/v1`. This project uses Ollama's own.

### Useful commands

| Command | Action |
|---|---|
| `ollama list` | List downloaded models and their sizes |
| `ollama show NAME` | Show a model's properties, such as its context length and capabilities |
| `ollama ps` | Show loaded models and whether they are on the GPU |
| `ollama stop NAME` | Unload a model from memory |
| `ollama rm NAME` | Delete a downloaded model |

### Tests

`python3 tests/test_model.py` tests the two scripts. It needs neither Ollama nor a GPU.

### Learn more

**How Ollama works.** Ollama runs in the background and waits for HTTP
requests. When a request names a model, Ollama loads the model's file
into memory, on the GPU if it fits, and starts an engine such as llama.cpp
to run it. The engine reads the prompt, then writes the reply one token
at a time. The model stays loaded for 5 minutes after its last use, so
that the next request starts quickly.

- [Ollama FAQ](https://docs.ollama.com/faq): loading models, GPU use, context size and where models are stored
- [llama.cpp](https://github.com/ggml-org/llama.cpp): the engine that runs many of Ollama's models
- [The life of an Ollama prompt](https://eli.thegreenplace.net/2024/the-life-of-an-ollama-prompt/): follows one request through the code. Optional and technical; it is from 2024, and some details have changed.

**Model files (GGUF).** GGUF is a file format that holds a whole model:
its weights, its vocabulary and its settings. The weights are usually
quantized, which means stored with fewer bits to save memory, at a small
cost in quality. `ollama show qwen3.5:4b` gives the type as `Q4_K_M`:
roughly 4 to 5 bits per weight (`Q4`), a method called K-quants (`K`),
and the medium-sized variant (`M`).

- [GGUF on Hugging Face](https://huggingface.co/docs/hub/gguf): an introduction, with a table of quantization types
- [GGUF specification](https://github.com/ggml-org/ggml/blob/master/docs/gguf.md): the formal definition

**GPUs.** A GPU does thousands of simple calculations at once, which
suits the matrix arithmetic in a model. Reading a prompt depends mostly
on that computing power. Writing a reply depends mostly on memory speed,
because the model's weights are read again for every token. That is why
an integrated GPU, which shares the computer's memory, helps much more
with reading than with writing. Some helpful references:

- [CPU vs GPU](https://blogs.nvidia.com/blog/whats-the-difference-between-a-cpu-and-a-gpu/): an introduction to parallel processing, from NVIDIA
- [Integrated and discrete graphics](https://www.intel.com/content/www/us/en/support/articles/000057824/graphics.html): shared and dedicated memory, from Intel
- [Integrated GPUs](https://en.wikipedia.org/wiki/Graphics_processing_unit#Integrated_graphics_processing_unit): why shared memory is slower, from Wikipedia
- [LLM inference optimization](https://developer.nvidia.com/blog/mastering-llm-techniques-inference-optimization/): reading and writing in more depth, from NVIDIA. The first part is enough.
