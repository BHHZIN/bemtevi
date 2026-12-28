"""Run the real Hermes AIAgent inside the benchmark's existing Win32 job."""

from __future__ import annotations

import argparse
import json
import os
import site
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("runtime", type=Path)
parser.add_argument("query", type=Path)
parser.add_argument("toolset")
args = parser.parse_args()

source = args.runtime / "hermes-agent"
packages = args.runtime / "site-packages"
paths = [source, packages, *packages.glob("*.hpkg"), packages / "win32", packages / "win32/lib", packages / "Pythonwin"]
os.environ["PYTHONPATH"] = os.pathsep.join(map(str, paths))
sys.path.insert(0, str(source))
site.addsitedir(str(packages))

from hermes_cli import plugins  # noqa: E402
from hermes_cli.runtime_provider import resolve_runtime_provider  # noqa: E402
from run_agent import AIAgent  # noqa: E402

trace = []


def complete(call_id, name, call_args, result):
    image_count = 0
    if isinstance(result, dict) and result.get("_multimodal") is True:
        image_count = sum(part.get("type") == "image_url" for part in result.get("content", []))
    trace.append({"type": "tool", "name": name, "images": image_count, "result_type": type(result).__name__})


plugins.discover_plugins(force=True)
loaded = {item["name"]: item for item in plugins.get_plugin_manager().list_plugins()}
assert loaded["fixture_guard"]["enabled"] and loaded["fixture_guard"]["hooks"] == 1, "fixture guard missing"
if args.toolset == "bemtevi":
    assert loaded["bemtevi"]["enabled"] and loaded["bemtevi"]["tools"] == 9, "Bemtevi SDK tools missing"
route = resolve_runtime_provider(requested="opencode-go", target_model="deepseek-v4.1-flash")
agent = AIAgent(
    model="deepseek-v4.1-flash", api_key=route.get("api_key"), base_url=route.get("base_url"),
    provider=route.get("provider"), requested_provider=route.get("requested_provider"),
    api_mode=route.get("api_mode"), credential_pool=route.get("credential_pool"),
    max_iterations=12, run_budget_seconds=180, enabled_toolsets=[args.toolset],
    platform="cli", quiet_mode=True, reasoning_config={"effort": "low"},
    skip_context_files=True, skip_memory=True, tool_complete_callback=complete,
)
result = agent.run_conversation(args.query.read_text("utf-8"))
tokens = {
    "input": getattr(agent, "session_input_tokens", 0),
    "output": getattr(agent, "session_output_tokens", 0),
    "reasoning": getattr(agent, "session_reasoning_tokens", 0),
    "cache_read": getattr(agent, "session_cache_read_tokens", 0),
}
for event in trace:
    print(json.dumps(event, ensure_ascii=False))
print(json.dumps({
    "type": "result", "exit_code": 0 if result.get("completed") else 1,
    "text": str(result.get("final_response") or "")[:400],
    "tokens": tokens, "api_calls": result.get("api_calls", 0),
    "estimated_cost_usd": result.get("estimated_cost_usd"), "failure_reason": result.get("failure_reason"),
}, ensure_ascii=False))
