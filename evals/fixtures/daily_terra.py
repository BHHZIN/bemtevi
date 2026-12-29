"""Two-tool MCP relay for paired, vision-only runs. No desktop or verifier access here."""

from __future__ import annotations

import base64
import io
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

MODEL = "gpt-6.1-terra"
LIMIT = 12
TIMEOUT = 180
GOALS = {
    "writer": "No Writer, complete a pauta após o prefixo existente com o texto exato Reunião às 15h na sala 2",
    "bold": "No Writer, aplique negrito à seleção atual. Preserve o conteúdo.",
    "sheet": "No Calc, preencha o total da linha 2 com uma fórmula de multiplicação das células de quantidade e preço. Confirme a edição.",
    "orders": "Na página, filtre os pedidos pendentes, selecione o pedido 72 e marque-o como conferido.",
    "contact": "Cadastre na página local o contato João Prado, da cidade São Luís, e salve o contato.",
    "calendar": "Marque e confirme um atendimento para 16 de janeiro no calendário da página local.",
}
RULES = """
Use apenas as duas ferramentas MCP disponíveis. O nome das ferramentas é igual para todos os motores.
Observe a janela antes de agir. Decida as ações pela imagem. Cada ação devolve a imagem atualizada.
A área é temporária e os dados são fictícios. Não abra arquivos ou janelas, nem altere outras aplicações.
Sem terminal, código, rede ou outros agentes. Não tente contornar pedidos de confirmação ou usar o mouse físico.
Se uma ação for recusada por falta de suporte do aplicativo, pode usar um controle visível equivalente.
Verifique o resultado na imagem. Pare ao concluir ou se houver bloqueio. Responda em uma frase.
Limite de 12 chamadas. Use coordenadas da imagem, origem no canto superior esquerdo.
"""


def parse_batch(commands: str, width: int, height: int):
    """All-or-nothing grammar. No window switches, system shortcuts or arbitrary formulas."""
    from bemtevi.core.grammar import parse_line

    lines = commands.strip().splitlines()
    if not (1 <= len(lines) <= 5) or len(commands) > 500:
        raise ValueError("Use 1 a 5 linhas.")
    batch = []
    for line in lines:
        cmd = parse_line(line)
        a = cmd.args
        if cmd.kind == "click" and "x" in a and "y" in a and a.get("button") == "left" and a.get("count") == 1:
            if 6 <= a["x"] < width - 6 and 56 <= a["y"] < height - 10:
                batch.append(cmd)
                continue
        elif cmd.kind == "press" and a["keys"].lower() in (
            "enter", "tab", "esc", "backspace", "up", "down", "left", "right",
        ):
            batch.append(cmd)
            continue
        elif cmd.kind == "type" and "ref" not in a and re.fullmatch(
            r"[\w ,.:à-ÿÀ-Ý]{1,70}|=[a-cA-C]2\s*\*\s*[a-cA-C]2", a["text"]
        ):
            batch.append(cmd)
            continue
        raise ValueError("Somente clique na área útil, texto simples, multiplicação de células ou tecla simples.")
    return batch


def write_message(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj), encoding="utf8")
    temp.replace(path)


def relay(folder):
    from mcp import types
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("desktop")
    counter = 0

    def exchange(commands):
        nonlocal counter
        counter += 1
        if counter > LIMIT:
            raise ValueError("Limite atingido.")
        response = folder / f"{counter}.response"
        write_message(folder / f"{counter}.request", commands)
        end = time.monotonic() + 45
        while not response.is_file():
            if time.monotonic() > end:
                raise TimeoutError("O desktop não respondeu.")
            time.sleep(.025)
        data = json.loads(response.read_text("utf8"))
        result = [types.TextContent(type="text", text=data["text"])]
        if data.get("image"):
            result.append(types.ImageContent(type="image", data=data["image"], mimeType=data["mime"]))
        return result

    @server.tool(structured_output=False)
    def bemtevi_observe() -> list[Any]:
        """Observe the current application window. Returns an image and its pixel dimensions."""
        return exchange(None)

    @server.tool(structured_output=False)
    def bemtevi_act(commands: str) -> list[Any]:
        """Run 1-5 lines. click X Y, type "text" or press enter/tab/esc/backspace/up/down/left/right. Returns a fresh image."""
        return exchange(commands)

    server.run("stdio")


