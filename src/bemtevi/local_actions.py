"""Single-command local execution for explicitly finalized popup requests."""

from __future__ import annotations

import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from .agent_hub import AgentHub
from .agent_link import AgentLink
from .core import automatic_workspace
from .core.action_feedback import ActionFeedback
from .core.affinity import TargetUnavailable
from .core.documents import document_context
from .core.types import Command, Mode, Observation, Verdict
from .core.uia import same_target
from .core.window_watch import WindowWatch, can_watch
from .voice.continuous import fold


@dataclass(frozen=True)
class LocalIntent:
    kind: str
    target: str = ""
    amount: int = 0


@dataclass(frozen=True)
class LocalResult:
    outcome: str
    detail: str = ""


_OPEN = re.compile(r"^(?:abra|abrir|open|launch|abre|abrir)\s+(.+)$", re.I)
_CLICK = re.compile(r"^(?:clique(?:\s+(?:em|no|na))?|clica(?:\s+(?:em|no|na))?|click(?:\s+on)?|"
                    r"haz clic(?:\s+en)?)(?:\s+(?:o botão|o botao|a opção|a opcao|botão|botao|opção|opcao|the button|the))?\s+(.+)$", re.I)
_SCROLL = re.compile(
    r"^(?:(?:role|rola|rolar|scroll|desplaza)\s+(?:para\s+|hacia\s+)?)"
    r"(baixo|down|abajo|cima|up|arriba|esquerda|left|izquierda|direita|right|derecha)"
    r"(?:\s+(?:um pouco|a bit|a little|un poco|([1-6])))?$"
)
_DIRECTION = {"baixo": "down", "down": "down", "abajo": "down", "cima": "up", "up": "up", "arriba": "up",
              "esquerda": "left", "left": "left", "izquierda": "left", "direita": "right", "right": "right", "derecha": "right"}
_KEY_PHRASES = {
    "pagina abaixo": "pagedown", "page down": "pagedown", "pagina abajo": "pagedown",
    "pagina acima": "pageup", "page up": "pageup", "pagina arriba": "pageup",
    "proxima aba": "ctrl+tab", "next tab": "ctrl+tab", "siguiente pestana": "ctrl+tab",
    "aba anterior": "ctrl+shift+tab", "previous tab": "ctrl+shift+tab", "pestana anterior": "ctrl+shift+tab",
    "aumente o zoom": "ctrl+=", "zoom in": "ctrl+=", "diminuir o zoom": "ctrl+-",
    "diminua o zoom": "ctrl+-", "zoom out": "ctrl+-", "reset zoom": "ctrl+0",
    "restaure o zoom": "ctrl+0",
}
_KEYS = frozenset((*_KEY_PHRASES.values(), "up", "down", "left", "right", "home", "end"))
_PRESS = re.compile(r"^(?:pressione|aperte|tecle|press|presiona)\s+(.+)$")
_BUTTONS = frozenset({"ButtonControl", "HyperlinkControl", "TabItemControl", "MenuItemControl", "RadioButtonControl", "CheckBoxControl"})
_SCROLL_SURFACES = frozenset({"DocumentControl", "EditControl", "ListControl", "TreeControl", "DataGridControl", "TableControl"})
_MULTIPART = re.compile(r"[\r\n;]|\b(?:e depois|and then|luego|depois|then)\b", re.I)


def _name(value: str) -> str:
    return value.strip().casefold()


def _target(value: str) -> str:
    value = value.strip()
    if len(value) > 1 and value[0] == value[-1] and value[0] in ('"', "'"):
        return value[1:-1].strip()
    return value


