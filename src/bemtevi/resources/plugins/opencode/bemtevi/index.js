// bemtevi native plugin for OpenCode.
// One package, two loaders:
//  - V2 server plugin (OpenCode Desktop / server local plugins): default { id, setup(ctx) } using ctx.tool.transform.
//  - V1 server plugin (OpenCode CLI `plugin` entries): default.server() returning hooks with zod tool definitions.
// Both register the same bemtevi_* tools over one persistent `bemtevi mcp` bridge child, and both enforce
// guide mode for /bemtevi-guia sessions.
import { tool } from "@opencode-ai/plugin"
import fs from "node:fs"
import { BemteviMcp } from "./mcp-client.js"
import { slimToolHistory } from "./context.js"

const z = tool.schema
const mcp = new BemteviMcp()
const guideSessions = new Set()

function convertItems(result) {
  const content = Array.isArray(result && result.content) ? result.content : []
  const texts = content.filter((c) => c && c.type === "text").map((c) => String(c.text ?? ""))
  const images = content.filter((c) => c && c.type === "image" && c.data)
  let output = texts.join("\n").trim()
  if (result && result.isError) {
    output = output || "erro no bemtevi"
    if (!/^erro/i.test(output)) output = "erro: " + output
    return { text: output, images: [] }
  }
  if (!output) output = "ok"
  return { text: output, images }
}

async function callMcp(name, args) {
  try {
    return { ok: true, result: await mcp.callTool(name, args || {}) }
  } catch (err) {
    return { ok: false, error: `bemtevi indisponível: ${err && err.message ? err.message : err}` }
  }
}

// ---------------------------------------------------------------------------
// Tool definitions (names, descriptions, JSON-schema for V2)
// ---------------------------------------------------------------------------
const OBSERVE_DESC =
  "bemtevi: observa o desktop — screenshot do monitor ativo + janela em foco + elementos de UI Automation numerados (#N) com retângulos no espaço da imagem. Chame antes de agir e quando a tela mudar. Cada volta ao modelo custa segundos: depois de observar, já emende 2–6 comandos previsíveis no mesmo bemtevi_act. Para pesquisar na web como uma pessoa: observe, depois use bemtevi_act com press ctrl+t, press ctrl+l, type \"termo\", press enter, wait 900."
const ACT_DESC =
  'bemtevi: executa linhas de comando no desktop pela trava de segurança (ações de risco podem pedir confirmação física). Devolve resultado por comando + observação nova. REFLEXO RÁPIDO: agrupe 2–6 comandos previsíveis da mesma tela no mesmo bemtevi_act (ex.: click A, wait 250, click B, wait 250, press esc); use wait 200–500 ms (900–1200 ms só quando carregar de verdade). Aja como uma pessoa no PC (estilo Skydive): pesquisar = press ctrl+t (nova aba), press ctrl+l, type "termo de busca", press enter, wait 900; depois observe e clique/role os resultados — nunca responda pesquisa de memória. Abrir site = press ctrl+l, type "url", press enter. Linhas: click #12 | click 640 360 | double #3 | right #3 | type #2 "olá" | type "texto" | press ctrl+s | scroll 640 360 0 3 | drag x1 y1 x2 y2 | focus "janela" | open "notepad" | wait 400 | callout #N "frase" | point/circle/highlight | say "..." | done "resumo" | fail "motivo". Use #N da última observação. Escreva `say`, `callout`, `done` e a resposta final em linguagem simples (estilo ELI5): frase curta, palavras do dia a dia, 3–6 bullets no máximo.'
const RUN_DESC =
  "bemtevi: inicia uma tarefa Dive em background (loop próprio: observar → planejar → política → executar), com voz/barge-in opcional. Devolve task_id; acompanhe com bemtevi_task_status. Comandos instantâneos simples rodam sem modelo."
const STATUS_DESC = "bemtevi: status de uma tarefa Dive (task_id opcional: ativa ou a última)."
const STOP_DESC = "bemtevi: para a tarefa Dive ativa (ou o task_id informado)."
const MODE_DESC = "bemtevi: troca o modo de segurança padrão (dry-run, review, auto ou guide)."
const MODELS_DESC = "bemtevi: lista os papéis configurados (planner/decider/stt), o modo e os modelos de visão disponíveis."
const CONFIRM_DESC = "bemtevi: pergunta ao humano algo pela cápsula de confirmação na tela do bemtevi (Enter = sim, Esc = não)."
const POPUP_DESC =
  "bemtevi: controla a barra flutuante (show, hide, toggle, new, ask, status). 'ask' envia a mensagem opcional para a barra."

const BOOL = { type: "boolean" }
const STR = { type: "string" }