class Trial:
    """The model chooses every action. No expected results, coordinates or macros in its interface."""

    def __init__(self, engine, hwnd, runtime, hermes, guard):
        self.engine, self.hwnd, self.rt, self.driver = engine, hwnd, runtime, hermes
        self.guard = guard
        self.obs = self.size = None
        self.trace = []

    def observe(self):
        import win32gui
        import win32process
        from PIL import Image

        self.guard(self.hwnd)
        if self.engine == "bemtevi":
            self.obs = self.rt.observe(include_image=True, include_elements=True)
            data = base64.b64encode(self.obs.image).decode("ascii")
            size = self.obs.image_size
        else:
            pid = win32process.GetWindowThreadProcessId(self.hwnd)[1]
            app = "soffice" if win32gui.GetClassName(self.hwnd) == "SALFRAME" else "msedge"
            cap = self.driver.capture(mode="vision", app=app, pid=pid, window_id=self.hwnd)
            if self.driver._active_pid != pid or self.driver._active_window_id != self.hwnd:
                raise RuntimeError("Hermes changed target")
            size, data = (cap.width, cap.height), cap.png_b64
        self.guard(self.hwnd)
        with Image.open(io.BytesIO(base64.b64decode(data))) as image:
            if (image.size != size or not (1020 <= size[0] <= 1060 and 730 <= size[1] <= 760)
                    or max(hi - lo for lo, hi in image.convert("RGB").getextrema()) < 20):
                raise RuntimeError(f"Unexpected window frame {size} {image.size}")
            mime = Image.MIME[image.format]
        self.size = size
        return {"image": data, "mime": mime, "text": f"Janela de {size[0]} × {size[1]} px."}

    def act(self, cmd):
        from bemtevi.core.types import Mode

        self.guard(self.hwnd)
        a = cmd.args
        if self.engine == "bemtevi":
            _, result = self.rt.executor.execute(cmd, self.obs, Mode.REVIEW)
            detail = result.detail
        else:
            if cmd.kind == "click":
                result = self.driver.click(x=a["x"], y=a["y"], delivery_mode="background")
            elif cmd.kind == "type":
                result = self.driver.type_text(a["text"], delivery_mode="background")
            else:
                result = self.driver.key(a["keys"], delivery_mode="background")
            detail = result.message
        if result.ok:
            return "ok"
        if "confirma" in detail.lower():
            return "confirmação humana necessária. Pare."
        if "not available" in detail.lower() or "unsupported" in detail.lower():
            return "operação indisponível em segundo plano"
        return "recusado ou sem confirmação do efeito. Confira a imagem."

    def call(self, commands):
        start = time.perf_counter()
        entry = {"actions": []}
        notes = []
        if commands is not None:
            if not self.size:
                return {"text": "Observe primeiro."}
            try:
                batch = parse_batch(commands, *self.size)
            except ValueError as exc:
                batch = []
                notes.append(str(exc))
            for cmd in batch:
                status = self.act(cmd)
                entry["actions"].append([cmd.raw, status])
                notes.append(f"{cmd.kind} — {status}")
                if status != "ok":
                    break
            time.sleep(.18)
        frame = self.observe()
        frame["text"] = "\n".join([*notes, frame["text"]])
        entry.update(ms=round((time.perf_counter() - start) * 1000), size=self.size)
        self.trace.append(entry)
        return frame

    def run(self, task, folder):
        from bemtevi.engines import EngineRun, find_exe
        from bemtevi.mcp_clients import DESKTOP_TOOLS, CodexStreamParser, codex_command

        folder.mkdir()
        command = codex_command(find_exe("codex"), MODEL, [sys.executable, str(Path(__file__).resolve()), str(folder)],
                                tool_names=DESKTOP_TOOLS)
        events = []
        engine = EngineRun(command, CodexStreamParser(), prompt_stdin=GOALS[task] + "\n" + RULES, on_event=events.append)
        start = time.monotonic()
        i = 1
        timeout = False
        engine.start()
        try:
            while not engine.wait(.025):
                if time.monotonic() - start > TIMEOUT:
                    timeout = True
                    break
                request = folder / f"{i}.request"
                if request.is_file() and i <= LIMIT:
                    frame = self.call(json.loads(request.read_text("utf8")))
                    write_message(folder / f"{i}.response", frame)
                    i += 1
        finally:
            if not engine.wait(.01):
                engine.stop()
                engine.wait(8)
        ok = any(e.get("type") == "exit" and e.get("code") == 0 for e in events)
        return dict(model=MODEL, goal=GOALS[task], trace=self.trace,
                    seconds=round(time.monotonic()-start, 2), timeout=timeout, cli_ok=ok,
                    tool_calls=sum(e["type"] == "tool" and e["status"] == "completed" for e in events))


if __name__ == "__main__":
    relay(Path(sys.argv[1]))