def classify_local(text: str) -> LocalIntent | None:
    if not text or len(text) > 512 or _MULTIPART.search(text):
        return None
    value = text.strip()
    # A URL is matched exactly; trailing punctuation may belong to the URL.
    launch = _OPEN.fullmatch(value)
    if launch:
        raw_target = launch[1]
        # Retain URL spelling and any punctuation in the address. Voice
        # transcripts commonly terminate ordinary application names with ".".
        if "://" not in raw_target:
            raw_target = raw_target.rstrip(" .!?")
        target = _target(raw_target)
        if target and not any(ord(c) < 32 for c in target):
            return LocalIntent("open", target)
        return None
    command = fold(value).strip(" .!?")
    if command in _KEY_PHRASES:
        return LocalIntent("press", _KEY_PHRASES[command])
    press = _PRESS.fullmatch(command)
    if press:
        keys = press[1].replace(" ", "")
        if keys in _KEYS:
            return LocalIntent("press", keys)
    scroll = _SCROLL.fullmatch(command)
    if scroll:
        amount = int(scroll[2]) if scroll[2] else 2 if " " in command and command.endswith(("um pouco", "a bit", "a little", "un poco")) else 3
        return LocalIntent("scroll", _DIRECTION[scroll[1]], amount)
    click = _CLICK.fullmatch(value.rstrip(".!?"))
    if click:
        target = _target(click[1])
        if target and not target.startswith("#"):
            return LocalIntent("click", target)
    return None


def _inside(element, obs: Observation) -> bool:
    l, t, r, b = element.rect
    x, y, w, h = obs.capture
    return element.area > 0 and x <= l < r <= x + w and y <= t < b <= y + h


def _available(element, obs: Observation) -> bool:
    return bool(element.enabled and not element.password and _inside(element, obs))


def _command(intent: LocalIntent, obs: Observation) -> Command | None:
    if intent.kind == "click":
        matches = [el for el in obs.elements if _name(el.name) == _name(intent.target) and _inside(el, obs)]
        if (not obs.elements_complete or len(matches) != 1 or not _available(matches[0], obs)
                or matches[0].role not in _BUTTONS or not matches[0].runtime_id):
            return None
        el = matches[0]
        return Command("click", {"ref": el.id}, f"click #{el.id}")
    focused = [el for el in obs.elements if el.focused]
    if len(focused) == 1 and _available(focused[0], obs):
        if intent.kind == "press":
            return Command("press", {"keys": intent.target}, f"press {intent.target}")
        anchor = focused[0] if focused[0].role in _SCROLL_SURFACES else None
    else:
        anchor = None
    if intent.kind != "scroll" or any(el.password for el in focused):
        return None
    if anchor is None:
        surfaces = [el for el in obs.elements if el.role in _SCROLL_SURFACES and _available(el, obs)]
        if len(surfaces) != 1 or not obs.elements_complete:
            return None
        anchor = surfaces[0]
    x, y = obs.map_to_image(*anchor.center)
    dx = intent.amount * {"left": -1, "right": 1}.get(intent.target, 0)
    dy = intent.amount * {"up": -1, "down": 1}.get(intent.target, 0)
    return Command("scroll", {"x": x, "y": y, "dx": dx, "dy": dy}, f"scroll {x} {y} {dx} {dy}")


def _page(target: str) -> str | None:
    from .core.browser_cdp import _http_url

    parts = target.split()
    if (not parts or not _http_url(parts[-1]) or len(parts) > 2
            or automatic_workspace.browser_request(target) is None):
        return None
    address = urlsplit(parts[-1])
    # A bare host and its root path request the same page. Keep the actual
    # URL in the HTTP(S) path form, never an executable-looking dotted name.
    if not address.path:
        parts[-1] = urlunsplit((address.scheme, address.netloc, "/", address.query, address.fragment))
    return " ".join(parts)


def _catalog_matches(target: str, app_name: str, entries):
    names = {_name(target), _name(app_name)}
    return [selector for selector, window in entries
            if names.intersection({_name(window.title), _name(window.process), _name(window.process).removesuffix(".exe")})]


def local_intent(runtime, mode: Mode, text: str) -> LocalIntent | None:
    if (runtime is None or mode not in (Mode.REVIEW, Mode.AUTO)
            or runtime.config.get("safety.require_visual_verification", False)
            or getattr(runtime, "isolated_input", None)):
        return None
    intent = classify_local(text)
    if intent is None:
        return None
    if intent.kind == "open":
        if (os.name != "nt" or runtime.fake or runtime.isolated
                or runtime.config.get("desktop.workspace")):
            return None
    elif (not runtime.isolated or not getattr(runtime.desktop, "isolated", False)
          or not getattr(runtime.desktop, "bind", None)
          or getattr(runtime.desktop, "transport", None) not in {"messages", "cdp", "blender"}):
        return None
    if not runtime.fake and not getattr(runtime.monitor, "hooked", False):
        return None
    return intent