const TOOLS = [
  {
    name: "bemtevi_observe",
    description: OBSERVE_DESC,
    input: {
      type: "object",
      properties: {
        private: { ...BOOL, description: "capturar só a janela em foco (resto preto)" },
        include_image: { ...BOOL, description: "incluir screenshot JPEG (padrão true)" },
        rebind: { ...BOOL, description: "mudar para a janela atual do usuário só quando ele pedir" },
        since: { ...STR, description: "use start e depois o token snapshot para omitir imagens e elementos idênticos por 30 s" },
      },
      additionalProperties: false,
    },
  },
  {
    name: "bemtevi_act",
    description: ACT_DESC,
    input: {
      type: "object",
      properties: {
        commands: { ...STR, description: "linhas de comando, uma por linha" },
        mode: { ...STR, description: "dry-run | review | auto | guide (vazio = modo atual)" },
        private: BOOL,
        include_image: { ...BOOL, description: "incluir screenshot novo na resposta (padrão true)" },
        rebind: { ...BOOL, description: "mudar para a janela atual do usuário só quando ele pedir" },
        since: { ...STR, description: "use start e depois o token snapshot para omitir imagens e elementos idênticos por 30 s" },
        background: { ...BOOL, description: "agir sem mover o cursor físico (UIA + mensagens; best-effort)" },
      },
      required: ["commands"],
      additionalProperties: false,
    },
  },
  {
    name: "bemtevi_run_task",
    description: RUN_DESC,
    input: {
      type: "object",
      properties: {
        text: { ...STR, description: "objetivo em linguagem natural" },
        mode: STR,
        provider: { ...STR, description: "ex.: opencode-go:deepseek-v4.1-flash ou ollama:qwen4" },
        decider: STR,
        private: BOOL,
        max_turns: { type: "integer" },
        background_mode: BOOL,
      },
      required: ["text"],
      additionalProperties: false,
    },
  },
  {
    name: "bemtevi_task_status",
    description: STATUS_DESC,
    input: { type: "object", properties: { task_id: STR }, additionalProperties: false },
  },
  {
    name: "bemtevi_stop",
    description: STOP_DESC,
    input: { type: "object", properties: { task_id: STR }, additionalProperties: false },
  },
  {
    name: "bemtevi_set_mode",
    description: MODE_DESC,
    input: { type: "object", properties: { mode: STR }, required: ["mode"], additionalProperties: false },
  },
  {
    name: "bemtevi_models",
    description: MODELS_DESC,
    input: { type: "object", properties: {}, additionalProperties: false },
  },
  {
    name: "bemtevi_confirm",
    description: CONFIRM_DESC,
    input: { type: "object", properties: { question: STR }, required: ["question"], additionalProperties: false },
  },
  {
    name: "bemtevi_popup",
    description: POPUP_DESC,
    input: { type: "object", properties: { action: STR, message: STR }, additionalProperties: false },
  },
]

// ---------------------------------------------------------------------------
// V1 server hooks (OpenCode CLI `plugin` entries)
// ---------------------------------------------------------------------------
function v1Convert(result) {
  const { text, images } = convertItems(result)
  if (!images.length) return text
  const attachments = images.map((img, i) => ({
    type: "file",
    mime: img.mimeType || "image/jpeg",
    url: `data:${img.mimeType || "image/jpeg"};base64,${img.data}`,
    filename: `bemtevi-${Date.now()}-${i + 1}.jpg`,
  }))
  return { title: "bemtevi", output: text, attachments }
}

function v1Tool(name, description, args, timeoutMs = 130000) {
  return tool({
    description,
    args,
    execute: async (input) => {
      const res = await callMcp(name, input)
      if (!res.ok) return res.error
      return v1Convert(res.result)
    },
  })
}

function v1Tools() {
  return {
    bemtevi_observe: v1Tool("bemtevi_observe", OBSERVE_DESC, {
      private: z.boolean().optional().describe("capturar só a janela em foco (resto preto)"),
      include_image: z.boolean().optional().describe("incluir screenshot JPEG (padrão true)"),
      rebind: z.boolean().optional().describe("mudar para a janela atual do usuário só quando ele pedir"),
      since: z.string().optional().describe("use start e depois o token snapshot para omitir imagens e elementos idênticos por 30 s"),
    }),
    bemtevi_act: v1Tool("bemtevi_act", ACT_DESC, {
      commands: z.string().describe("linhas de comando, uma por linha"),
      mode: z.string().optional().describe("dry-run | review | auto | guide (vazio = modo atual)"),
      private: z.boolean().optional(),
      include_image: z.boolean().optional().describe("incluir screenshot novo na resposta (padrão true)"),
      rebind: z.boolean().optional().describe("mudar para a janela atual do usuário só quando ele pedir"),
      since: z.string().optional().describe("use start e depois o token snapshot para omitir imagens e elementos idênticos por 30 s"),
      background: z.boolean().optional().describe("agir sem mover o cursor físico (UIA + mensagens; best-effort)"),
    }),
    bemtevi_run_task: v1Tool("bemtevi_run_task", RUN_DESC, {
      text: z.string().describe("objetivo em linguagem natural"),
      mode: z.string().optional(),
      provider: z.string().optional().describe("ex.: opencode-go:deepseek-v4.1-flash ou ollama:qwen4"),
      decider: z.string().optional(),
      private: z.boolean().optional(),
      max_turns: z.number().optional(),
      background_mode: z.boolean().optional(),
    }),
    bemtevi_task_status: v1Tool("bemtevi_task_status", STATUS_DESC, { task_id: z.string().optional() }),
    bemtevi_stop: v1Tool("bemtevi_stop", STOP_DESC, { task_id: z.string().optional() }),
    bemtevi_set_mode: v1Tool("bemtevi_set_mode", MODE_DESC, { mode: z.string() }),
    bemtevi_models: v1Tool("bemtevi_models", MODELS_DESC, {}),
    bemtevi_confirm: v1Tool("bemtevi_confirm", CONFIRM_DESC, { question: z.string() }),
    bemtevi_popup: v1Tool("bemtevi_popup", POPUP_DESC, { action: z.string().optional(), message: z.string().optional() }),
  }
}

