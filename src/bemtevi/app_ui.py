"""Self-contained bemtevi MCP App served by the stdio integration."""

from __future__ import annotations

from . import __version__

APP_URI = "ui://bemtevi/app.html"

BEMTEVI_APP_HTML = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>bemtevi · Barra flutuante</title>
<style>
:root {
  color-scheme:dark light;
  --bg:#0D1119; --panel:#141B27; --edge:#2B3545; --ink:#F2F5FA; --muted:#A9B5C9;
  --honey:#FFBF36; --mint:#6DE7BC; --warn:#FF989D; --focus:#8DBFFF; --hover:#212D40;
}
@media (prefers-color-scheme:light) {
  :root:not([data-theme="dark"]) { color-scheme:light }
}
:root[data-theme="light"] { color-scheme:light }
:root[data-theme="dark"] { color-scheme:dark }
@supports (color:light-dark(white,black)) {
  :root {
    --bg:light-dark(#FFFFFF,#0D1119); --panel:light-dark(#F3F6FA,#141B27);
    --edge:light-dark(#D9E1EC,#2B3545); --ink:light-dark(#142137,#F2F5FA);
    --muted:light-dark(#516179,#A9B5C9); --mint:light-dark(#07694D,#6DE7BC);
    --warn:light-dark(#A92335,#FF989D); --focus:light-dark(#1453AD,#8DBFFF);
    --hover:light-dark(#E5ECF6,#212D40)
  }
}
* { box-sizing:border-box }
[hidden] { display:none !important }
body { margin:0; color:var(--ink); font:14px/1.42 "Segoe UI Variable", "Segoe UI", system-ui, sans-serif }
main { max-width:620px; margin:auto; padding:20px; border:1px solid var(--edge);
  background:var(--bg); border-radius:20px; overflow-wrap:anywhere }
header, .identity, .connection, button, dt, dd { display:flex; align-items:center }
header { justify-content:space-between; flex-wrap:wrap; gap:12px }
.identity { gap:13px }
.orb { width:46px; height:46px; display:grid; place-items:center; flex:none;
  background:radial-gradient(circle at 34% 19%,#FFF7B9,#FFD164 32%,var(--honey) 58%,#EE8C16 92%);
  border-radius:50%; box-shadow:inset 0 1px 2px #FFFAC8, inset 0 -2px 3px #A94A0030,
  0 0 0 4px #FFBF3610,0 1px 22px #FFB82930 }
h1 { font-size:23px; letter-spacing:-.9px; line-height:1.12; margin:0; font-weight:720 }
small,dt { color:var(--muted); font-size:13px }
.connection { gap:9px; font-size:13px; color:var(--muted) }
#link { display:flex; align-items:center; gap:7px }
#link::before { content:""; background:currentColor; border-radius:50%; width:7px; height:7px }
[data-tone="ok"] { color:var(--mint) }
[data-tone="error"] { color:var(--warn) }
dl { display:grid; grid-template-columns:1.25fr 1fr 1fr; margin:18px 0 14px;
  background:var(--panel); padding:14px 0; border-radius:13px; border:1px solid var(--edge) }
dl div { padding:0 15px }
dl div+div { border-left:1px solid var(--edge) }
dt { gap:7px }
dd { margin:4px 0 0; font-weight:600; font-size:15px }
svg { width:18px; height:18px; stroke:currentColor; stroke-width:1.7; fill:none;
  stroke-linecap:round; stroke-linejoin:round; flex:none }
.orb svg { width:100%; height:100%; fill:#101A29; stroke:none }
dt svg { width:16px; height:16px }
.actions { display:flex; gap:10px }
button { justify-content:center; gap:8px; font:inherit; font-weight:600; min-height:44px;
  border:1px solid var(--edge); border-radius:11px; padding:9px 12px;
  background:var(--panel); color:inherit; cursor:pointer; transition:background .14s, transform .14s }
.actions button { flex:1 }
button:hover:enabled { background:var(--hover) }
button:active:enabled { transform:scale(.985) }
button:focus-visible { outline:3px solid var(--focus); outline-offset:3px }
button:disabled { opacity:.5; cursor:default }
#refresh { min-height:36px; width:36px; padding:0; border-color:transparent; background:transparent }
#refresh:hover:enabled { background:var(--panel) }
.primary { background:var(--honey); color:#261A06; border-color:#FFCA5C }
.primary:hover:enabled { background:#FFCF66 }
#stop { color:var(--warn); background:color-mix(in srgb,var(--warn) 9%,var(--bg)); border-color:color-mix(in srgb,var(--warn) 35%,var(--bg)) }
#stop:hover:enabled { background:color-mix(in srgb,var(--warn) 16%,var(--bg)) }
p { margin:0 0 12px }
#notice { margin:12px 0 0; font-size:13px; color:var(--muted) }
#notice[data-tone="error"] { color:var(--warn) }
#confirm { padding:4px 0 0 }
@keyframes spin { to { transform:rotate(360deg) } }
@media (prefers-reduced-motion:no-preference) {
  main[aria-busy=true] #refresh svg { animation:spin 1.1s linear infinite }
}
@media (prefers-reduced-motion:reduce) { button { transition:none } button:active:enabled { transform:none } }
@media (max-width:440px) {
  main { padding:15px }
  dl { display:block; padding:4px 14px; margin-top:14px }
  dl div { display:flex; align-items:center; justify-content:space-between; padding:9px 0; gap:10px }
  dl div+div { border:0; border-top:1px solid var(--edge) }
  dd { margin:0; font-size:14px }
  .orb { width:39px; height:39px }
  h1 { font-size:21px }
  .connection { gap:3px }
  .identity { gap:10px }
}
@media (max-width:365px) { .actions { flex-direction:column; gap:8px } }
@media (max-width:318px) { .connection { width:100%; justify-content:space-between } }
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
      <div><h1>bemtevi</h1><small>Barra flutuante</small></div>
    </div>
    <div class="connection">
      <span id="link" role="status">Conectando…</span>
      <button id="refresh" aria-label="Atualizar estado" title="Atualizar estado" disabled>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10a8 8 0 1 0-1 6M20 4v6h-6"/></svg>
      </button>
    </div>
  </header>
  <dl>
    <div><dt><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12h5l3-8 4 16 3-8h5"/></svg>Atividade</dt>
      <dd id="activity">Consultando…</dd></div>
    <div><dt><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l8 3v6q0 5-8 9-8-4-8-9V6zM9 12l2 2 4-5"/></svg>Modo</dt>
      <dd id="mode">—</dd></div>
    <div><dt><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="3"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3M10 10h4v4h-4z"/></svg>Motor</dt>
      <dd id="engine">—</dd></div>
  </dl>
  <div class="actions" id="actions">
    <button id="open" class="primary" title="Abrir barra do bemtevi" disabled>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13 5H6a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-7M10 14L21 3m-7 0h7v7"/></svg>
      <span id="openLabel">Abrir barra</span>
    </button>
    <button id="new" disabled><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 13v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h6M9 15l1-4 9-9 3 3-9 9z"/></svg>Nova conversa</button>
    <button id="stop" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor"/></svg>Parar tarefa</button>
    <button id="retry" class="primary" hidden>Reconectar</button>
  </div>
  <section id="confirm" aria-labelledby="question" hidden>
    <p id="question">A nova conversa limpa as mensagens da barra atual. Continuar?</p>
    <div class="actions"><button id="cancel">Cancelar</button><button class="primary" id="continue">Iniciar conversa</button></div>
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
  const modes = new Map([["auto","Automático"],["review","Revisão"],["guide","Guia"],["dry-run","Simulação"]]);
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
    text("activity", !data ? "—" : !data.ok ? "Sem resposta" :
      running === true ? "Em tarefa" : running === false ? "Disponível" : "—");
    text("mode", data?.ok && modes.get(data.mode) || "—");
    text("engine", data?.ok && engines.get(data.engine) || "—");
    text("openLabel",data?.ok ? "Focar barra" : "Abrir barra");
    byId("open").title = data?.ok ? "Focar barra do bemtevi" : "Abrir barra do bemtevi";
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
    text("link","Conectando…");
    const result = await request("ui/initialize", {
      appInfo:{ name:"bemtevi", version:"__VERSION__" },
      appCapabilities:{}, protocolVersion:"2026-01-26"
    }, 5000);
    if (typeof result.protocolVersion !== "string") throw new Error();
    theme(result.hostContext);
    send({ method:"ui/notifications/initialized", params:{} });
    connected = true;
    lastHeight = undefined;
    text("link","Conectado","ok");
    resize();
  }
  async function perform(action) {
    if (busy) return;
    clearTimeout(followUp);
    const focus = document.activeElement.id;
    busy = true;
    render();
    text("notice", "");
    try {
      if (!connected) await connect();
      let note = "", failed = false;
      if (action === "show") {
        failed = !(await popup({ action: "show" })).ok;
        note = failed ? "Não foi possível abrir a barra. Tente novamente." : "Abertura solicitada.";
      } else if (action === "new") {
        const reply = await popup({action:"new"});
        if (!reply.ok) {
          failed = true;
          note = "Não foi possível iniciar a conversa. Confira a barra.";
        } else if (!(await popup({action:"show"})).ok) {
          failed = true;
          note = "Nova conversa solicitada. Abra a barra para continuar.";
        } else note = "Nova conversa solicitada.";
      } else if (action === "stop") {
        failed = !(await popup({action:"stop"})).ok;
        note = failed ? "Não foi possível parar. Confira a tarefa na barra." : "Parada solicitada.";
      }
      const data = await popup({action:"status"});
      snapshot(data);
      if (!failed && action === "stop" && running === true) {
        followUp = setTimeout(() => perform("status"), 1200);
      }
      if (!data.ok && !failed) note = "Não detectei a barra. Abra para começar ou atualize o estado.";
      text("notice",note,failed ? "error" : "");
    } catch {
      connected = false;
      snapshot(null);
      text("link","Sem conexão","error");
      text("notice",host === window ? "Abra este painel em um aplicativo compatível com MCP Apps." :
        action === "status" ? "Não foi possível consultar a barra. Reconecte para atualizar." :
        "A ação ficou sem confirmação. Reconecte para conferir o estado.","error");
    } finally {
      busy = false;
      render();
      if (focus) {
        const previous = byId(focus);
        (previous && previous.offsetWidth ? previous : byId(connected ? "open" : "retry")).focus();
      }
    }
  }
  function confirmNew(show) {
    byId("confirm").hidden = !show;
    byId("actions").hidden = show;
    byId("refresh").disabled = show;
    text("notice","");
    byId(show ? "cancel" : "new").focus();
  }
  byId("new").onclick = () => confirmNew(true);
  byId("cancel").onclick = () => confirmNew(false);
  byId("continue").onclick = () => { confirmNew(false); perform("new"); };
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !byId("confirm").hidden) confirmNew(false);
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
