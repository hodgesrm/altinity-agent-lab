#!/usr/bin/env python3
"""Show this computer's CPU, memory and GPU, and suggest a model to start with.

Works on Linux and macOS, needs no packages, and changes nothing.
"""
import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

GIB = 1024 ** 3
SYS_DRM = Path("/sys/class/drm")
VENDORS = {"0x1002": "AMD", "0x10de": "NVIDIA", "0x8086": "Intel"}

# Models, largest first, with the free memory (GiB) to have for each. This covers the
# model, a 32,768-token context and some room to spare. Estimates, except for 4b.
MODELS = [("qwen3.5:27b", 22), ("qwen3.5:9b", 10), ("qwen3.5:4b", 6), ("qwen3.5:2b", 4)]


def run(*command):
    """The command's output, or "" if it is missing or fails."""
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=20,
                              check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def gpu(name, shared, memory=None, note=""):
    """`shared` GPUs use the computer's memory. `memory` is the most the GPU can use, if known."""
    return {"name": name, "shared": shared, "memory": memory, "note": note}


# --- Linux ---

def linux():
    cpu = re.search(r"model name\s*:\s*(.+)", read("/proc/cpuinfo"))
    memory = {k: int(v) * 1024 for k, v in re.findall(r"(\w+):\s+(\d+) kB", read("/proc/meminfo"))}
    return {"cpu": cpu[1] if cpu else platform.machine(), "threads": os.cpu_count(),
            "total": memory["MemTotal"], "free": memory["MemAvailable"],
            "gpus": nvidia_gpus() + linux_gpus()}


def nvidia_gpus():
    found = []
    for line in run("nvidia-smi", "--query-gpu=name,memory.total",
                    "--format=csv,noheader,nounits").splitlines():
        name, _, mib = line.rpartition(",")
        mib = mib.strip()
        # Chips that share the computer's memory report no size of their own
        found.append(gpu(name.strip(), not mib.isdigit(),
                         int(mib) * 1024 ** 2 if mib.isdigit() else None))
    return found


def linux_gpus():
    found = []
    for card in sorted(SYS_DRM.glob("card[0-9]*")):
        device = card / "device"
        vendor = VENDORS.get(read(device / "vendor"))
        if "-" in card.name or not vendor:  # card1-DP-1 is a display, not a GPU
            continue
        slot = device.resolve().name
        name = pci_name(slot) or f"{vendor} GPU"
        if vendor == "NVIDIA":
            if not shutil.which("nvidia-smi"):
                found.append(gpu(name, False, None, "its driver isn't installed (no nvidia-smi)"))
        elif vendor == "AMD":
            own = int(read(device / "mem_info_vram_total") or 0)
            borrowed = int(read(device / "mem_info_gtt_total") or 0)
            # The driver provides these files only for graphics cards
            is_card = any((device / f).exists() for f in ("board_info", "mem_info_vram_vendor"))
            found.append(gpu(name, not is_card, own if is_card else own + borrowed))
            found[-1]["reserved"] = 0 if is_card else own
        else:
            found.append(gpu(name, slot == "0000:00:02.0"))  # where Intel puts integrated GPUs
    return found


def pci_name(slot):
    """The GPU's name from lspci, e.g. 'AMD Radeon 840M / 860M Graphics'."""
    fields = dict(re.findall(r"^(Vendor|Device):\s*(.+)$", run("lspci", "-vmm", "-s", slot), re.M))
    if "Device" not in fields:
        return ""
    device = re.search(r"\[(.+)\]", fields["Device"])  # the product name is in brackets
    vendor = re.sub(r"^Advanced Micro Devices.*", "AMD", fields.get("Vendor", ""))
    vendor = re.sub(r" Corporation$", "", vendor)
    return f"{vendor} {device[1] if device else fields['Device']}".strip()


# --- macOS ---

def macos():
    total = int(run("sysctl", "-n", "hw.memsize"))
    stats = run("vm_stat")
    page = int(re.search(r"page size of (\d+)", stats)[1])
    pages = dict(re.findall(r"^Pages (free|inactive|speculative|purgeable):\s+(\d+)", stats, re.M))
    chip = run("sysctl", "-n", "machdep.cpu.brand_string")
    gpus = []
    if run("sysctl", "-n", "hw.optional.arm64") == "1":
        cores = ""
        try:
            info = json.loads(run("system_profiler", "SPDisplaysDataType", "-json"))
            cores = next(g["sppci_cores"] for g in info["SPDisplaysDataType"] if "sppci_cores" in g)
        except (ValueError, KeyError, StopIteration):
            pass
        # macOS lets the GPU use roughly two thirds of the memory
        gpus.append(gpu(f"{chip} GPU" + (f", {cores} cores" if cores else ""), True, total * 2 // 3))
    return {"cpu": chip, "threads": os.cpu_count(), "total": total,
            "free": min(total, sum(map(int, pages.values())) * page), "gpus": gpus}


# --- Suggestion ---

def usable(info):
    """The GPU to use (or None for the CPU) and the memory a model can have on it, in bytes."""
    cards = [g for g in info["gpus"] if not g["shared"] and g["memory"]]
    if cards:
        best = max(cards, key=lambda g: g["memory"])
        return best, best["memory"]
    shared = [g for g in info["gpus"] if g["shared"]]
    if shared:
        best = max(shared, key=lambda g: g["memory"] or 0)
        free = info["free"] + best.get("reserved", 0)
        return best, min(free, best["memory"] or free)
    return None, info["free"]


def suggest(best, memory):
    """The model to start with and the largest that should fit, or None for each if none does."""
    fits = [name for name, need in MODELS if memory >= need * GIB]
    if not fits:
        return None, None
    # Larger models run at a good speed only on a graphics card with its own memory
    slow = best is None or best["shared"]
    start = "qwen3.5:4b" if slow and "qwen3.5:4b" in fits else fits[0]
    return start, fits[0]


def size(amount):
    return f"{amount / GIB:.1f} GiB"


def report(info):
    lines = [f"CPU      {info['cpu']}, {info['threads']} threads",
             f"Memory   {size(info['total'])}, {size(info['free'])} free"]
    for g in info["gpus"]:
        kind = "shares the computer's memory" if g["shared"] else "has its own memory"
        amount = f", can use up to {size(g['memory'])}" if g["memory"] else ""
        lines.append(f"GPU      {g['name']}")
        lines.append(f"         {g['note'] or kind + amount}")
    if not info["gpus"]:
        lines.append("GPU      none that Ollama can use was found; models will run on the CPU")
    best, memory = usable(info)
    start, largest = suggest(best, memory)
    lines += ["", f"A model can use about {size(memory)} on the "
              + (f"{best['name']}." if best else "CPU.")]
    if start is None:
        lines.append("That is too little for the agent. Close other programs and try again.")
    else:
        lines.append(f"Start with:           {start}")
        if largest != start:
            lines.append(f"Largest that may fit: {largest} (slower)")
    return "\n".join(lines)


if __name__ == "__main__":
    readers = {"Linux": linux, "Darwin": macos}
    if platform.system() not in readers:
        raise SystemExit("This script supports Linux and macOS only.")
    print(report(readers[platform.system()]()))
