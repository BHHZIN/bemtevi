// Bounded tool history for long computer-use runs (pure module, no OpenCode imports).
//
// Every bemtevi_act result carries a screenshot (~100 KB base64, ~1-2k tokens) plus a big text
// observation. On a long task (playing a game, filling many forms) the OpenCode session grows
// 2-3k tokens per step forever, so every new step takes longer and longer to start (TTFT grows
// from ~2 s to 5-6 s). Before each model request we keep the most recent tool results intact
// (the current screen is already in the latest one) and compact older ones: drop their
// screenshots and keep only the action results (not the stale observations), plus drop old
// reasoning blocks. This keeps reflexes fast without touching what is stored in the session.

function envInt(name, fallback) {
  const raw = process.env[name]
  if (raw === undefined || raw === null || raw === "") return fallback
  const n = Number.parseInt(String(raw), 10)
  return Number.isFinite(n) ? n : fallback
}

export function slimOptions(env = process.env) {
  const enabledRaw = env.BEMTEVI_CONTEXT_SLIM
  const enabled = !(enabledRaw !== undefined && ["0", "false", "no", "off"].includes(String(enabledRaw).trim().toLowerCase()))
  return {
    enabled,
    keepTools: Math.max(1, envInt("BEMTEVI_CONTEXT_KEEP_TOOLS", 2)),
    oldChars: Math.max(80, envInt("BEMTEVI_CONTEXT_OLD_CHARS", 700)),
    keepReasoning: Math.max(0, envInt("BEMTEVI_CONTEXT_KEEP_REASONING", 2)),
  }
}

export function compactToolOutput(output, limit = 700) {
  const s = String(output ?? "")
  if (!s) return s
  // bemtevi_act output = "RESULTADOS:\n- ...\n\nOBSERVAÇÃO ATUAL:\n<elements>": old observations are
  // stale (the newest tool result already shows the current screen), so keep just the results.
  const marker = "\n\nOBSERVAÇÃO ATUAL:"
  const cut = s.indexOf(marker)
  let head = cut >= 0 ? `${s.slice(0, cut)}\n[observação antiga removida — a tela atual está na observação mais recente]` : s
  if (head.length > limit) {
    head = `${head.slice(0, Math.max(0, limit - 1)).trimEnd()}…`
  }
  return head
}

function partsOf(message) {
  if (!message) return null
  if (Array.isArray(message.parts)) return message.parts
  if (message.info && Array.isArray(message.info.parts)) return message.info.parts
  return null
}

export function slimToolHistory(messages, options = {}) {
  const opts = { ...slimOptions(options.env || process.env), ...options }
  const stats = { enabled: Boolean(opts.enabled), messages: Array.isArray(messages) ? messages.length : 0, compacted: 0, droppedImages: 0, savedChars: 0, droppedReasoning: 0 }
  if (!opts.enabled || !Array.isArray(messages)) return stats

  const toolParts = []
  const assistantMessages = []
  for (let i = 0; i < messages.length; i++) {
    const msg = messages[i]
    const parts = partsOf(msg)
    if (!parts) continue
    const role = String((msg && msg.info && msg.info.role) || (msg && msg.role) || "").toLowerCase()
    let hasAssistantPart = role === "assistant"
    for (const part of parts) {
      if (!part) continue
      if (part.type === "tool") {
        toolParts.push(part)
      } else if (part.type === "text" || part.type === "reasoning") {
        hasAssistantPart = true
      }
    }
    if (hasAssistantPart) assistantMessages.push({ index: i, parts })
  }

  // 1) Compact older tool results (everything except the newest keepTools).
  const cutoff = toolParts.length - opts.keepTools
  for (let k = 0; k < cutoff; k++) {
    const part = toolParts[k]
    const st = part && part.state
    if (!st || (st.status && st.status !== "completed")) continue
    const before = String(st.output ?? "").length
    const atts = Array.isArray(st.attachments) ? st.attachments : []
    if (atts.length) {
      stats.droppedImages += atts.length
      st.attachments = []
    }
    const compacted = compactToolOutput(st.output, opts.oldChars)
    if (compacted.length !== before) stats.savedChars += Math.max(0, before - compacted.length)
    if (compacted !== st.output || atts.length) {
      st.output = compacted
      stats.compacted++
    }
  }

  // 2) Drop old reasoning blocks (keep the newest keepReasoning assistant messages).
  if (opts.keepReasoning >= 0 && assistantMessages.length > opts.keepReasoning) {
    const drop = assistantMessages.slice(0, assistantMessages.length - opts.keepReasoning)
    for (const entry of drop) {
      for (const part of entry.parts) {
        if (part && part.type === "reasoning" && typeof part.text === "string" && part.text) {
          stats.savedChars += part.text.length
          part.text = ""
          stats.droppedReasoning++
        }
      }
    }
  }

  return stats
}
