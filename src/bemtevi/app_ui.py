"""Self-contained bemtevi MCP App served by the stdio integration."""

from __future__ import annotations

from . import __version__

APP_URI = "ui://bemtevi/app.html"

BEMTEVI_APP_HTML = r"""<!doctype html>
<html lang="en-US">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>bemtevi · Floating bar</title>
<style>
:root {
  color-scheme:dark light;
  --bg:#1c1f24; --panel:#252930; --edge:#373d46; --ink:#f2f4f6; --muted:#aeb7c3;
  --honey:#ffbf36; --accent:#ffbf36; --mint:#7ed9b1; --warn:#ff898f; --focus:#b6d3ff;
  --hover:#30353e;
}
@media (prefers-color-scheme:light) {
  :root:not([data-theme="dark"]) {
    color-scheme:light; --bg:#fff; --panel:#f2f3f5; --edge:#ccd1d9;
    --ink:#1b222c; --muted:#556171; --mint:#126345; --warn:#a5233b;
    --accent:#8a5409; --focus:#1d4ed8; --hover:#e8ebef;
  }
}
:root[data-theme="light"] {
  color-scheme:light; --bg:#fff; --panel:#f2f3f5; --edge:#ccd1d9;
  --ink:#1b222c; --muted:#556171; --mint:#126345; --warn:#a5233b;
  --accent:#8a5409; --focus:#1d4ed8; --hover:#e8ebef;
}
:root[data-theme="dark"] { color-scheme:dark }
* { box-sizing:border-box }
[hidden] { display:none !important }
body { margin:0; color:var(--ink); font:14px/1.45 "Segoe UI Variable", "Segoe UI", system-ui, sans-serif }
main { --pad:20px; max-width:560px; margin:auto; padding:var(--pad); border:1px solid var(--edge);
  background:var(--bg); border-radius:16px; overflow-wrap:anywhere }
header, .identity, .connection, button, .row, dl, dt, dl div, #link { display:flex; align-items:center }
header, .row { justify-content:space-between; flex-wrap:wrap; gap:12px }
.identity { gap:9px }
.orb { width:30px; height:30px; border-radius:50%; background:var(--honey) }
h1 { font-size:18px; letter-spacing:-.4px; margin:0; font-weight:650 }
.connection, #link { gap:6px; font-size:12px; color:var(--muted); font-weight:500 }
#link::before { content:""; background:var(--muted); border-radius:50%; width:7px; height:7px }
#link[data-tone="ok"]::before { background:var(--mint) }
#link[data-tone="error"]::before { background:var(--warn) }
svg { width:17px; height:17px; stroke:currentColor; stroke-width:1.7; fill:none;
  stroke-linecap:round; stroke-linejoin:round; flex:none }
.orb svg { width:100%; height:100%; fill:#16171c; stroke:none }
button { justify-content:center; gap:8px; font:inherit; font-weight:600; min-height:38px;
  border:1px solid var(--edge); border-radius:8px; padding:8px 12px;
  background:var(--bg); color:inherit; cursor:pointer;
  transition:background-color .12s, border-color .12s, color .12s }
button:hover:enabled { background:var(--hover); border-color:var(--muted) }
button:active:enabled { background:var(--edge) }
button:focus-visible { outline:2px solid var(--focus); outline-offset:3px }
button:disabled { opacity:.55; cursor:default }
button[aria-busy="true"] { opacity:.82; cursor:progress }
#refresh { width:34px; min-height:34px; padding:0; border-color:transparent; color:var(--muted) }
#refresh svg { width:18px; height:18px }
.primary { background:var(--honey); color:#241b0d; border-color:transparent }
.primary:hover:enabled { background:#ffd06e; border-color:transparent }
.primary:active:enabled { background:#e9ab2b }
.well { background:var(--panel); border-radius:10px; padding:12px }
.destination { margin-top:18px; padding:16px }
.destination .identity { flex:1; min-width:min(148px,100%); gap:10px }
.destination .identity svg { width:22px; height:22px; color:var(--muted) }
small, dt, time, p, h2 { color:var(--muted); font-size:12px; margin:0 }
small { display:block; margin-bottom:2px }
strong { display:block; font-size:15px; font-weight:600 }
dl { margin:0 0 18px; padding:13px 4px 0; gap:16px }
dl div { flex:1; gap:8px; flex-wrap:wrap }
dl div+div { padding-left:12px; border-left:1px solid var(--edge) }
dt { gap:6px }
dd { margin:0; font-weight:600 }
.section { padding:16px 0 9px; border-top:1px solid var(--edge) }
h2 { font-weight:600; font-size:13px; color:var(--ink) }
time { font-variant-numeric:tabular-nums; font-size:11px }
#actions { background:transparent; padding:2px 0 0 }
.summary { flex:1; min-width:min(125px,100%); padding-left:16px; position:relative }
.summary strong { font-size:14px }
#activity::before { content:""; position:absolute; left:0; top:6px; width:8px; height:8px;
  background:var(--muted); border-radius:50% }
#activity[data-tone="ok"]::before { background:var(--mint) }
#activity[data-tone="working"]::before { background:var(--accent) }
#activity[data-tone="error"]::before { background:var(--warn) }
#hint { margin-top:3px }
#stop { color:var(--warn); border-color:var(--warn) }
#stop svg { color:var(--warn) }
#stop:hover:enabled { background:var(--panel) }
#notice { margin:10px 0 0 }
#notice[data-tone="error"] { color:var(--warn) }
#question { font-size:14px; color:var(--ink); margin-bottom:12px }
#confirm .row { justify-content:flex-end }
@keyframes spin { to { transform:rotate(360deg) } }
@keyframes pulse { 50% { opacity:.35 } }
@media (prefers-reduced-motion:no-preference) {
  #refresh[aria-busy=true] svg { animation:spin .9s linear infinite }
  button:not(#refresh)[aria-busy=true] svg { animation:pulse .8s ease-in-out infinite }
}
@media (prefers-reduced-motion:reduce) { button { transition:none } }
@media (max-width:420px) {
  main { --pad:14px }
  dl { gap:10px; padding:12px 2px 0 }
  dl div { display:block }
  dl div+div { padding-left:12px }
  dd { margin-top:3px }
  .destination { padding:12px }
  .destination .identity svg { width:20px; height:20px }
  .destination .identity { gap:8px }
  .connection { gap:6px }
  .well button { padding:8px 10px }
}
@media (max-width:355px) {
  .destination .identity, .destination button { flex:1 1 100% }
  #actions .summary { min-width:100% }
  #actions button { width:100% }
}
@media (max-width:285px) { .connection { width:100%; justify-content:space-between } }
</style>
</head>
<body>
<main aria-label="bemtevi" aria-busy="true">
  <header>
    <div class="identity">
      <span class="orb" aria-hidden="true">
        <!-- Same 100-unit drawing as bar_ui.app_icon. -->
        <svg viewBox="0 0 100 100">
          <circle cx="50" cy="50" r="48" fill="none" stroke="#101A29" stroke-width="5"/>
          <path d="M13 71 34 57 26 52 42 51 53 41 65 36 76 44 89 48 75 51 66 60 57 66 48 69 36 69 21 79 27 68Z"/>
          <circle cx="64" cy="45" r="12"/>
          <path d="M36 60 18 27 34 32 47 39 56 48 59 53 53 60 45 62Z"/>
          <path fill="#FFFDF3" d="M46 51 57 41 64 38 71 39 74 42 65 42 57 45Z"/>
          <circle fill="#FFFDF3" cx="67" cy="46" r="1.9"/>
          <path fill="#FFF4D7" d="M39 63 54 60 62 55 66 52 74 51 67 58 58 63 48 65Z"/>
        </svg>
      </span>
      <h1>bemtevi</h1>
    </div>
    <div class="connection">
      <span id="link" role="status">Connecting…</span>
      <button id="refresh" aria-label="Refresh status" title="Refresh status" disabled>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10a8 8 0 1 0-1 6M20 4v6h-6"/></svg>
      </button>
    </div>
  </header>
  <div class="row well destination">
    <div class="identity">
      <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8m-4-4v4"/></svg>
      <div><small>Target</small><strong id="target">Checking…</strong></div>
    </div>
    <button id="open" class="primary" title="Open Bemtevi bar" disabled>
      <span id="openLabel">Open bar</span>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 18 18 6M7 6h11v11"/></svg>
    </button>
    <button id="retry" class="primary" hidden>Reconnect</button>
  </div>
  <dl>
    <div><dt><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l8 3v6q0 5-8 9-8-4-8-9V6zM9 12l2 2 4-5"/></svg>Mode</dt>
      <dd id="mode">—</dd></div>
    <div><dt><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="3"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3M10 10h4v4h-4z"/></svg>Engine</dt>
      <dd id="engine">—</dd></div>
  </dl>
  <div class="row section"><h2>Activity</h2><time id="updated" hidden></time></div>
  <div class="row well" id="actions">
    <div class="summary" role="status">
      <strong id="activity">Checking…</strong>
      <p id="hint" hidden></p>
    </div>
    <button id="new" title="Clear the session and open the bar" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M12 5v14"/></svg>New task</button>
    <button id="stop" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor"/></svg>Stop task</button>
  </div>
  <section class="well" id="confirm" aria-labelledby="question" hidden>
    <p id="question">Clear the conversation and open the panel for a new task?</p>
    <div class="row"><button id="cancel">Cancel</button><button class="primary" id="continue">Clear and open</button></div>
  </section>
  <p id="notice" role="status" hidden></p>
</main>
<script>
(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  const panel = document.querySelector("main");
  const host = window.parent;
  const engines = new Map([["hermes","Hermes"],["dive","Dive"],["opencode","OpenCode"],
                           ["codex","Codex"],["claude-code","Claude Code"],["live","Live"]]);
  const modes = new Map([["auto","Automatic"],["review","Review"],["guide","Guide"],["dry-run","Dry run"]]);
  const targets = new Map([["desktop","Desktop"],["secondary","Second screen"],["window","Bound window"]]);
  // Only display known states. Never render arbitrary fields or user messages from the host.
  const active = new Map([
    ["running","Running"],["paused","Paused"],["confirming","Awaiting confirmation"],
    ["listening","Listening"],["transcribing","Transcribing"],["stopping","Stopping…"]
  ]);
  const inactive = new Map([["failed","Task failed"],["done","Task completed"]]);
  const controls = ["refresh", "open", "new", "stop", "retry"].map(byId);
  let origin, pending, followUp, sequence = 0, connected = false, busy = false, running, lastHeight;
  // The immediate parent may be an opaque sandbox. Only the initialize reply can pin its origin.
  function send(message) {
    host.postMessage({ jsonrpc:"2.0", ...message }, origin && origin !== "null" ? origin : "*");
  }
  function request(method, params, timeout = 14000) {
    return new Promise((resolve, reject) => {
      if (pending || host === window) return reject();
      const id = ++sequence;
      const timer = setTimeout(() => { pending = undefined; reject(); }, timeout);
      pending = { id, resolve, reject, timer };
      try { send({ id, method, params }); }
      catch { clearTimeout(timer); pending = undefined; reject(); }
    });
  }
  function theme(context) {
    if (["light","dark"].includes(context?.theme)) document.documentElement.dataset.theme = context.theme;
    else if (context?.theme === "system") delete document.documentElement.dataset.theme;
  }
  window.addEventListener("message", event => {
    if (event.source !== host || host === window || (origin !== undefined && event.origin !== origin)) return;
    const message = event.data;
    if (!message || message.jsonrpc !== "2.0") return;
    if (message.method !== undefined) {
      if (connected && message.method === "ui/notifications/host-context-changed") theme(message.params);
      if (connected && message.method === "ui/resource-teardown" && message.id != null) {
        if (pending) { clearTimeout(pending.timer); pending = undefined; }
        connected = false;
        clearTimeout(followUp);
        panel.inert = true;
        controls.forEach(button => { button.disabled = true; });
        send({ id:message.id, result:{} });
      }
      return;
    }
    if (!pending || message.id !== pending.id) return;
    const call = pending;
    pending = undefined;
    clearTimeout(call.timer);
    if (message.error || !message.result || typeof message.result !== "object") return call.reject();
    if (origin === undefined) origin = event.origin;
    call.resolve(message.result);
  });
  function resize() {
    const height = Math.ceil(panel.getBoundingClientRect().height);
    if (!connected || height === lastHeight) return;
    lastHeight = height;
    send({ method:"ui/notifications/size-changed", params:{height} });
  }
  if (window.ResizeObserver) new ResizeObserver(resize).observe(panel);
  function text(id, value, tone="") {
    const node = byId(id);
    node.textContent = value;
    node.dataset.tone = tone;
    node.hidden = !value;
  }
  function render() {
    panel.setAttribute("aria-busy",String(busy));
    controls.forEach(button => { button.disabled = busy; });
    byId("open").hidden = !connected;
    byId("new").hidden = !connected || running !== false;
    byId("stop").hidden = !connected || running !== true;
    byId("retry").hidden = connected;
    byId("refresh").hidden = !connected;
  }
  function snapshot(data) {
    running = data?.ok && typeof data.busy === "boolean" ? data.busy : undefined;
    const phase = data?.phase;
    const label = !data ? "Status unavailable" : !data.ok ? "No response" :
      running === true ? active.get(phase) || "Working" :
      running === false ? inactive.get(phase) || "Available" : "Unknown status";
    const tone = !data?.ok || (running === false && phase === "failed") ? "error" :
      running === true ? "working" : running === false ? "ok" : "";
    text("activity",label,tone);
    text("hint",running === true && phase === "confirming" ? "Review the action in the bar." :
      running === true && phase === "paused" ? "Resume from the bar." :
      running === false && phase === "failed" ? "Check details in the bar." : "");
    text("target",data?.ok ? targets.get(data.target) || "Unknown" : "Unavailable");
    text("updated",data?.ok ? "Checked at " + new Date().toLocaleTimeString("en-US") : "");
    text("mode", data?.ok && modes.get(data.mode) || "—");
    text("engine", data?.ok && engines.get(data.engine) || "—");
    text("openLabel",data?.ok ? "Open panel" : "Open bar");
    byId("open").title = data?.ok ? "Focus Bemtevi bar" : "Open Bemtevi bar";
  }
  async function popup(args) {
    const result = await request("tools/call", { name:"bemtevi_popup", arguments:args });
    if (result.isError) throw new Error();
    const structured = result.structuredContent;
    const value = typeof structured?.ok === "boolean" ? structured :
      JSON.parse(structured?.result ?? result.content?.find(c => c.type === "text")?.text);
    if (typeof value?.ok !== "boolean") throw new Error();
    return value;
  }
  async function connect() {
    text("link","Connecting…");
    const result = await request("ui/initialize", {
      appInfo:{ name:"bemtevi", version:"__VERSION__" },
      appCapabilities:{}, protocolVersion:"2026-01-26"
    }, 5000);
    if (typeof result.protocolVersion !== "string") throw new Error();
    theme(result.hostContext);
    send({ method:"ui/notifications/initialized", params:{} });
    connected = true;
    lastHeight = undefined;
    text("link","Connected","ok");
    resize();
  }
  async function perform(action) {
    if (busy) return;
    clearTimeout(followUp);
    const focus = document.activeElement.id;
    busy = true;
    const pendingControl = byId(({ show:"open", new:"new", stop:"stop", status:connected ? "refresh" : "retry" })[action]);
    pendingControl?.setAttribute("aria-busy","true");
    render();
    text("notice", "");
    try {
      if (!connected) await connect();
      let note = "", failed = false;
      if (action === "show") {
        failed = !(await popup({ action: "show" })).ok;
        note = failed ? "Could not open the bar. Try again." : "Open requested.";
      } else if (action === "new") {
        const reply = await popup({action:"new"});
        if (!reply.ok) {
          failed = true;
          note = "Could not start a conversation. Check the bar.";
        } else if (!(await popup({action:"show"})).ok) {
          failed = true;
          note = "New conversation requested. Open the bar to continue.";
        } else note = "New conversation requested.";
      } else if (action === "stop") {
        failed = !(await popup({action:"stop"})).ok;
        note = failed ? "Could not stop. Check the task in the bar." : "Stop requested.";
      }
      const data = await popup({action:"status"});
      snapshot(data);
      if (!failed && action === "stop" && running === true) {
        followUp = setTimeout(() => perform("status"), 1200);
      }
      if (!data.ok && !failed) note = "Bar unavailable. Open it or refresh the status.";
      text("notice",note,failed ? "error" : "");
    } catch {
      connected = false;
      snapshot(null);
      text("link","Disconnected","error");
      text("notice",host === window ? "Open this panel in a client that supports MCP Apps." :
        action === "status" ? "Could not read the bar status. Reconnect to refresh." :
        "Action unconfirmed. Reconnect to check its status.","error");
    } finally {
      busy = false;
      pendingControl?.removeAttribute("aria-busy");
      render();
      if (focus && document.activeElement === document.body) {
        const previous = byId(focus);
        (previous && previous.offsetWidth ? previous : byId(connected ? "open" : "retry")).focus();
      }
    }
  }
  function confirmNew(show) {
    byId("confirm").hidden = !show;
    byId("actions").hidden = show;
    byId("open").disabled = byId("refresh").disabled = show;
    text("notice","");
    byId(show ? "cancel" : "new").focus();
  }
  byId("new").onclick = () => confirmNew(true);
  byId("cancel").onclick = () => confirmNew(false);
  byId("continue").onclick = () => { confirmNew(false); perform("new"); };
  document.addEventListener("keydown", event => {
    if (connected && event.key === "Escape" && !byId("confirm").hidden) confirmNew(false);
  });
  byId("open").onclick = () => perform("show");
  byId("stop").onclick = () => perform("stop");
  byId("retry").onclick = byId("refresh").onclick = () => perform("status");
  perform("status");
})();
</script>
</body>
</html>
""".replace("__VERSION__", __version__)

__all__ = ["APP_URI", "BEMTEVI_APP_HTML"]
