"""Prepare and read disposable LibreOffice documents over a unique local UNO pipe."""

import json
import sys
import time
from pathlib import Path

if __name__ == "__main__":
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
        raise RuntimeError("private UNO pipe unavailable")

    desk = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
    folder = Path(sys.argv[2])
    doc = None
    kind = ""


    def prepare(app):
        global doc, kind
        if doc is not None:
            doc.getCurrentController().getFrame().getContainerWindow().setVisible(False)
        kind = app
        if kind == "base":
            # Store a new, empty database and open it through the normal application frame.
            empty = ctx.ServiceManager.createInstanceWithContext("com.sun.star.sdb.OfficeDatabaseDocument", ctx)
            empty.DataSource.URL = "sdbc:embedded:firebird"
            path = uno.systemPathToFileUrl(str(folder / "Bemtevi-sample.odb"))
            empty.storeAsURL(path, ())
            empty.close(True)
            doc = desk.loadComponentFromURL(path, "_blank", 0, ())
        else:
            names = {"writer": "swriter", "calc": "scalc", "draw": "sdraw",
                     "impress": "simpress", "math": "smath"}
            doc = desk.loadComponentFromURL("private:factory/" + names[kind], "_blank", 0, ())
        controller = doc.getCurrentController()
        if kind == "writer":
            doc.getText().setString("Bemtevi sample")
            controller.getViewCursor().gotoEnd(False)
        elif kind == "calc":
            sheet = doc.getSheets().getByIndex(0)
            sheet.getCellRangeByName("A1:B2").setDataArray((("alpha", "beta"), (10, 20)))
            controller.select(sheet.getCellRangeByName("A1"))
        elif kind in ("draw", "impress"):
            pages = doc.getDrawPages()
            while pages.getCount() < 2:
                pages.insertNewByIndex(pages.getCount())
            for index in range(2):
                page = pages.getByIndex(index)
                page.setName("Sample " + str(index + 1))
            controller.setCurrentPage(pages.getByIndex(0))
        elif kind == "math":
            doc.Formula = "a^2 + b^2"
        frame = controller.getFrame()
        frame.getContainerWindow().setVisible(True)
        frame.activate()
        frame.getContainerWindow().setFocus()


    def state():
        controller = doc.getCurrentController()
        frame = controller.getFrame()
        result = {"hwnd": frame.getContainerWindow().getWindowHandle((), 1)}
        if kind == "writer":
            result["text"] = doc.getText().getString()
        elif kind == "calc":
            result["selection"] = controller.getSelection().AbsoluteName
            result["values"] = doc.getSheets().getByIndex(0).getCellRangeByName("A1:B2").getDataArray()
        elif kind in ("draw", "impress"):
            result["page"] = controller.getCurrentPage().getName()
            result["pages"] = [doc.getDrawPages().getByIndex(i).getName()
                               for i in range(doc.getDrawPages().getCount())]
        elif kind == "math":
            result["formula"] = doc.Formula
        elif kind == "base":
            result["database_url"] = doc.DataSource.URL
        return result


    print(json.dumps({"ready": True}), flush=True)
    for command in sys.stdin:
        command = command.strip()
        if command == "end":
            break
        try:
            if command != "read":
                prepare(command)
            response = state()
        except Exception as exc:
            # No data from another profile is available to this process.
            response = {"error": type(exc).__name__ + ": " + str(exc)[:300]}
        print(json.dumps(response, ensure_ascii=True), flush=True)
