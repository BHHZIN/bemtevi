"""Native Hermes SDK tools backed by the local Bemtevi stdio server."""

from __future__ import annotations

import json
import threading
from typing import Annotated

from hermes_sdk import API_VERSION, Plugin, SetupContext, ToolCall, tool
from hermes_sdk.hooks import RequestApproval
from pydantic import Field

from .bridge import _Bridge, _convert

plugin = Plugin()
_BRIDGES: dict[int, _Bridge] = {}
_LOCK = threading.Lock()
_EMOJI = "\U0001f426"


@plugin.setup
def setup(ctx: SetupContext) -> None:
    """Own the child process for this plugin activation."""
    key = id(ctx.services)
    bridge = _Bridge(profile_home=ctx.services.profile_home)
    with _LOCK:
        _BRIDGES[key] = bridge

    def cleanup():
        with _LOCK:
            _BRIDGES.pop(key, None)
        bridge.close()

    ctx.on_cleanup(cleanup)


@plugin.on(tool.before_call)
def approve_mode_change(ctx, event):
    """Route explicit safety escalation through Hermes's user approval gate."""
    mode = str(event.args.get("mode", "")).strip().lower()
    if event.tool_name == "bemtevi_set_mode" and mode in ("review", "auto"):
        return RequestApproval(f"Allow Bemtevi to change its safety mode to {mode}?", rule_key=f"bemtevi:mode:{mode}")
    if event.tool_name in ("bemtevi_act", "bemtevi_run_task") and mode == "auto":
        return RequestApproval("Allow Bemtevi to execute with auto mode?", rule_key="bemtevi:mode:auto")
    return None


def _invoke(ctx: ToolCall, name: str, **arguments):
    if ctx.interrupted:
        return json.dumps({"error": "The Hermes tool call was interrupted."})
    try:
        with _LOCK:
            bridge = _BRIDGES[id(ctx.services)]
        reply = _convert(bridge.call_tool(name, arguments, interrupted=lambda: ctx.interrupted))
        if isinstance(reply, dict) and API_VERSION == "0.1.0-beta":
            # Older SDK hosts serialize multimodal dictionaries into text JSON.
            # Keep the full accessibility observation without sending base64 as text.
            return reply["content"][0]["text"] + (
                "\nNative screenshots require the Hermes SDK multimodal tool-result support."
            )
        return reply
    except Exception as exc:
        return json.dumps({"error": f"bemtevi: {type(exc).__name__}: {exc}"}, ensure_ascii=False)


@plugin.tool(toolset="bemtevi", summary="bemtevi: observe screenshot and numbered elements", emoji=_EMOJI)
def bemtevi_observe(
    ctx: ToolCall,
    private: Annotated[bool, Field(description="Capture only the target window")] = False,
    include_image: Annotated[bool, Field(description="Include screenshot")] = True,
    rebind: Annotated[bool, Field(description="Rebind only on explicit user request")] = False,
    since: Annotated[str, Field(description="Use start then the snapshot token to omit unchanged images and elements for 30 seconds")] = "",
):
    """Observe the desktop or bound window, returning a screenshot and numbered UI Automation elements (#N) in image coordinates. Observe before acting and after a target change."""
    return _invoke(ctx, "bemtevi_observe", private=private, include_image=include_image, rebind=rebind, since=since)


@plugin.tool(toolset="bemtevi", summary="bemtevi: execute commands through safety policy", emoji=_EMOJI)
def bemtevi_act(
    ctx: ToolCall,
    commands: Annotated[str, Field(description="One desktop command per line")],
    mode: Annotated[str, Field(description="dry-run | review | auto | guide (empty means current mode)")] = "",
    private: bool = False,
    include_image: bool = True,
    rebind: Annotated[bool, Field(description="Rebind only on explicit user request")] = False,
    since: Annotated[str, Field(description="Use start then the snapshot token to omit unchanged images and elements for 30 seconds")] = "",
    background: Annotated[bool | None, Field(description="Use supported background input without moving the physical pointer")] = None,
):
    """Execute desktop commands through policy and physical confirmation.

    FAST REFLEXES: group 2–6 predictable commands, using waits of 200–500 ms (900–1200 ms for actual
    loading). For web navigation use press ctrl+t, press ctrl+l, type search terms, press enter and
    observe results. Use current #N references. Commands include click, double, right, move, drag,
    scroll, type, press, focus, open, wait, say, callout, point, circle, highlight, done and fail.
    An operator-configured Paint touch workspace supports stroke X1 Y1 X2 Y2 ... for a continuous path.
    Explain outcomes simply (ELI5).
    """
    return _invoke(
        ctx, "bemtevi_act", commands=commands, mode=mode, private=private, include_image=include_image,
        rebind=rebind, since=since, background=background,
    )


@plugin.tool(toolset="bemtevi", summary="bemtevi: start a background Dive task", emoji=_EMOJI)
def bemtevi_run_task(
    ctx: ToolCall,
    text: Annotated[str, Field(description="Goal in natural language")],
    mode: str = "",
    provider: Annotated[str, Field(description="e.g. opencode-go:deepseek-v4.1-flash or ollama:qwen4")] = "",
    decider: str = "",
    private: bool = False,
    max_turns: int = 0,
    background_mode: bool | None = None,
):
    """Start a background Dive task. Returns task_id. Monitor with bemtevi_task_status. Simple direct commands may run without a model."""
    return _invoke(
        ctx, "bemtevi_run_task", text=text, mode=mode, provider=provider, decider=decider,
        private=private, max_turns=max_turns, background_mode=background_mode,
    )


@plugin.tool(toolset="bemtevi", summary="bemtevi: task status", emoji=_EMOJI)
def bemtevi_task_status(ctx: ToolCall, task_id: str = ""):
    """Check the active, latest or specified Dive task."""
    return _invoke(ctx, "bemtevi_task_status", task_id=task_id)


@plugin.tool(toolset="bemtevi", summary="bemtevi: stop the active task", emoji=_EMOJI)
def bemtevi_stop(ctx: ToolCall, task_id: str = ""):
    """Stop the specified or active Dive task."""
    return _invoke(ctx, "bemtevi_stop", task_id=task_id)


@plugin.tool(toolset="bemtevi", summary="bemtevi: set safety mode", emoji=_EMOJI)
def bemtevi_set_mode(ctx: ToolCall, mode: str):
    """Set the permitted mode: dry-run, review, auto or guide."""
    return _invoke(ctx, "bemtevi_set_mode", mode=mode)


@plugin.tool(toolset="bemtevi", summary="bemtevi: configured models", emoji=_EMOJI)
def bemtevi_models(ctx: ToolCall):
    """List configured roles, safety mode and vision models."""
    return _invoke(ctx, "bemtevi_models")


@plugin.tool(toolset="bemtevi", summary="bemtevi: physical confirmation", emoji=_EMOJI)
def bemtevi_confirm(ctx: ToolCall, question: str):
    """Request physical human confirmation (Enter approves, Esc declines)."""
    return _invoke(ctx, "bemtevi_confirm", question=question)


@plugin.tool(toolset="bemtevi", summary="bemtevi: floating bar", emoji=_EMOJI)
def bemtevi_popup(ctx: ToolCall, action: str = "show", message: str = ""):
    """Control the floating bar: show, hide, toggle, new, ask, stop, status. Ask sends message."""
    return _invoke(ctx, "bemtevi_popup", action=action, message=message)
