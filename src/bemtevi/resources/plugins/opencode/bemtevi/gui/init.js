// bemtevi — OpenCode Desktop GUI part: a "bemtevi" pill above the composer (and palette command).
// Clicking it opens the floating bemtevi app bound to the current project directory; bemtevi then
// drives an internal OpenCode session in that project and the user only sees the bemtevi UI.
const plugin = require("@opencode/plugin")

// Replaced by `bemtevi setup opencode` with the installed command, e.g. {"program":"...bemteviw.exe","args":[]}
const CMD = __BEMTEVI_CMD_JSON__

function openBemtevi(ctx, directory) {
  try {
    const Process = ctx.GetService("Process")
    const args = [...(CMD.args || []), "popup", "--show", "--quiet", "--engine", "opencode"]
    if (directory) args.push("--cwd", String(directory))
    Process.Spawn({ program: CMD.program, args, detached: true, timeout: 30 })
  } catch (err) {
    try {
      const Toast = ctx.GetService("Toast")
      if (Toast && typeof Toast.Error === "function") {
        Toast.Error("bemtevi", "não consegui abrir o bemtevi: " + (err && err.message ? err.message : String(err)))
      }
    } catch {}
  }
}

module.exports = plugin.defineWindow((ctx) => {
  ctx.AddComposerPill({
    id: "open",
    order: 40,
    show: () => ({
      label: "bemtevi",
      title: "Abrir o bemtevi conectado a este projeto",
      icon: "eye",
    }),
    run: (props) => {
      openBemtevi(ctx, props && props.directory)
    },
  })
})