function parseCommandMode(command) {
  const name = String(command || "").replace(/^\//, "").trim()
  if (name === "bemtevi-guia") return "guide"
  if (name === "bemtevi") return "normal"
  return null
}

// ---------------------------------------------------------------------------
// Plugin export: V2 setup(ctx) + V1 server(input, options) on the same object
// ---------------------------------------------------------------------------
export default {
  id: "bemtevi",
  async setup(ctx) {
    // Pre-warm the persistent `bemtevi mcp` bridge while the model is still thinking (hides its
    // Python/Runtime cold start from the first tool call of the turn).
    mcp.ensure().catch(() => {})
    await ctx.tool.transform((editor) => {
      for (const def of TOOLS) {
        editor.add({
          name: def.name,
          description: def.description,
          input: def.input,
          options: { codemode: false },
          execute: async (input) => {
            const res = await callMcp(def.name, input)
            if (!res.ok) return { content: res.error }
            const { text, images } = convertItems(res.result)
            if (!images.length) return { content: text }
            const parts = [{ type: "text", text }]
            images.forEach((img, i) => {
              const mime = img.mimeType || "image/jpeg"
              parts.push({
                type: "file",
                uri: `data:${mime};base64,${img.data}`,
                mime,
                name: `bemtevi-${Date.now()}-${i + 1}.jpg`,
              })
            })
            return { content: parts }
          },
        })
      }
    })
    // Native guide guarantee for /bemtevi-guia prompts (V2), best-effort.
    try {
      await ctx.session.hook("prompt", (event) => {
        const text = String((event && event.prompt && event.prompt.text) || "")
        if (!event) return
        if (text.includes("[MODO GUIA DO BEMTEVI]")) guideSessions.add(event.sessionID)
        else if (text.includes("[MODO BEMTEVI ATIVADO]")) guideSessions.delete(event.sessionID)
      })
      await ctx.tool.hook("execute.before", (event) => {
        if (!event || event.tool !== "bemtevi_act" || !guideSessions.has(event.sessionID)) return
        if (event.input && typeof event.input === "object") event.input.mode = "guide"
      })
    } catch {
      // hooks are best-effort; the command text also asks for mode="guide"
    }
    return async () => {
      await mcp.close()
    }
  },

  // V1 hooks (OpenCode CLI). The same object also satisfies older V1 loaders.
  async server(_input, _options) {
    // Pre-warm the persistent `bemtevi mcp` bridge while OpenCode starts / the model thinks.
    mcp.ensure().catch(() => {})
    return {
      tool: v1Tools(),
      // Slim old tool history right before each model call so long tasks keep fast reflexes.
      "experimental.chat.messages.transform": async (_input, output) => {
        try {
          const stats = slimToolHistory(output && output.messages)
          const dbg = String(process.env.BEMTEVI_CONTEXT_DEBUG || "")
          if (dbg) {
            try {
              fs.appendFileSync(dbg, `${JSON.stringify({ ts: Date.now(), ...stats })}\n`)
            } catch {}
          }
        } catch {
          // best-effort: never break a prompt because of context slimming
        }
      },
      "command.execute.before": async (input) => {
        const mode = parseCommandMode(input && input.command)
        if (mode === "guide") guideSessions.add(input.sessionID)
        else if (mode === "normal") guideSessions.delete(input.sessionID)
      },
      "tool.execute.before": async (input, output) => {
        if (!input || !output || !output.args) return
        if (input.tool === "bemtevi_act" && guideSessions.has(input.sessionID)) output.args.mode = "guide"
      },
      event: async ({ event } = {}) => {
        if (!event || event.type !== "session.deleted") return
        const id =
          (event.properties && (event.properties.sessionID || (event.properties.info && event.properties.info.id))) || null
        if (id) guideSessions.delete(id)
      },
    }
  },
}
