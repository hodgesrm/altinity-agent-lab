#!/usr/bin/env python3
"""Tests for hardware.py and benchmark.py. They need neither Ollama nor a GPU."""
import contextlib
import csv
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import benchmark  # noqa: E402
import hardware  # noqa: E402
from hardware import GIB, gpu  # noqa: E402

# Written to match the documented formats, not captured from a real Mac
MAC = {
    "sysctl -n hw.memsize": str(16 * GIB),
    "sysctl -n hw.optional.arm64": "1",
    "sysctl -n machdep.cpu.brand_string": "Apple M4",
    "vm_stat": "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
               "Pages free:                              262144.\n"
               "Pages active:                            400000.\n"
               "Pages inactive:                          262144.\n"
               "Pages speculative:                            0.\n"
               "Pages purgeable:                              0.\n",
    "system_profiler SPDisplaysDataType -json":
        json.dumps({"SPDisplaysDataType": [{"sppci_model": "Apple M4", "sppci_cores": "10"}]}),
}


def fake_run(outputs):
    return mock.patch.object(hardware, "run", lambda *command: outputs.get(" ".join(command), ""))


def computer(free, *gpus):
    return {"cpu": "Test", "threads": 8, "total": 64 * GIB, "free": free * GIB, "gpus": list(gpus)}


class Suggestions(unittest.TestCase):
    def check(self, info, start, largest):
        self.assertEqual(hardware.suggest(*hardware.usable(info)), (start, largest))

    def test_shared_memory_starts_small_even_with_room(self):
        info = computer(40, gpu("iGPU", True, 34 * GIB))
        self.check(info, "qwen3.5:4b", "qwen3.5:27b")
        self.assertIn("(slower)", hardware.report(info))

    def test_shared_memory_is_limited_by_free_memory(self):
        self.check(computer(5, gpu("iGPU", True, 34 * GIB)), "qwen3.5:2b", "qwen3.5:2b")

    def test_graphics_card_uses_its_own_memory(self):
        card = gpu("Card", False, 12 * GIB)
        self.check(computer(2, gpu("iGPU", True), card), "qwen3.5:9b", "qwen3.5:9b")

    def test_cpu_only(self):
        self.check(computer(12), "qwen3.5:4b", "qwen3.5:9b")

    def test_too_little_memory(self):
        self.check(computer(3), None, None)
        self.assertIn("too little", hardware.report(computer(3)))


class Detection(unittest.TestCase):
    def test_apple_silicon(self):
        with fake_run(MAC):
            info = hardware.macos()
        self.assertEqual((info["cpu"], info["total"], info["free"]),
                         ("Apple M4", 16 * GIB, 8 * GIB))
        self.assertEqual(info["gpus"][0]["name"], "Apple M4 GPU, 10 cores")
        self.assertTrue(info["gpus"][0]["shared"])

    def test_intel_mac_uses_the_cpu(self):
        with fake_run({**MAC, "sysctl -n hw.optional.arm64": ""}):
            self.assertEqual(hardware.macos()["gpus"], [])

    def test_nvidia(self):
        query = "nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits"
        with fake_run({query: "NVIDIA GeForce RTX 4060 Laptop GPU, 8188\nNVIDIA Shared, [N/A]"}):
            card, shared = hardware.nvidia_gpus()
        self.assertEqual((card["name"], card["shared"], card["memory"]),
                         ("NVIDIA GeForce RTX 4060 Laptop GPU", False, 8188 * 1024 ** 2))
        self.assertEqual((shared["shared"], shared["memory"]), (True, None))

    def linux_gpu(self, **files):
        with tempfile.TemporaryDirectory() as folder:
            device = Path(folder) / "card1" / "device"
            device.mkdir(parents=True)
            (Path(folder) / "card1-DP-1").mkdir()
            for name, text in files.items():
                (device / name).write_text(text)
            with mock.patch.object(hardware, "SYS_DRM", Path(folder)), fake_run({}), \
                    mock.patch.object(hardware.shutil, "which", return_value=None):
                return hardware.linux_gpus()

    def test_amd_integrated_and_card(self):
        files = dict(vendor="0x1002\n", mem_info_vram_total=str(8 * GIB),
                     mem_info_gtt_total=str(24 * GIB))
        [integrated] = self.linux_gpu(**files)
        self.assertEqual((integrated["shared"], integrated["memory"]), (True, 32 * GIB))
        [card] = self.linux_gpu(**files, board_info="type : cem")
        self.assertEqual((card["shared"], card["memory"]), (False, 8 * GIB))

    def test_nvidia_without_driver(self):
        found = self.linux_gpu(vendor="0x10de\n")
        self.assertIn("driver", found[0]["note"])
        self.assertIsNone(hardware.usable(computer(12, *found))[0])  # so it runs on the CPU
        self.assertIn("driver", hardware.report(computer(12, *found)))

    def test_missing_command(self):
        self.assertEqual(hardware.run("no-such-command-here"), "")


