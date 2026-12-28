"""Paired, local stdio measurements of the Hermes bridge with a synthetic desktop.

Measures the serialized CallToolResult (without the JSON-RPC envelope), and wall
time from request to response. A constant demo JPEG is a best case for deduplication.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from bemtevi.integrations import native_plugin_source

_spec = importlib.util.spec_from_file_location("hermes_transport", native_plugin_source("hermes") / "bridge.py")
_bridge_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_bridge_module)
_Bridge = _bridge_module._Bridge

if __package__:
    from .compare_agents import _stat_block, environment_info
else:
    from compare_agents import _stat_block, environment_info

STEPS = (("", 2), ("", 2), ("click #3", 1), ("click #2", 2), ("", 2))


def measure(bridge, incremental: bool) -> dict:
    since = "start" if incremental else ""
    elements = {}
    images = total_bytes = 0
    timings = []
    for command, expected_focus in STEPS:
        tool = "bemtevi_act" if command else "bemtevi_observe"
        arguments = {"commands": command} if command else {}
        if since:
            arguments["since"] = since
        start = time.perf_counter()
        result = bridge.call_tool(tool, arguments)
        timings.append(round((time.perf_counter() - start) * 1000, 3))
        total_bytes += len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode())
        items = result["content"]
        text = items[0]["text"]
        if result.get("isError") or (command and "-> ok " not in text):
            raise RuntimeError(f"{tool} failed")
        match = re.search(r"snapshot=([0-9a-f]{32}) (full|delta)", text)
        if incremental:
            if not match or (match[2] == "delta" and f"delta from {since}." not in text):
                raise RuntimeError("inconsistent observation chain")
            since = match[1]
        if not match or match[2] == "full":
            elements.clear()
        image_count = sum(i.get("type") == "image" for i in items)
        if not image_count and not (images and "Image unchanged" in text):
            raise RuntimeError("lost the visual reference")
        images += image_count
        for line in text.splitlines():
            if ref := re.match(r"^ #(\d+) ", line):
                elements[int(ref[1])] = line
            if line.startswith("Removed:"):
                for key in re.findall(r"#(\d+)", line):
                    elements.pop(int(key), None)
        focused = [key for key, value in elements.items() if " focused" in value]
        if len(elements) != 6 or focused != [expected_focus]:
            raise RuntimeError("unexpected element state after applying deltas")
    return {"response_bytes": total_bytes, "images": images, "roundtrip_ms": timings}


def benchmark(exe: Path, trials: int) -> dict:
    environment = environment_info("none")
    samples = {"full": [], "delta": []}
    with tempfile.TemporaryDirectory(prefix="bemtevi-stdio-") as temp, patch.dict(os.environ, {
        "BEMTEVI_HOME": temp, "BEMTEVI_NO_VOICE": "1", "BEMTEVI_BIN": str(exe.resolve(strict=True)),
        "BEMTEVI_NATIVE": "0",
    }):
        bridge = _Bridge(fake=True)
        try:
            bridge.ensure()
            for i in range(trials + 1):
                for name in ("full", "delta") if i % 2 == 0 else ("delta", "full"):
                    result = measure(bridge, name == "delta")
                    if i:  # Warm up each variant before measuring.
                        samples[name].append(result)
        finally:
            bridge.close()
    summary = {}
    for name, rows in samples.items():
        summary[name] = {
            "trials": len(rows),
            "responses": len(rows) * len(STEPS),
            "images": sum(r["images"] for r in rows),
            "response_bytes": sum(r["response_bytes"] for r in rows),
            "roundtrip_ms": _stat_block([t for r in rows for t in r["roundtrip_ms"]]),
        }
    return {
        "benchmark": "mcp-stdio", "environment": environment, "fake_desktop": True,
        "constant_jpeg": True, "model_calls": 0, "warmups_per_variant": 1, "summary": summary,
        "samples": samples,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=10)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.trials <= 0:
        parser.error("trials must be positive")
    executable = Path(sys.executable).with_name("bemtevi.exe" if os.name == "nt" else "bemtevi")
    report = benchmark(executable, args.trials)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(json.dumps(report["summary"], indent=2))
