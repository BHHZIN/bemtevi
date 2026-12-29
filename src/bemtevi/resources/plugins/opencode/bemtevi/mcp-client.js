// Minimal MCP stdio client for the OpenCode native plugin: one persistent `bemtevi mcp` child.
// JSON-RPC 2.0 over newline-delimited stdio (the MCP stdio transport).
import { spawn } from "node:child_process"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"

export function findBemtevi() {
  const explicit = process.env.BEMTEVI_BIN || process.env.BEMTEVI_CLI
  if (explicit && fs.existsSync(explicit)) return explicit
  try {
    const { bin } = JSON.parse(fs.readFileSync(new URL("./launcher.json", import.meta.url), "utf8"))
    if (path.isAbsolute(bin) && fs.statSync(bin).isFile()) return bin
  } catch {}
  const names = process.platform === "win32" ? ["bemtevi.exe", "bemtevi.cmd", "bemtevi.bat", "bemtevi"] : ["bemtevi"]
  const dirs = String(process.env.PATH || "").split(path.delimiter).filter(Boolean)
  for (const dir of dirs) {
    for (const name of names) {
      const candidate = path.join(dir, name)
      try {
        if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) return candidate
      } catch {}
    }
  }
  const home = os.homedir()
  for (const candidate of [
    path.join(home, ".local", "bin", "bemtevi.exe"),
    path.join(home, ".local", "bin", "bemtevi"),
    path.join(home, ".cargo", "bin", "bemtevi.exe"),
  ]) {
    try {
      if (fs.existsSync(candidate)) return candidate
    } catch {}
  }
  return null
}

export class BemteviMcp {
  constructor(options = {}) {
    this.options = options
    this.proc = null
    this.buffer = ""
    this.nextId = 1
    this.pending = new Map()
    this.ready = null
    this.stderr = ""
  }

  _spawn() {
    const bin = this.options.bin || findBemtevi()
    if (!bin) throw new Error("bemtevi não encontrado no PATH (instale o bemtevi ou defina BEMTEVI_BIN)")
    const env = { ...process.env, ...(this.options.env || {}) }
    const shell = /\.(cmd|bat)$/i.test(bin)
    const proc = spawn(bin, ["mcp"], { stdio: ["pipe", "pipe", "pipe"], env, windowsHide: true, shell })
    this.proc = proc
    this.buffer = ""
    proc.stdout.setEncoding("utf8")
    proc.stdout.on("data", (chunk) => this._onData(chunk))
    proc.stderr.setEncoding("utf8")
    proc.stderr.on("data", (chunk) => {
      this.stderr = (this.stderr + String(chunk)).slice(-2000)
    })
    const fail = (reason) => {
      if (this.proc !== proc) return
      this.proc = null
      this.ready = null
      const error = new Error(`bemtevi mcp encerrou (${reason})`)
      for (const item of this.pending.values()) {
        clearTimeout(item.timer)
        item.reject(error)
      }
      this.pending.clear()
    }
    proc.on("exit", (code, signal) => fail(signal || `code ${code}`))
    proc.on("error", (err) => fail(err && err.message ? err.message : String(err)))
    return proc
  }

  _onData(chunk) {
    this.buffer += chunk
    let index
    while ((index = this.buffer.indexOf("\n")) >= 0) {
      const line = this.buffer.slice(0, index).trim()
      this.buffer = this.buffer.slice(index + 1)
      if (!line) continue
      let message
      try {
        message = JSON.parse(line)
      } catch {
        continue
      }
      if (message && typeof message.id === "number" && this.pending.has(message.id)) {
        const item = this.pending.get(message.id)
        this.pending.delete(message.id)
        clearTimeout(item.timer)
        if (message.error) item.reject(new Error(message.error.message || JSON.stringify(message.error)))
        else item.resolve(message.result)
      }
    }
  }

  _write(message) {
    const proc = this.proc
    if (!proc || !proc.stdin || !proc.stdin.writable) throw new Error("bemtevi mcp não está rodando")
    proc.stdin.write(JSON.stringify(message) + "\n")
  }

  _request(method, params, timeoutMs) {
    const id = this.nextId++
    const child = this.proc
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id)
        if (this.proc === child && method === "tools/call" && params.name === "bemtevi_act") {
          try {
            this._write({ jsonrpc: "2.0", id: "stop-" + id, method, params: { name: "bemtevi_stop", arguments: {} } })
          } catch {}
        }
        reject(new Error(`timeout em ${method} (${timeoutMs} ms)`))
      }, timeoutMs)
      this.pending.set(id, { resolve, reject, timer })
      try {
        this._write({ jsonrpc: "2.0", id, method, params: params || {} })
      } catch (err) {
        clearTimeout(timer)
        this.pending.delete(id)
        reject(err)
      }
    })
  }

  async ensure() {
    if (this.proc && this.ready) return this.ready
    this._spawn()
    const ready = (async () => {
      await this._request(
        "initialize",
        {
          protocolVersion: "2025-06-18",
          capabilities: {},
          clientInfo: { name: "opencode-bemtevi", version: "0.24.0-rc.15.7" },
        },
        30000,
      )
      this._write({ jsonrpc: "2.0", method: "notifications/initialized", params: {} })
    })()
    this.ready = ready
    try {
      await ready
    } catch (err) {
      if (this.ready === ready) this.ready = null
      throw err
    }
    return ready
  }

  async callTool(name, args, timeoutMs = 130000) {
    await this.ensure()
    return await this._request("tools/call", { name, arguments: args || {} }, timeoutMs)
  }

  async close() {
    const proc = this.proc
    this.proc = null
    this.ready = null
    if (!proc) return
    try {
      proc.stdin.end()
    } catch {}
    try {
      proc.kill()
    } catch {}
  }
}