class Benchmark(unittest.TestCase):
    def measure(self, vram, **options):
        self.sent = []

        def api(host, path, body=None):
            self.sent.append((path, body))
            return {"/api/show": {"capabilities": ["tools"]},
                    "/api/tags": {"models": [{"name": "other", "digest": "d2"},
                                              {"name": "m:latest", "digest": "d1"}]},
                    # Ollama may report a model under another of its names
                    "/api/ps": {"models": [{"name": "m:7b", "digest": "d1",
                                            "size": 1000, "size_vram": vram}]},
                    "/api/chat": {"prompt_eval_count": 2000, "prompt_eval_duration": 4 * 10**9,
                                  "eval_count": 100, "eval_duration": 5 * 10**9,
                                  "message": {"content": "Once upon a time"}}}[path]
        with mock.patch.object(benchmark, "api", api):
            return benchmark.measure("http://x", "m", 4096, **options)

    def test_measurements(self):
        r = self.measure(1000)
        self.assertEqual((r["read"], r["write"], r["gpu"], r["turn"]), (500, 20, 100, 20))
        self.assertEqual(benchmark.warnings(r), [])

    def test_warnings(self):
        r = self.measure(400)
        self.assertIn("GPU setup", benchmark.warnings(r)[0])
        self.assertEqual(benchmark.warnings(r, want_gpu=False), [])
        self.assertIn("can't call tools", benchmark.warnings({**r, "gpu": 100, "tools": False})[0])

    def test_cpu_run_unloads_the_model(self):
        self.measure(0, gpu_layers=0)
        self.assertEqual(self.sent[-1][1]["keep_alive"], 0)

    def test_interrupted_cpu_run_unloads_the_model(self):
        with mock.patch.object(benchmark, "make_prompt", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.measure(0, gpu_layers=0)
        self.assertEqual(self.sent[-1][1]["keep_alive"], 0)

    def test_model_left_on_the_cpu_is_reloaded(self):
        def unloads():
            return [body for _, body in self.sent if body and body.get("keep_alive") == 0]
        self.measure(0)
        self.assertEqual(len(unloads()), 1)
        self.measure(1000)  # already on the GPU
        self.assertEqual(unloads(), [])

    def test_outputs(self):
        results = [self.measure(1000), {**self.measure(1000), "model": 'odd,"name'}]
        for r in results:
            r["seconds"] = 12.345
        blocks = benchmark.vertical(results).split("\n\n")
        self.assertEqual(len(blocks), 2)
        self.assertRegex(blocks[0], r"(?m)^Reads prompts +500 tokens/s$")
        self.assertRegex(blocks[0], r"(?m)^Test time +12.3 s$")
        lines = benchmark.horizontal(results).splitlines()
        self.assertEqual(len(lines), 3)
        self.assertRegex(lines[1], r"^m .* 500 tokens/s +20.0 tokens/s +yes +20.0 s +12.3 s$")
        rows = list(csv.DictReader(io.StringIO(benchmark.as_csv(results))))
        self.assertEqual([row["model"] for row in rows], ["m", 'odd,"name'])
        self.assertEqual((rows[0]["context_tokens"], rows[0]["gpu_percent"],
                          rows[0]["read_tokens_per_second"], rows[0]["calls_tools"]),
                         ("4096", "100.0", "500.0", "yes"))

    def run_main(self, *options):
        """Run the program with one missing model and one that is not on the GPU."""
        good = self.measure(400)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(benchmark, "measure", side_effect=[
                benchmark.BenchmarkError("Model not found."), good]) as measure, \
                mock.patch("sys.argv", ["benchmark.py", "--model", "bad", "m", *options]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as stop:
            benchmark.main()
        self.assertEqual(stop.exception.code, 1)
        self.assertTrue(measure.call_args[1]["unload"])
        return out.getvalue(), err.getvalue()

    def test_only_results_go_to_standard_output(self):
        for options in ([], ["--quiet"], ["--verbose"]):
            out, err = self.run_main("--output", "csv", *options)
            self.assertEqual(len(out.splitlines()), 2, options)
            self.assertIn("bad: Model not found.", err)

    def test_quiet_and_verbose(self):
        self.assertEqual(self.run_main("--quiet")[1], "bad: Model not found.\n")
        normal, verbose = self.run_main()[1], self.run_main("--verbose")[1]
        self.assertIn("Warning", normal)
        self.assertNotIn("Once upon a time", normal)
        self.assertIn("service=checkout", verbose)
        self.assertIn("Once upon a time", verbose)

    def test_progress_dots(self):
        output = io.StringIO()
        with mock.patch.object(benchmark, "DOT_EVERY", 0.01), \
                contextlib.redirect_stderr(output), self.assertRaises(ValueError):
            with benchmark.progress("Measuring m"):
                time.sleep(0.1)
                raise ValueError  # the line must still be finished
        self.assertRegex(output.getvalue(), r"^Measuring m \.{2,}\n$")

    def test_list(self):
        def api(host, path, body=None):
            if path == "/api/tags":
                return {"models": [{"name": "big", "size": 9 * 10**9},
                                   {"name": "small", "size": 10**9}]}
            return {"capabilities": ["tools"] if body["model"] == "big" else []}
        with mock.patch.object(benchmark, "api", api):
            lines = benchmark.list_models("http://x").splitlines()
        self.assertRegex(lines[1], r"^small +1.0 GB +no$")
        self.assertRegex(lines[2], r"^big +9.0 GB +yes$")

    def test_unreachable(self):
        with self.assertRaisesRegex(benchmark.BenchmarkError, "Cannot reach Ollama"):
            benchmark.api("http://127.0.0.1:1", "/api/ps")


if __name__ == "__main__":
    unittest.main()
