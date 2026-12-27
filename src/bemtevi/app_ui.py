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
  --bg:#1D2027; --panel:#14171E; --edge:#383B45; --ink:#F4F5F9; --muted:#ADB1C0;
  --honey:#FFC245; --accent:#FFC245; --mint:#70DBB4; --warn:#FF8599; --focus:#8DBFFF;
  --hover:#30333C;
}
@media (prefers-color-scheme:light) {
  :root:not([data-theme="dark"]) { color-scheme:light }
}
:root[data-theme="light"] { color-scheme:light }
:root[data-theme="dark"] { color-scheme:dark }
@supports (color:light-dark(white,black)) {
  :root {
    --bg:light-dark(#FFFFFF,#1D2027); --panel:light-dark(#F3F4F7,#14171E);
    --edge:light-dark(#DADDE4,#383B45); --ink:light-dark(#1B1D24,#F4F5F9);
    --muted:light-dark(#585F6D,#ADB1C0); --mint:light-dark(#087353,#70DBB4);
    --warn:light-dark(#B21D3D,#FF8599); --focus:light-dark(#1453AD,#8DBFFF);
    --hover:light-dark(#E6E8ED,#30333C); --accent:light-dark(#955700,#FFC245)
  }
}
* { box-sizing:border-box }
[hidden] { display:none !important }
body { margin:0; color:var(--ink); font:14px/1.4 "Segoe UI Variable", "Segoe UI", system-ui, sans-serif }
main { --pad:16px; max-width:560px; margin:auto; padding:var(--pad); border:1px solid var(--edge);
  background:var(--bg); border-radius:16px; overflow-wrap:anywhere }
header, .identity, .connection, button, .row, dl, dt, dl div, #link { display:flex; align-items:center }
header, .row { justify-content:space-between; flex-wrap:wrap; gap:10px }
.identity { gap:9px }
.orb { width:30px; height:30px; border-radius:50%; background:var(--honey) }
h1 { font-size:19px; letter-spacing:-.55px; margin:0; font-weight:700 }
.connection, #link { gap:7px; font-size:13px; color:var(--muted); font-weight:600 }
#link::before { content:""; background:var(--muted); border-radius:50%; width:8px; height:8px }
#link[data-tone="ok"]::before { background:var(--mint) }
#link[data-tone="error"]::before { background:var(--warn) }
svg { width:17px; height:17px; stroke:currentColor; stroke-width:1.8; fill:none;
  stroke-linecap:round; stroke-linejoin:round; flex:none }
.orb svg { width:100%; height:100%; fill:#16171C; stroke:none }
button { justify-content:center; gap:7px; font:inherit; font-weight:600; min-height:36px;
  border:1px solid var(--edge); border-radius:9px; padding:7px 12px;
  background:var(--bg); color:inherit; cursor:pointer; transition:background .14s, transform .14s }
button:hover:enabled { background:var(--hover) }
button:active:enabled { transform:scale(.985) }
button:focus-visible { outline:3px solid var(--focus); outline-offset:2px }
button:disabled { opacity:.5; cursor:default }
#refresh { width:36px; padding:0; border-color:transparent; color:var(--muted) }
#refresh svg { width:20px; height:20px }
.primary { background:var(--honey); color:#251900; border-color:transparent }
.primary:hover:enabled { background:#FFD273 }
.well { background:var(--panel); border-radius:11px; padding:12px }
.destination { margin-top:12px; border:1px solid var(--edge) }
.destination .identity { flex:1; min-width:min(148px,100%); gap:12px }
.destination .identity svg { width:23px; height:23px; color:var(--muted) }
small, dt, time, p, h2 { color:var(--muted); font-size:13px; margin:0 }
strong { display:block; font-size:15px; font-weight:600 }
dl { background:var(--panel); border-radius:10px; margin:10px 0 15px; padding:10px 13px; gap:14px }
dl div { flex:1; gap:8px; flex-wrap:wrap }
dl div+div { border-left:1px solid var(--edge); padding-left:16px }
dt { gap:6px }
dd { margin:0; font-weight:600 }
.section { margin:0 calc(-1 * var(--pad)); padding:13px var(--pad) 9px; border-top:1px solid var(--edge) }
h2 { font-weight:600 }
time { font-variant-numeric:tabular-nums; font-size:12px }
.summary { flex:1; min-width:min(125px,100%); padding-left:23px; position:relative }
#activity::before { content:""; position:absolute; left:0; top:5px; width:9px; height:9px;
  border:2px solid var(--muted); border-radius:50% }
#activity[data-tone="ok"]::before { border-color:var(--mint) }
#activity[data-tone="working"]::before { border-color:var(--accent) }
#activity[data-tone="error"]::before { border-color:var(--warn) }
#hint { margin-top:3px }
#stop { border-radius:20px; color:var(--ink) }
#stop svg { color:var(--warn) }
#stop:hover:enabled { border-color:var(--warn) }
#notice { margin:12px 0 0 }
#notice[data-tone="error"] { color:var(--warn) }
#question { font-size:14px; color:var(--ink); margin-bottom:12px }
#confirm .row { justify-content:flex-end }
@keyframes spin { to { transform:rotate(360deg) } }
@media (prefers-reduced-motion:no-preference) {
  main[aria-busy=true] #refresh svg { animation:spin 1.1s linear infinite }
}
@media (prefers-reduced-motion:reduce) { button { transition:none } button:active:enabled { transform:none } }
@media (max-width:420px) {
  main { --pad:12px }
  dl { gap:10px; padding:9px 11px }
  dl div { display:block }
  dl div+div { padding-left:12px }
  dd { margin-top:3px }
  .destination .identity svg { width:20px; height:20px }
  .destination .identity { gap:8px }
  .connection { gap:8px }
  .well { padding:10px }
  .well button { padding:7px 10px }
}
@media (max-width:355px) {
  .well button { flex:auto }
  #actions .summary { min-width:100% }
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
      <span id="link" role="status">Conectando…</span>
      <button id="refresh" aria-label="Atualizar estado" title="Atualizar estado" disabled>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10a8 8 0 1 0-1 6M20 4v6h-6"/></svg>
      </button>
    </div>
  </header>
  <div class="row well destination">
    <div class="identity">
      <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8m-4-4v4"/></svg>
      <div><small>Alvo</small><strong id="target">Consultando…</strong></div>
    </div>
    <button id="open" class="primary" title="Abrir barra do bemtevi" disabled>
      <span id="openLabel">Abrir barra</span>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 18 18 6M7 6h11v11"/></svg>
    </button>
    <button id="retry" class="primary" hidden>Reconectar</button>
  </div>
  <dl>
    <div><dt><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l8 3v6q0 5-8 9-8-4-8-9V6zM9 12l2 2 4-5"/></svg>Modo</dt>
      <dd id="mode">—</dd></div>
    <div><dt><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="3"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3M10 10h4v4h-4z"/></svg>Motor</dt>
      <dd id="engine">—</dd></div>
  </dl>
  <div class="row section"><h2>Atividade</h2><time id="updated" hidden></time></div>
  <div class="row well" id="actions">
    <div class="summary" role="status">
      <strong id="activity">Consultando…</strong>
      <p id="hint" hidden></p>
    </div>
    <button id="new" title="Limpar a sessão e abrir a barra" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M12 5v14"/></svg>Nova tarefa</button>
    <button id="stop" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor"/></svg>Parar tarefa</button>
  </div>
  <section class="well" id="confirm" aria-labelledby="question" hidden>
    <p id="question">Limpar as mensagens da barra e abrir o painel para uma nova tarefa?</p>
    <div class="row"><button id="cancel">Cancelar</button><button class="primary" id="continue">Limpar e abrir</button></div>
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
  const targets = new Map([["desktop","Área de trabalho"],["secondary","Segunda tela"],["window","Janela vinculada"]]);
  // Only display known states. Never render arbitrary fields or user messages from the host.
  const active = new Map([
    ["running","Em execução"],["paused","Em pausa"],["confirming","Aguardando confirmação"],
    ["listening","Ouvindo"],["transcribing","Transcrevendo"],["stopping","Parando…"]
  ]);
  const inactive = new Map([["failed","Falha na tarefa"],["done","Tarefa concluída"]]);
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
    const label = !data ? "Estado indisponível" : !data.ok ? "Sem resposta" :
      running === true ? active.get(phase) || "Em tarefa" :
      running === false ? inactive.get(phase) || "Disponível" : "Estado desconhecido";
    const tone = !data?.ok || (running === false && phase === "failed") ? "error" :
      running === true ? "working" : running === false ? "ok" : "";
    text("activity",label,tone);
    text("hint",running === true && phase === "confirming" ? "Revise a ação na barra." :
      running === true && phase === "paused" ? "Retome pela barra." :
      running === false && phase === "failed" ? "Confira os detalhes na barra." : "");
    text("target",data?.ok ? targets.get(data.target) || "Não informado" : "Indisponível");
    text("updated",data?.ok ? "Consulta às " + new Date().toLocaleTimeString("pt-BR") : "");
    text("mode", data?.ok && modes.get(data.mode) || "—");
    text("engine", data?.ok && engines.get(data.engine) || "—");
    text("openLabel",data?.ok ? "Abrir painel" : "Abrir barra");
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