class LocalActionRun:
    """Owns a single local attempt, with no automatic retry after dispatch."""

    def __init__(self, runtime, mode: Mode, intent: LocalIntent,
                 callback: Callable[[LocalActionRun, LocalResult], None], *, allowed=lambda: True,
                 link_factory=lambda: AgentLink(AgentHub())):
        self.runtime = runtime
        self.desktop = runtime.desktop
        self.isolated = runtime.isolated
        self.mode = mode
        self.intent = intent
        self.callback = callback
        self.allowed = allowed
        self.link_factory = link_factory
        self.stop_event = threading.Event()
        self.started = time.perf_counter()
        self._committed = False
        self.thread: threading.Thread | None = None

    def start(self):
        self.thread = threading.Thread(target=self._worker, name="bemtevi-local-action", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def _check(self):
        rt = self.runtime
        if (self.stop_event.is_set() or not self.allowed() or rt.human_paused.is_set()
                or rt.desktop is not self.desktop or rt.isolated != self.isolated
                or rt.monitor.physical_activity_since(self.started)):
            self.stop_event.set()
            raise TargetUnavailable("Operator interrupted the local command.")

    def _worker(self):
        result = self.run()
        self.callback(self, result)

    def run(self) -> LocalResult:
        rt = self.runtime
        prior = rt.takeover_watch
        def watch():
            return True

        try:
            if rt.active_task() is not None or rt.executor.batch_stop is not None or (prior is not None and prior()):
                return LocalResult("blocked", "busy")
            rt.takeover_watch = watch
            self._check()
            if self.intent.kind == "open":
                return self._launch()
            return self._bound_action()
        except Exception:
            return LocalResult("uncertain" if self._committed else
                               "cancelled" if self.stop_event.is_set() else "blocked")
        finally:
            if rt.takeover_watch is watch:
                rt.takeover_watch = prior

    def _launch(self) -> LocalResult:
        rt, target = self.runtime, self.intent.target
        if rt.fake or rt.isolated or rt.config.get("desktop.workspace"):
            return LocalResult("blocked")
        page = _page(target)
        if page:
            target = page
            app_name = target
            existing = []
        else:
            # Implicit browser names open a default page. Keep that choice in
            # the normal planner instead of inventing a URL locally.
            if automatic_workspace.browser_request(target) is not None:
                return LocalResult("fallback")
            apps = automatic_workspace.installed_apps()
            try:
                app = automatic_workspace.resolve_app(target, apps)
            except TargetUnavailable:
                # Preserve literal application names. Remove one grammatical
                # article only when the catalog has no matching full name.
                bare = re.sub(r"^(?:o|a|the|el|la) +", "", target, count=1, flags=re.I)
                if bare == target or any(_name(app.name) == _name(target) for app in apps):
                    return LocalResult("fallback")
                try:
                    app = automatic_workspace.resolve_app(bare, apps)
                except TargetUnavailable:
                    return LocalResult("fallback")
                target = bare
            app_name = app.name
            existing = automatic_workspace.windows_catalog()
            matches = _catalog_matches(target, app_name, existing)
            if matches:
                return LocalResult("done" if len(matches) == 1 else "blocked", "already_open")
        automatic_workspace.authorize_open(rt.policy, target, self.mode)
        automatic_workspace.authorize_open(rt.policy, app_name, self.mode)
        self._check()
        self._committed = True
        selected = automatic_workspace.launch(rt, target, self.mode)
        self._check()
        if selected:
            return LocalResult("done", "opened")
        # The registered-app route confirms ShellExecute only. Look for one
        # newly visible exact match; never re-launch to make the effect appear.
        before = {selector for selector, _ in existing}
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            self._check()
            fresh = [(key, win) for key, win in automatic_workspace.windows_catalog() if key not in before]
            if len(_catalog_matches(target, app_name, fresh)) == 1:
                return LocalResult("done", "opened")
            self.stop_event.wait(0.1)
        return LocalResult("uncertain", "launch_requested")

    def _read(self, *, private=True, include_image=True, include_elements=True):
        return self.runtime.observe(task_active=False, private=private, include_image=include_image,
                                    include_elements=include_elements)

    def _bound_action(self) -> LocalResult:
        rt, intent = self.runtime, self.intent
        desk = rt.desktop
        if (not rt.isolated or not getattr(desk, "isolated", False)
                or not getattr(desk, "bind", None) or getattr(desk, "transport", None) not in {"messages", "cdp", "blender"}):
            return LocalResult("blocked")
        link = self.link_factory()
        try:
            link.connect("bemtevi")
            obs = link.observe(desk, self._read, private=True, include_image=True)
            self._check()
            if not obs.pinned or not obs.foreground or not obs.image:
                return LocalResult("blocked")
            command = _command(intent, obs)
            if command is None:
                return LocalResult("fallback")
            if not self._allowed_action(command, obs):
                return LocalResult("blocked", "policy")
            # Acquire exactly the window generation from the first observation.
            with link.reserve(self.stop_event, 1) as lease:
                self._check()
                live = self._read()
                link.check_target(lease, live)
                if (desk is not rt.desktop or document_context(obs) != document_context(live)
                        or obs.capture != live.capture or obs.image_size != live.image_size):
                    return LocalResult("blocked")
                current = _command(intent, live)
                if not self._same_action(command, current, obs, live):
                    return LocalResult("blocked")
                if not self._allowed_action(current, live):
                    return LocalResult("blocked", "policy")
                return self._dispatch(link, lease, desk, current, live)
        finally:
            link.close()

    @staticmethod
    def _same_action(previous, live_command, before, live):
        if live_command is None or previous.kind != live_command.kind:
            return False
        if previous.kind == "click":
            return same_target(before.element(previous.args["ref"]), live.element(live_command.args["ref"]))
        if previous.kind == "press":
            prev_focus = next((el for el in before.elements if el.focused), None)
            live_focus = next((el for el in live.elements if el.focused), None)
            return bool(prev_focus and live_focus and same_target(prev_focus, live_focus))
        if previous.args != live_command.args:
            return False
        old_element = before.element_at(previous.args["x"], previous.args["y"])
        new_element = live.element_at(live_command.args["x"], live_command.args["y"])
        return bool(old_element and new_element and same_target(old_element, new_element))

    def _allowed_action(self, command, obs):
        rt = self.runtime
        # Review policy identifies operations requiring confirmation even when
        # the selected mode would auto-approve the same risky click.
        return (rt.policy.evaluate(command, rt.executor.context(obs, Mode.REVIEW)).verdict == Verdict.ALLOW
                and rt.policy.evaluate(command, rt.executor.context(obs, self.mode)).verdict == Verdict.ALLOW)

    def _dispatch(self, link, lease, desk, command, obs):
        from contextlib import nullcontext

        rt = self.runtime
        feedback = ActionFeedback()
        before = feedback.snapshot(obs)
        target = feedback.target(command, obs)
        watcher = (WindowWatch(desk, obs, [command], self.stop_event,
                               human_activity=lambda: rt.monitor.physical_activity_since(self.started))
                   if can_watch(desk) and command.kind in ("press", "click") else nullcontext())
        rt.executor.batch_stop = self.stop_event
        try:
            with watcher as watch:
                if watch is not None:
                    watch.check(command, obs)
                self._check()
                link.verify(lease, obs)
                self._check()
                self._committed = True
                decision, result = rt.executor.execute(command, obs, self.mode, allow_confirm=False, background=True)
                lease.progress(command.kind)
                self._check()
                if decision.verdict != Verdict.ALLOW or not result.ok or result.denied or result.dry_run:
                    return LocalResult("uncertain")
                if watch is not None:
                    watch.finish()
            after = self._read()
            link.check_target(lease, after)
            self._check()
            receipt = feedback.finish([target] if target is not None else [], before, after)
            verified = receipt.get("effect") in {
                "semantic_change_observed", "control_metadata_changed", "local_visual_change_observed",
                "interactive_structure_change_observed",
            }
            lease.failed = not verified
            return LocalResult("done" if verified else "uncertain", "input_delivered")
        finally:
            if rt.executor.batch_stop is self.stop_event:
                rt.executor.batch_stop = None
