"""HTML for the bemtevi MCP App button rendered inside OpenCode Desktop (MCP Apps / ``ui://``)."""

from __future__ import annotations

APP_URI = "ui://bemtevi/app.html"

BEMTEVI_APP_HTML = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>bemtevi</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #0f131c; --panel: #141a26; --border: #273247; --fg: #eef2fa; --dim: #8d99b0;
    --accent: #ffb000; --accent-fg: #1c1300; --ok: #5ad67d; --err: #ff6b72; --muted: #6d788e;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; background: transparent; }
  body { font-family: "Segoe UI", system-ui, -apple-system, sans-serif; color: var(--fg); }
  .card {
    background: linear-gradient(180deg, #151b28 0%, var(--panel) 100%);
    border: 1px solid var(--border); border-radius: 16px; padding: 16px 18px 14px;
    max-width: 560px; margin: 2px; box-shadow: 0 8px 26px rgba(0, 0, 0, .35);
  }
  .brand { display: flex; align-items: center; gap: 11px; }
  .orb {
    width: 30px; height: 30px; border-radius: 50%; flex: none;
    background: radial-gradient(circle at 36% 32%, #fff7d6 0%, #ffd166 26%, var(--accent) 62%, #a66a00 100%);
    box-shadow: 0 0 0 2px #3a2c10, 0 0 16px rgba(255, 176, 0, .35);
  }
  .name { font-size: 15px; font-weight: 700; letter-spacing: .2px; }
  .sub { font-size: 11px; color: var(--dim); margin-top: 1px; }
  .desc { margin: 12px 0 14px; font-size: 12.5px; line-height: 1.5; color: #cfd7e6; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; }
  button {
    font: inherit; font-size: 12.5px; font-weight: 600; border-radius: 9px; padding: 8px 14px;
    cursor: pointer; border: 1px solid transparent; transition: background .12s ease, border-color .12s ease, transform .06s ease;
  }
  button:active { transform: translateY(1px); }
  button.primary { background: var(--accent); color: var(--accent-fg); }
  button.primary:hover { background: #ffc233; }
  button.ghost { background: #1a2232; color: var(--fg); border-color: var(--border); }
  button.ghost:hover { background: #212b3e; }
  button:disabled { opacity: .55; cursor: default; }
  .status { display: flex; align-items: center; gap: 7px; margin-top: 12px; font-size: 11px; color: var(--dim); min-height: 16px; }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); flex: none; }
  .status[data-kind="ok"] .dot { background: var(--ok); }
  .status[data-kind="working"] .dot { background: var(--accent); }
  .status[data-kind="err"] .dot { background: var(--err); }
  .status[data-kind="err"] { color: #ffb4b8; }
</style>
</head>
<body>
  <main class="card" aria-label="bemtevi">
    <div class="brand">
      <span class="orb" aria-hidden="true"></span>
      <div>
        <div class="name">bemtevi</div>
        <div class="sub">copiloto de desktop · OpenCode / Hermes / Claude Code</div>
      </div>
    </div>
    <p class="desc">A barra flutuante do bemtevi é o app de apoio: digite nela o que o agente deve fazer na tela. Use o botão abaixo para abrir ou focar o app.</p>
    <div class="actions">
      <button id="open" class="primary" type="button">Abrir barra do bemtevi</button>
      <button id="new" class="ghost" type="button">Nova conversa</button>
    </div>
    <div class="status" id="status" data-kind="muted" aria-live="polite">
      <span class="dot" aria-hidden="true"></span><span id="statusText">Conectando…</span>
    </div>
  </main>
<script>
(function () {
  var parent = window.parent;
  var pending = new Map();
  var nextId = 1;
  var statusEl = document.getElementById("status");
  var statusText = document.getElementById("statusText");
  var buttons = [document.getElementById("open"), document.getElementById("new")];

  function setStatus(text, kind) {
    statusEl.dataset.kind = kind || "muted";
    statusText.textContent = text;
  }
  function busy(flag) {
    buttons.forEach(function (b) { b.disabled = !!flag; });
  }
  function request(method, params, timeoutMs) {
    return new Promise(function (resolve, reject) {
      var id = nextId++;
      pending.set(id, { resolve: resolve, reject: reject, timer: 0 });
      parent.postMessage({ jsonrpc: "2.0", id: id, method: method, params: params || {} }, "*");
      var entry = pending.get(id);
      entry.timer = window.setTimeout(function () {
        if (pending.has(id)) { pending.delete(id); reject(new Error("tempo esgotado")); }
      }, timeoutMs || 12000);
    });
  }
  window.addEventListener("message", function (event) {
    if (event.source !== parent) return;
    var msg = event.data;
    if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0") return;
    if (msg.id !== undefined && msg.id !== null && pending.has(msg.id)) {
      var entry = pending.get(msg.id);
      pending.delete(msg.id);
      window.clearTimeout(entry.timer);
      if (msg.error) entry.reject(new Error((msg.error && msg.error.message) || "erro no host"));
      else entry.resolve(msg.result);
      return;
    }
    if (msg.method === "ui/notifications/tool-result") {
      var content = (msg.params && msg.params.content) || [];
      var text = "";
      for (var i = 0; i < content.length; i++) {
        if (content[i] && content[i].type === "text" && content[i].text) { text = content[i].text; break; }
      }
      if (text) setStatus(text, "ok");
    }
    if (msg.method === "ui/notifications/tool-cancelled") setStatus("Ação cancelada", "muted");
  });

  function handshake() {
    var id = nextId++;
    pending.set(id, {
      resolve: function () {
        parent.postMessage({ jsonrpc: "2.0", method: "ui/notifications/initialized" }, "*");
        setStatus("Conectado ao OpenCode Desktop", "ok");
      },
      reject: function () { setStatus("Interface pronta", "muted"); },
      timer: window.setTimeout(function () {
        if (pending.has(id)) { pending.delete(id); setStatus("Interface pronta", "muted"); }
      }, 4000)
    });
    parent.postMessage({
      jsonrpc: "2.0", id: id, method: "ui/initialize",
      params: {
        appInfo: { name: "bemtevi", version: "0.8.0" },
        appCapabilities: {},
        protocolVersion: "2026-01-26"
      }
    }, "*");
  }

  async function callTool(name, args) {
    busy(true);
    setStatus("Chamando o bemtevi…", "working");
    try {
      var res = await request("tools/call", { name: name, arguments: args || {} }, 14000);
      var text = "";
      var content = (res && res.content) || [];
      for (var i = 0; i < content.length; i++) {
        if (content[i] && content[i].type === "text" && content[i].text) { text = content[i].text; break; }
      }
      var detail = text || "ok";
      try { var parsed = JSON.parse(text); if (parsed && parsed.detail) detail = parsed.detail; } catch (_) {}
      setStatus(detail, res && res.isError ? "err" : "ok");
    } catch (err) {
      setStatus("Não consegui falar com o bemtevi: " + ((err && err.message) || err), "err");
    } finally {
      busy(false);
    }
  }

  document.getElementById("open").addEventListener("click", function () {
    callTool("bemtevi_popup", { action: "show" });
  });
  document.getElementById("new").addEventListener("click", async function () {
    await callTool("bemtevi_popup", { action: "new" });
    await callTool("bemtevi_popup", { action: "show" });
  });

  handshake();
})();
</script>
</body>
</html>
"""

__all__ = ["APP_URI", "BEMTEVI_APP_HTML"]
