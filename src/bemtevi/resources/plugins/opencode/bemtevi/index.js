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
  "Observe the desktop or bound window. Returns the screenshot and numbered UI Automation elements (#N) in image coordinates. Observe before acting and after a target change."
const ACT_DESC =
  'Execute desktop command lines through policy and human confirmation. FAST REFLEXES: group 2–6 predictable commands, using 200–500 ms waits (900–1200 ms for actual loading). Use browser controls for computer-use web navigation: press ctrl+t, press ctrl+l, type "search term", press enter, wait 900. Inspect the result. Commands include click #12, click X Y, double, right, type #2 "text", press ctrl+s, scroll X Y DX DY, drag, focus, open, wait, callout, point, circle, highlight, say, done and fail. Use current references. Respond in simple language (ELI5) in the user\'s language.'
const RUN_DESC =
  "Start a background Dive task. Returns task_id. Monitor with bemtevi_task_status. Simple direct commands may run without a model."
const STATUS_DESC = "Check the active, latest or specified Dive task."
const STOP_DESC = "Stop the specified or active Dive task."
const MODE_DESC = "Set the permitted safety mode: dry-run, review, auto or guide."
const MODELS_DESC = "List configured model roles, safety mode and vision models."
const CONFIRM_DESC = "Request physical human confirmation. Enter approves; Esc declines."
const POPUP_DESC =
  "Control the floating bar (show, hide, toggle, new, ask, status). Ask sends the optional message."

const BOOL = { type: "boolean" }
const STR = { type: "string" }

const TOOLS = [
  {
    name: "bemtevi_observe",
    description: OBSERVE_DESC,
    input: {
      type: "object",
      properties: {
        private: { ...BOOL, description: "Capture only the target window" },
        include_image: { ...BOOL, description: "Include a JPEG screenshot (default true)" },
        rebind: { ...BOOL, description: "Rebind only on explicit user request" },
        since: { ...STR, description: "Use start then the snapshot token to omit unchanged images and elements for 30 seconds" },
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
        commands: { ...STR, description: "One desktop command per line" },
        mode: { ...STR, description: "dry-run | review | auto | guide (empty means current mode)" },
        private: BOOL,
        include_image: { ...BOOL, description: "Include a fresh screenshot (default true)" },
        rebind: { ...BOOL, description: "Rebind only on explicit user request" },
        since: { ...STR, description: "Use start then the snapshot token to omit unchanged images and elements for 30 seconds" },
        background: { ...BOOL, description: "Use supported background input without moving the physical pointer" },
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
        text: { ...STR, description: "Goal in natural language" },
        mode: STR,
        provider: { ...STR, description: "e.g. opencode-go:deepseek-v4.1-flash or ollama:qwen4" },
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
      private: z.boolean().optional().describe("Capture only the target window"),
      include_image: z.boolean().optional().describe("Include a JPEG screenshot (default true)"),
      rebind: z.boolean().optional().describe("Rebind only on explicit user request"),
      since: z.string().optional().describe("Use start then the snapshot token to omit unchanged images and elements for 30 seconds"),
    }),
    bemtevi_act: v1Tool("bemtevi_act", ACT_DESC, {
      commands: z.string().describe("One desktop command per line"),
      mode: z.string().optional().describe("dry-run | review | auto | guide (empty means current mode)"),
      private: z.boolean().optional(),
      include_image: z.boolean().optional().describe("Include a fresh screenshot (default true)"),
      rebind: z.boolean().optional().describe("Rebind only on explicit user request"),
      since: z.string().optional().describe("Use start then the snapshot token to omit unchanged images and elements for 30 seconds"),
      background: z.boolean().optional().describe("Use supported background input without moving the physical pointer"),
    }),
    bemtevi_run_task: v1Tool("bemtevi_run_task", RUN_DESC, {
      text: z.string().describe("Goal in natural language"),
      mode: z.string().optional(),
      provider: z.string().optional().describe("e.g. opencode-go:deepseek-v4.1-flash or ollama:qwen4"),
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
