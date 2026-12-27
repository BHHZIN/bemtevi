"""LibreOffice test-fixture setup and readback. Only through a one-use local pipe."""

import json
import sys
import time

import uno

local = uno.getComponentContext()
resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
for _ in range(360):
    try:
        ctx = resolver.resolve("uno:pipe,name=" + sys.argv[1] + ";urp;StarOffice.ComponentContext")
        break
    except Exception:
        time.sleep(0.2)
else:
    raise RuntimeError("private pipe not found")
desk = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)


def setup(kind):
    doc = desk.loadComponentFromURL("private:factory/" + kind, "_blank", 0, ())
    doc.getCurrentController().getFrame().getContainerWindow().setVisible(True)
    return doc


writer = setup("swriter")
calc = setup("scalc")
sheet = calc.getSheets().getByIndex(0)
retired = []
old_writers = []


def full_text(doc):
    cursor = doc.getText().createTextCursor()
    cursor.gotoStart(False)
    cursor.gotoEnd(True)
    return cursor


def identity(doc):
    frame = doc.getCurrentController().getFrame()
    return frame.getContainerWindow().getWindowHandle((), 1)


def fingerprint(doc):
    return doc.getSheets().getByIndex(0).getCellRangeByName("A1:C5").getFormulaArray()


print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    cmd = line.strip()
    if cmd == "end":
        break
    if cmd == "fresh-bold":
        writer.getCurrentController().getFrame().getContainerWindow().setVisible(False)
        old_writers.append(writer)
        writer = setup("swriter")
        cmd = "bold"
    if cmd.startswith("new-"):
        cmd = cmd.removeprefix("new-")
        # Don't destroy a workbook with live accessibility clients and a pending
        # formula editor. Its private process exits with the benchmark job.
        calc.getCurrentController().getFrame().getContainerWindow().setVisible(False)
        retired.append((calc, fingerprint(calc)))
        calc = setup("scalc")
        sheet = calc.getSheets().getByIndex(0)
    if cmd in ("writer", "sheet", "cell", "bold"):
        frame = (writer if cmd in ("writer", "bold") else calc).getCurrentController().getFrame()
        frame.activate()
        frame.getContainerWindow().setFocus()
    if cmd in ("writer", "bold"):
        writer.getText().setString("Pauta: ")
        cursor = writer.getCurrentController().getViewCursor()
        cursor.gotoEnd(False)
        if cmd == "bold":
            full_text(writer).CharWeight = 100.0
            cursor.gotoStart(False)
            cursor.gotoEnd(True)
    if cmd in ("sheet", "cell"):
        sheet.getCellRangeByName("A1:C5").clearContents(1023)
        sheet.getCellRangeByName("A1:C2").setDataArray((("Quantidade", "Preço", "Total"), (6, 35, "")))
        calc.getCurrentController().select(sheet.getCellRangeByName("C2" if cmd == "sheet" else "A1"))
    print(
        json.dumps(
            {
                "text": writer.getText().getString(),
                "c2": sheet.getCellRangeByName("C2").Formula,
                "result": sheet.getCellRangeByName("C2").Value,
                "cell": calc.getCurrentSelection().AbsoluteName,
                "bold": full_text(writer).CharWeight,
                "selected": writer.getCurrentController().getViewCursor().getString(),
                "writer_hwnd": identity(writer),
                "calc_hwnd": identity(calc),
                "retired_intact": all(fingerprint(doc) == old for doc, old in retired) if cmd == "audit" else None,
            },
            ensure_ascii=True,
        ),
        flush=True,
    )
