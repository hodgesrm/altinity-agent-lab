#!/usr/bin/env python3
"""Measure how fast models run, and whether they are running on the GPU.

Results go to standard output. Progress, warnings and errors go to standard error,
so results can be saved with > FILE.
"""
import argparse
import contextlib
import csv
import io
import json
import sys
import threading
import time
import urllib.error
import urllib.request

PROMPT_LINES = 60   # about 1,500 tokens
REPLY_TOKENS = 128  # replies are stopped at this length
DOT_EVERY = 3       # seconds between progress dots


class BenchmarkError(RuntimeError):
    pass


def api(host, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(host + path, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=600) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        with e:
            detail = e.read().decode(errors="replace")
        if e.code == 404 and body:
            raise BenchmarkError(f"Model not found. Run: ollama pull {body['model']}") from None
        raise BenchmarkError(f"Ollama answered HTTP {e.code}: {detail}") from None
    except (urllib.error.URLError, OSError) as e:
        raise BenchmarkError(f"Cannot reach Ollama at {host}: {getattr(e, 'reason', e)}") from None


@contextlib.contextmanager
def progress(label, quiet=False):
    """Print the label, then a dot every few seconds until the work is done."""
    if quiet:
        yield
        return

    def show(text):
        print(text, end="", file=sys.stderr, flush=True)

    def dots():
        while not done.wait(DOT_EVERY):
            show(".")

    done = threading.Event()
    thread = threading.Thread(target=dots, daemon=True)
    show(label + " ")
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()
        show("\n")


def make_prompt():
    # Starting with the time stops Ollama reusing work from an earlier run
    lines = [f"Log started at {time.time_ns()}."]
    lines += [f"{i:04d} service=checkout status={200 + i * 7 % 300} latency_ms={i * 37 % 900} "
              f"region=eu-{i % 5}" for i in range(PROMPT_LINES)]
    return "\n".join(lines) + "\nWrite a long, detailed story about the person who reads this log."


def installed(host):
    """The downloaded models, smallest first, each with "tools" added."""
    models = sorted(api(host, "/api/tags")["models"], key=lambda m: m["size"])
    return [{**m, "tools": can_call_tools(host, m["name"])} for m in models]


def can_call_tools(host, model):
    return "tools" in api(host, "/api/show", {"model": model}).get("capabilities", [])


def find_loaded(host, model):
    """Ollama's details of the model if it is in memory, or None."""
    # Compare digests, because one model can have several names
    names = (model, f"{model}:latest")
    digest = next((m["digest"] for m in api(host, "/api/tags")["models"] if m["name"] in names), "")
    return next((m for m in api(host, "/api/ps")["models"] if m["digest"] == digest), None)


def unload_model(host, model):
    api(host, "/api/chat", {"model": model, "messages": [], "keep_alive": 0})


def measure(host, model, context, gpu_layers=None, unload=False):
    started = time.monotonic()
    options = {"num_ctx": context, "num_predict": REPLY_TOKENS, "temperature": 0}
    if gpu_layers is not None:
        options["num_gpu"] = gpu_layers
    settings = {"model": model, "stream": False, "options": options}
    tools = can_call_tools(host, model)
    if gpu_layers is None:
        # Ollama keeps using a model as it was loaded, even if that was for the CPU only
        loaded = find_loaded(host, model)
        if loaded and loaded.get("size_vram", 0) < loaded["size"]:
            unload_model(host, model)
    try:
        api(host, "/api/chat", {**settings, "messages": []})  # load the model
        prompt = make_prompt()
        reply = api(host, "/api/chat", {**settings, "think": False,
                                        "messages": [{"role": "user", "content": prompt}]})
        loaded = find_loaded(host, model)
        if loaded is None:
            raise BenchmarkError(f"{model} was unloaded before it could be checked. Try again.")
        seconds = time.monotonic() - started
    finally:
        # Even after Ctrl-C, don't leave a CPU run loaded: later requests would use the CPU too
        if unload or gpu_layers is not None:
            with contextlib.suppress(BenchmarkError):  # keep the original error, if any
                unload_model(host, model)
    read = reply["prompt_eval_count"] / reply["prompt_eval_duration"] * 1e9
    write = reply["eval_count"] / reply["eval_duration"] * 1e9
    return {"model": model, "context": context, "memory": loaded["size"] / 1e9,
            "gpu": loaded.get("size_vram", 0) / loaded["size"] * 100,
            "read": read, "write": write, "tools": tools, "seconds": seconds,
            "turn": 5000 / read + 200 / write,  # a typical request from the agent
            "prompt": prompt, "reply": reply["message"]["content"],
            "prompt_tokens": reply["prompt_eval_count"], "reply_tokens": reply["eval_count"]}


# Each result: its key, its name in vertical, horizontal and CSV output, and its format
FIELDS = [
    ("model", "Model", "MODEL", "model", "{}"),
    ("context", "Context", "CONTEXT", "context_tokens", "{:,} tokens"),
    ("memory", "Memory used", "MEMORY", "memory_gb", "{:.1f} GB"),
    ("gpu", "On the GPU", "ON GPU", "gpu_percent", "{:.0f}%"),
    ("read", "Reads prompts", "READS", "read_tokens_per_second", "{:.0f} tokens/s"),
    ("write", "Writes replies", "WRITES", "write_tokens_per_second", "{:.1f} tokens/s"),
    ("tools", "Calls tools", "TOOLS", "calls_tools", "{}"),
    ("turn", "Typical turn", "TURN", "typical_turn_seconds", "{:.1f} s"),
    ("seconds", "Test time", "TEST TIME", "test_seconds", "{:.1f} s"),
]


def yes_no(value):
    return {True: "yes", False: "no"}[value] if isinstance(value, bool) else value


def show(value, style):
    return style.format(yes_no(value))


def vertical(results):
    width = max(len(field[1]) for field in FIELDS) + 2
    return "\n\n".join("\n".join(f"{name:<{width}}{show(r[key], style)}"
                                 for key, name, _, _, style in FIELDS) for r in results)


def horizontal(results):
    return table([[field[2] for field in FIELDS]]
                 + [[show(r[key], style) for key, *_, style in FIELDS] for r in results])


def as_csv(results):
    """Plain numbers without units, so that a spreadsheet can calculate with them."""
    def plain(value):
        return round(value, 2) if isinstance(value, float) else yes_no(value)

    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(field[3] for field in FIELDS)
    writer.writerows([plain(r[field[0]]) for field in FIELDS] for r in results)
    return text.getvalue().rstrip("\n")


OUTPUTS = {"vertical": vertical, "horizontal": horizontal, "csv": as_csv}


def exchange(r):
    """The prompt sent and the reply received, for --verbose."""
    cut = ", where the test stops it" if r["reply_tokens"] >= REPLY_TOKENS else ""
    return (f"--- Prompt to {r['model']} ({r['prompt_tokens']:,} tokens) ---\n{r['prompt']}\n"
            f"--- Reply ({r['reply_tokens']} tokens{cut}) ---\n{r['reply']}\n---\n")


def warnings(r, want_gpu=True):
    found = []
    if want_gpu and r["gpu"] < 99:
        found.append(f"Warning: {r['model']} is not fully on the GPU. "
                     "See 'GPU setup' in README.md.")
    if not r["tools"]:
        found.append(f"Warning: {r['model']} can't call tools, which the agent needs.")
    return found


def table(rows):
    """Rows of text as aligned columns."""
    widths = [max(map(len, column)) for column in zip(*rows)]
    return "\n".join("  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip()
                     for row in rows)


def list_models(host):
    models = installed(host)
    if not models:
        return "No models are downloaded. Run: ollama pull qwen3.5:4b"
    return table([("MODEL", "SIZE", "CALLS TOOLS")] + [
        (m["name"], f"{m['size'] / 1e9:.1f} GB", "yes" if m["tools"] else "no") for m in models])


def log(text):
    print(text, file=sys.stderr, flush=True)


def benchmark(host, models, context, cpu=False, quiet=False, verbose=False):
    """Measure models one at a time. Returns the results and whether every model worked."""
    results = []
    for model in models:
        try:
            with progress(f"Measuring {model}", quiet):
                # With several models, unload each one to leave room for the next
                r = measure(host, model, context, 0 if cpu else None, unload=len(models) > 1)
        except BenchmarkError as e:
            log(f"{model}: {e}")
            continue
        results.append(r)
        if verbose:
            log(exchange(r))
        if not quiet:
            for warning in warnings(r, want_gpu=not cpu):
                log(warning)
    return results, len(results) == len(models)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", nargs="+", default=["qwen3.5:4b"], metavar="NAME",
                        help="one or more models to measure (default: qwen3.5:4b)")
    parser.add_argument("--list", action="store_true", help="list downloaded models and exit")
    parser.add_argument("--output", choices=OUTPUTS, default="vertical",
                        help="how to show the results (default: vertical)")
    parser.add_argument("--context", type=int, default=32768, metavar="TOKENS",
                        help="context size (default: 32768)")
    parser.add_argument("--cpu", action="store_true", help="use only the CPU, to compare")
    parser.add_argument("--host", default="http://localhost:11434", metavar="URL",
                        help="Ollama's address (default: http://localhost:11434)")
    amount = parser.add_mutually_exclusive_group()
    amount.add_argument("--quiet", action="store_true", help="show only results and errors")
    amount.add_argument("--verbose", action="store_true",
                        help="also show each prompt and the model's reply")
    args = parser.parse_args()
    host = args.host.rstrip("/")
    try:
        if args.list:
            print(list_models(host))
            return
        results, ok = benchmark(host, args.model, args.context, args.cpu, args.quiet, args.verbose)
    except BenchmarkError as e:
        sys.exit(str(e))
    if results:
        if not args.quiet:
            log("")
        print(OUTPUTS[args.output](results))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
