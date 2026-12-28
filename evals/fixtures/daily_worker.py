"""Application fixture worker. Run only from evals/daily_windows.py."""

import io
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import win32api as wa
import win32con as wc
import win32gui as wg
import win32process as wp
import win32service as ws

from bemtevi.config import Config
from bemtevi.core import background
from bemtevi.core.grammar import parse_line
from bemtevi.core.types import Mode
from bemtevi.core.winapi import enable_dpi_awareness
from bemtevi.core.workspace import window_pixels
from bemtevi.runtime import Runtime

if not __debug__ or not os.environ.get("BENCH_DESK", "").startswith("Bemtevi-QA-"):
    raise RuntimeError("Launch with evals/daily_windows.py")
assets = Path(__file__).parent.resolve()
root = Path(sys.argv[3]).resolve()
scratch = Path(sys.argv[4]).resolve()
hermes_live = sys.argv[1].startswith("hermes-live-")
deepseek_key = os.environ.pop("BENCH_DEEPSEEK_KEY", "")
log = (root / (sys.argv[1] + ".log")).open("w", encoding="utf8", buffering=1)
sys.stdout = sys.stderr = log


def guard_station():
    current = ws.GetThreadDesktop(wa.GetCurrentThreadId())
    assert ws.GetUserObjectInformation(current, wc.UOI_NAME) == os.environ["BENCH_DESK"]
    active = ws.OpenInputDesktop(0, False, wc.DESKTOP_READOBJECTS)
    try:
        assert ws.GetUserObjectInformation(active, wc.UOI_NAME) != os.environ["BENCH_DESK"]
    finally:
        active.CloseDesktop()


guard_station()
enable_dpi_awareness()


def windows_here():
    result = []

    def visitor(h, extra):
        if wg.IsWindowVisible(h) and wg.GetWindowText(h):
            result.append(
                (
                    h,
                    wp.GetWindowThreadProcessId(h)[1],
                    wg.GetClassName(h),
                    wg.GetWindowText(h)[:55],
                    wg.GetWindowRect(h),
                )
            )
        return True

    wg.EnumWindows(visitor, None)
    return result


runid = uuid.uuid4().hex[:9]
profile = scratch / runid
profile.mkdir()


def place(h, x=-1700, y=92, w=1060, ht=760):
    guard_station()
    if wg.GetWindowPlacement(h)[1] == wc.SW_SHOWMAXIMIZED:
        wg.ShowWindow(h, wc.SW_RESTORE)
        time.sleep(0.16)
    wg.SetWindowPos(h, 0, x, y, w, ht, wc.SWP_NOACTIVATE | wc.SWP_SHOWWINDOW)
    time.sleep(0.28)
    print("placed", wg.GetWindowRect(h))


def start_hermes():
    hdir = Path(os.environ["BENCH_HERMES"])
    sys.path.extend([str(hdir), str(hdir.parent / "venv/Lib/site-packages")])
    from tools.computer_use.cua_backend import CuaDriverBackend

    b = CuaDriverBackend()
    b.start()
    return b


def launch(args):
    guard_station()
    si = wp.STARTUPINFO()
    si.lpDesktop = "WinSta0\\" + os.environ["BENCH_DESK"]
    si.dwFlags = wc.STARTF_USESHOWWINDOW
    si.wShowWindow = wc.SW_SHOWNOACTIVATE
    ph, th, pid, tid = wp.CreateProcess(
        str(args[0]),
        subprocess.list2cmdline(args),
        None,
        None,
        False,
        wc.CREATE_UNICODE_ENVIRONMENT,
        None,
        str(root),
        si,
    )
    th.Close()
    return ph


def writer():
    exe = "C:/Program Files/LibreOffice/program/soffice.bin"
    # A new profile must not start the updater on an unattended desktop.
    user = profile / "office/user"
    user.mkdir(parents=True)
    (user / "registrymodifications.xcu").write_text(
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
        '<item oor:path="/org.openoffice.Office.Update/Update">'
        '<prop oor:name="Enabled" oor:op="fuse"><value>false</value></prop>'
        '</item></oor:items>', encoding="utf8"
    )
    cmd = [
        exe,
        "-env:UserInstallation=" + (profile / "office").as_uri(),
        "--norestore",
        "--nologo",
        "--nodefault",
        "--nofirststartwizard",
        "--accept=pipe,name=btv" + runid + ";urp;StarOffice.ComponentContext",
    ]
    ph = launch(cmd)
    end = time.monotonic() + 150
    while time.monotonic() < end:
        if wp.GetExitCodeProcess(ph) != 259:
            print("restart", wp.GetExitCodeProcess(ph))
            time.sleep(0.4)
            ph = launch(cmd)
        # LibreOffice may restart several times on a fresh profile. Only
        # proceed when its own one-use control pipe is present.
        if any(name.endswith("btv" + runid) for name in os.listdir(r"\\.\pipe")):
            return
        time.sleep(0.16)
    raise RuntimeError("LibreOffice did not expose its private pipe")


class Office:
    def __init__(self):
        self.proc = subprocess.Popen(
            [
                "C:/Program Files/LibreOffice/program/python.exe",
                str(assets / "daily_office.py"),
                "btv" + runid,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not json.loads(self.proc.stdout.readline())["ready"]:
            raise RuntimeError("LibreOffice did not start")

    def ask(self, cmd):
        print(cmd, file=self.proc.stdin, flush=True)
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("LibreOffice readback unavailable. Discard the incomplete run.")
        return json.loads(line)


def getwin(match):
    # Document identity comes from the fixture, never the enumeration order.
    hwnd = o.ask("read")[match.lower() + "_hwnd"]
    if not any(w[0] == hwnd and w[2] == "SALFRAME" and match in w[3] for w in windows_here()):
        raise RuntimeError("Office document and window do not match")
    return hwnd


def edge():
    exe = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
    page = profile / "local.html"
    shutil.copyfile(assets / ("daily_move.html" if sys.argv[1] == "relayout" else "daily_form.html"), page)
    cmd = [
        exe,
        "--app=" + page.as_uri(),
        "--user-data-dir=" + str(profile / "Edge"),
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-features=Translate",
        "--disable-sync",
        "--disable-extensions",
        "--disable-gpu",
        "--window-position=-1620,104",
        "--window-size=960,740",
        "--force-device-scale-factor=1",
        "--force-renderer-accessibility",
    ]
    si = wp.STARTUPINFO()
    si.lpDesktop = "WinSta0\\" + os.environ["BENCH_DESK"]
    ph, th, pid, tid = wp.CreateProcess(
        exe,
        subprocess.list2cmdline(cmd),
        None,
        None,
        False,
        wc.CREATE_UNICODE_ENVIRONMENT,
        None,
        str(root),
        si,
    )
    for _ in range(140):
        targets = [w for w in windows_here() if "Bemtevi QA" in w[3]]
        if targets:
            break
        time.sleep(0.1)
    time.sleep(1)
    print("apps", windows_here(), "code", wp.GetExitCodeProcess(ph))
    return targets[0][0]


TYPING = "Reunião às 15h na sala 2"


def handle(title):
    return next(w[0] for w in windows_here() if title in w[3])


def check_target(hwnd):
    guard_station()
    assert hwnd in [x[0] for x in windows_here()]
    assert wp.GetWindowThreadProcessId(hwnd)[1] in allowed


def new_session(h):
    check_target(h)
    cfg = Config({"desktop": {"workspace": f"hwnd:{h}", "workspace_input": "messages"}})
    runtime = Runtime(cfg, headless=True, no_hooks=True)
    assert runtime.desktop.detached
    return runtime


def execute(h, engine, commands):
    guard_station()
    check_target(h)
    wrect = wg.GetWindowRect(h)
    width, height = wrect[2] - wrect[0], wrect[3] - wrect[1]
    receipts = []
    refusal = None
    t0 = time.perf_counter()
    if engine == "hermes":
        cap = b.capture(
            mode="som",
            app="soffice" if wg.GetClassName(h) == "SALFRAME" else "msedge",
            pid=wp.GetWindowThreadProcessId(h)[1],
            window_id=h,
        )
        assert cap.width and cap.height
        origin_x = (width - cap.width) / 2
        origin_y = max(0, height - cap.height - 8)
        print("capture", cap.width, cap.height, len(cap.elements))
    else:
        obs = clients[h].observe(include_elements=True, include_image=True)
        print("capture", obs.image_size, len(obs.elements), obs.capture_ms, obs.uia_ms)
    t1 = time.perf_counter()
    for line in commands:
        check_target(h)
        cmd = parse_line(line)
        if engine == "hermes":
            if cmd.kind == "click":
                r = b.click(
                    x=round(cmd.args["x"] - origin_x),
                    y=round(cmd.args["y"] - origin_y),
                    delivery_mode="background",
                )
            elif cmd.kind == "type":
                r = b.type_text(cmd.args["text"], delivery_mode="background")
            elif cmd.kind == "press":
                r = b.key(cmd.args["keys"], delivery_mode="background")
            else:
                raise ValueError(line)
            message = str(r.message).split(" (background")[0][:145]
        else:
            _, r = clients[h].executor.execute(cmd, obs, Mode.REVIEW)
            message = r.detail
        receipts.append([cmd.kind, r.ok])
        print(engine, line[:19], r.ok, message[:145])
        if not r.ok:
            refusal = (
                "confirmation"
                if "confirma" in message.lower()
                else "unsupported-background"
                if "not available" in message
                else "rejected"
            )
            break
    t2 = time.perf_counter()
    return {
        "action_ms": round((t2 - t1) * 1000, 1),
        "observe_ms": round((t1 - t0) * 1000, 1),
        "receipts": receipts,
        "refusal": refusal,
    }


def autonomous(h, task, engine, i):
    if hermes_live:
        from daily_hermes import run_trial

        outcome = run_trial(h, task, engine, i, scratch, deepseek_key, check_target)
        print("Hermes DeepSeek", task, engine, outcome)
        return outcome
    from daily_terra import Trial

    trial = Trial(engine, h, clients[h], b, check_target)
    outcome = trial.run(task, scratch / f"{engine}-{task}-{i}")
    print("Terra", task, engine, outcome)
    if not outcome["trace"] and not outcome["cli_ok"]:
        raise RuntimeError("Codex failed before observing. Check CLI login, quota and model.")
    return outcome


def finish_scratch_trial(hwnd):
    """Only after scoring. Never discard edits outside the disposable workbook."""
    from bemtevi.core.documents import calc_location
    from bemtevi.core.uia import enumerate_bound_elements

    for attempt in range(5):
        check_target(hwnd)
        assert hwnd == getwin("Calc") and background._focused_hwnd(hwnd)
        elements = enumerate_bound_elements(hwnd, max_elements=180)
        current = calc_location(elements)
        expected = o.ask("read")["cell"].rsplit(".", 1)[-1].replace("$", "")
        if current == expected:
            return
        cancel = [e for e in elements if e.role == "ButtonControl" and e.name == "Cancel"]
        if current and len(cancel) == 1 and background._point_on_window(hwnd, *cancel[0].center):
            background.click_background(hwnd, *cancel[0].center, patterns=False)
        elif current and attempt < 2:
            background.press_background(hwnd, "esc")
        time.sleep(.4)
    raise RuntimeError("Scratch editor did not return to the selected cell")


def off_trial(task, engine, i):
    kind = "sheet" if task == "accept" else task
    terra = sys.argv[1] in ("terra-office", "hermes-live-office")
    if terra and task == "sheet":
        kind = "cell"  # Start on A1. Terra must find the destination.
    if kind in ("cell","sheet"):
        if sys.argv[1] in ("workbooks", "documents", "terra-office", "hermes-live-office"):
            o.ask("new-"+kind)
        else:
            # Cancel a previous incomplete edit on our own scratch sheet. No
            # system keys or shared clipboard. Reset is outside the timer.
            calc_hwnd=getwin("Calc")
            check_target(calc_hwnd)
            if not background.press_background(calc_hwnd,"esc")[0]:
                raise RuntimeError("Unable to reset cell editor")
            time.sleep(.2)
    o.ask("fresh-bold" if terra and kind == "bold" else kind)
    h = getwin("Writer" if task in ("writer", "bold") else "Calc")
    place(h)
    # UNO can report a selected cell before VCL has finished loading its
    # window. Apply the same settling interval to both adapters before timing.
    time.sleep(1.0)
    before = o.ask("read")
    print("setup", task, engine, before)
    if kind == "sheet":
        assert before["c2"] == "" and before["cell"].endswith("$C$2")
    if kind == "cell":
        assert before["cell"].endswith("$A$1")
    if kind == "writer":
        assert before["text"] == "Pauta: "
    if kind == "bold":
        assert before["bold"] == 100 and before["selected"] == "Pauta: "
    if terra:
        window_pixels(h, wg.GetWindowRect(h)).save(root / f"{engine}-{task}-{i}-before.png")
    clients[h] = new_session(h)
    tasks = {
        "writer": (['type "' + TYPING + '"'], lambda x: x["text"] == "Pauta: " + TYPING),
        "sheet": (['type "=A2*B2"', "press enter"], lambda x: x["c2"] == "=A2*B2" and x["result"] == 210),
        "accept": (['type "=A2*B2"', "click 228 148"], lambda x: x["c2"] == "=A2*B2" and x["result"] == 210),
        "bold": (["click 529 111"], lambda x: x["bold"] > 120),
        "cell": (["click 244 211"], lambda x: x["cell"].endswith("$C$2")),
    }
    actions, grade = tasks[task]
    if terra and task == "sheet":
        def grade(x):
            return x["c2"].upper().replace(" ", "") in ("=A2*B2", "=B2*A2") and x["result"] == 210
    if terra and task == "bold":
        def grade(x):
            return x["text"] == "Pauta: " and x["bold"] > 120
    r = autonomous(h, task, engine, i) if terra else execute(h, engine, actions)
    end = time.perf_counter() + 1.2
    result = o.ask("read")
    while not grade(result) and time.perf_counter() < end:
        time.sleep(0.04)
        result = o.ask("read")
    result = o.ask("audit")
    assert result["retired_intact"], "Another workbook was modified"
    print("office", task, engine, i, grade(result), result)
    shot(h, task, engine, i, failed=not grade(result))
    clients[h].stop()
    return {**r, "task": task, "engine": engine, "verified": grade(result), "state": result, "trial": i}


def shot(h, task, engine, i, failed=False):
    if i == 1 or failed:
        check_target(h)
        time.sleep(0.12)
        window_pixels(h, wg.GetWindowRect(h)).save(root / f"{engine}-{task}-{i}.png")


def runs(names, fn):
    results = []
    case = os.environ.get("BENCH_CASE")
    if case:
        assert case in names
        names = [case]
    for i in range(1, int(sys.argv[2]) + 1):
        for j, task in enumerate(names):
            order = ["bemtevi", "hermes"]
            if ((i + j) % 2 == 0) != (os.environ["BENCH_REVERSE"] == "1"):
                order.reverse()
            for engine in order:
                guard_station()
                results.append(fn(task, engine, i))
                (root / (sys.argv[1] + ".json")).write_text(json.dumps(results, indent=2))
                if sys.argv[1] in ("documents", "terra-office", "hermes-live-office") and task in ("sheet", "accept"):
                    finish_scratch_trial(getwin("Calc"))


def web_trial(task, engine, i):
    check_target(h)
    x, y, r, bottom = wg.GetWindowRect(h)
    assert (r - x, bottom - y) == (1060, 760)
    ok, _ = background.click_background(h, x + 972, y + 70, patterns=False)
    time.sleep(0.25)
    assert ok and wg.GetWindowText(h) == "Bemtevi QA"
    terra = sys.argv[1] in ("terra-edge", "hermes-live-edge")
    day = 16 if terra else [18, 9, 26, 16, 23][(i - 1) % 5]
    actions, expected = {
        "contact": (
            ["click 133 178", 'type "João Prado"', "click 353 179", 'type "São Luís"', "click 581 177"],
            "Contato João Prado/São Luís",
        ),
        "orders": (["click 93 323", "click 209 321", "click 350 323"], "Conferido 72"),
        "calendar": ([f"click {64 + 33 * (day - 1)} 464", "click 112 509"], f"Agendado {day}"),
    }[task]
    r = autonomous(h, task, engine, i) if terra else execute(h, engine, actions)
    end = time.perf_counter() + 1.2
    while time.perf_counter() < end and wg.GetWindowText(h) == "Bemtevi QA" and (terra or r["receipts"][-1][1]):
        time.sleep(0.025)
    title = wg.GetWindowText(h)
    print("browser", engine, task, i, title, expected == title)
    shot(h, task, engine, i)
    return {**r, "task": task, "engine": engine, "verified": title == expected, "state": title, "trial": i}


if sys.argv[1] == "pointer":
    from PIL import Image

    from bemtevi.core.desktop import WindowsDesktop
    from bemtevi.core.overlay import NullHUD
    from bemtevi.core.workspace_pointer import pointer_sprite
    from bemtevi.mcp_server import _attach_pointer

    h = edge()
    place(h)
    allowed = {wp.GetWindowThreadProcessId(h)[1]}
    rt = Runtime(Config(), desktop=WindowsDesktop(), no_hooks=True, hud=NullHUD())
    _attach_pointer(rt)
    pointer = rt.desktop.mcp_pointer
    try:
        sample = new_session(h)
        obs = sample.observe()
        sample.stop()
        for command in ("move 135 178", "move 370 179"):
            check_target(h)
            _, result = rt.executor.execute(parse_line(command), obs, Mode.REVIEW, background=True)
            assert result.ok, result.detail
            time.sleep(.12)
            x, y = pointer.rendered
            assert wg.IsWindowVisible(pointer.hwnd)
            flags = wg.GetWindowLong(pointer.hwnd, wc.GWL_EXSTYLE)
            assert flags & wc.WS_EX_NOACTIVATE and flags & wc.WS_EX_TRANSPARENT
            assert background._point_on_window(h, x, y)
            assert wg.GetForegroundWindow() != pointer.hwnd
            print("pointer visible, nonactivating, click-through", x, y, pointer.frames)
        assert pointer.frames >= 2
        from bemtevi.core.annotations import CURSOR_HX, CURSOR_HY

        # PrintWindow excludes the overlay. Recompose the same sprite for the documentation.
        preview = Image.open(io.BytesIO(obs.image)).convert("RGBA")
        preview.alpha_composite(pointer_sprite(), (370 - CURSOR_HX, 179 - CURSOR_HY))
        preview.save(root / "pointer-preview.png")
    finally:
        rt.stop()
    assert not pointer.hwnd
    print("POINTER TEST PASSED")
elif sys.argv[1] == "pending":
    from bemtevi.core.documents import calc_location

    writer()
    o = Office()
    time.sleep(.6)
    first = getwin("Calc")
    allowed = {wp.GetWindowThreadProcessId(first)[1]}
    o.ask("sheet")
    place(first)
    time.sleep(1)
    clients = {first: new_session(first)}
    result = execute(first, "bemtevi", ['type "=A2*B2"'])
    assert result["receipts"] == [["type", True]]
    assert o.ask("read")["c2"] == ""
    o.ask("new-cell")
    second = getwin("Calc")
    assert first != second
    place(second)
    time.sleep(1)
    clients[second] = new_session(second)
    obs = clients[second].observe()
    assert calc_location(obs.elements) == ""
    for line in ("click 244 211", 'type "Teste"', "press enter"):
        check_target(second)
        _, r = clients[second].executor.execute(parse_line(line), obs, Mode.REVIEW)
        assert not r.ok and "sem endereço" in r.detail, r.detail
        print(line.split()[0], "blocked", r.detail)
    state = o.ask("audit")
    assert state["retired_intact"] and state["cell"].endswith("$A$1") and not state["c2"]
    for rt in clients.values():
        rt.stop()
    print("PENDING EDIT TEST PASSED")
elif sys.argv[1] in ("office","workbooks","documents","terra-office","hermes-live-office"):
    writer()
    o = Office()
    time.sleep(0.6)
    allowed = {wp.GetWindowThreadProcessId(getwin("Writer"))[1]}
    clients = {}
    b = None if hermes_live else start_hermes()
    try:
        tasks = ["writer", "bold", "sheet"] if sys.argv[1] in ("terra-office", "hermes-live-office") else ["writer", "bold", "cell", "sheet", "accept"]
        runs(tasks, off_trial)
    finally:
        if b is not None:
            b.stop()
elif sys.argv[1] in ("edge", "terra-edge", "vision-check", "hermes-live-edge"):
    h = edge()
    place(h)
    allowed = {wp.GetWindowThreadProcessId(h)[1]}
    clients = {h: new_session(h)}
    b = None if hermes_live else start_hermes()
    try:
        if sys.argv[1] == "vision-check":
            import base64

            from daily_terra import Trial

            for engine in ("hermes", "bemtevi"):
                trial = Trial(engine, h, clients[h], b, check_target)
                img = trial.call(None)
                print(engine, img["text"], img["mime"])
                (root / f"{engine}-vision.png").write_bytes(base64.b64decode(img["image"]))
        else:
            runs(["orders", "contact", "calendar"] if sys.argv[1] in ("terra-edge", "hermes-live-edge") else ["contact", "orders", "calendar"], web_trial)
    finally:
        if b is not None:
            b.stop()
        clients[h].stop()
elif sys.argv[1] == "dialog":
    exe = scratch / "DialogProbe.exe"
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run(
        [
            str(compiler),
            "/nologo",
            "/target:winexe",
            "/out:" + str(exe),
            "/r:System.Drawing.dll",
            "/r:System.Windows.Forms.dll",
            str(assets / "DialogProbe.cs"),
        ],
        check=True,
    )
    ph = launch([str(exe)])
    for _ in range(110):
        entries = [w for w in windows_here() if w[3] == "Bemtevi dialog QA"]
        if entries:
            break
        time.sleep(0.05)
    h = entries[0][0]
    allowed = {wp.GetWindowThreadProcessId(h)[1]}
    place(h, ht=350, w=700)
    rt = new_session(h)
    obs = rt.observe()
    print("elements", [(e.id, e.role, e.name, e.rect) for e in obs.elements])

    def send(cmd):
        check_target(h)
        _, r = rt.executor.execute(parse_line(cmd), obs, Mode.REVIEW)
        print(cmd, r.ok, r.detail)
        return r

    assert send("press ctrl+o").denied
    assert send("click 152 92").denied
    assert wg.GetWindowText(h) == "Bemtevi dialog QA"
    assert send("click 311 92").ok
    time.sleep(0.4)
    obs = rt.observe()
    print(windows_here(), obs.notes)
    assert wg.GetWindowText(h) == "Waiting"
    assert rt.desktop._dialog_visible()
    assert not send("click 491 92").ok
    assert wg.GetWindowText(h) == "Waiting"
    print("DIALOG TEST PASSED")
    rt.stop()
elif sys.argv[1] == "read":
    from bemtevi.core.uia import enumerate_bound_elements, enumerate_window_elements

    h = edge()
    place(h)
    time.sleep(0.7)
    allowed = {wp.GetWindowThreadProcessId(h)[1]}
    output = []
    previous = enumerate_window_elements
    cached = enumerate_bound_elements
    for i in range(int(sys.argv[2]) + 1):
        for read in (cached, previous) if i % 2 else (previous, cached):
            check_target(h)
            t = time.perf_counter()
            elements = read(h, max_elements=120)
            elapsed = round((time.perf_counter() - t) * 1000, 2)
            if i:
                output.append(
                    dict(
                        reader=read.__name__,
                        trial=i,
                        ms=elapsed,
                        count=len(elements),
                        submit=any(e.name == "Confirmar data" for e in elements),
                    )
                )
    (root / "read.json").write_text(json.dumps(output, indent=2))
elif sys.argv[1] == "relayout":
    h = edge()
    place(h)
    time.sleep(0.65)
    allowed = {wp.GetWindowThreadProcessId(h)[1]}
    rt = new_session(h)

    obs = rt.observe()
    el = next(e for e in obs.elements if e.name == "Proceed" and e.role == "ButtonControl")
    guard_station()
    background.click_background(h, -1560, 205, patterns=False)
    time.sleep(0.38)
    print("ref", el.center)
    initial = rt.desktop.validate_element(h, el)
    _, r = rt.executor.execute(parse_line(f"click #{el.id}"), obs, Mode.REVIEW)
    print("stale check", initial, r.ok, r.detail)
    assert not r.ok and not initial
    assert wg.GetWindowText(h) == "Bemtevi QA"
    new = rt.observe()
    el = next(e for e in new.elements if e.name == "Proceed" and e.role == "ButtonControl")
    print("new center", el.center)
    _, r = rt.executor.execute(parse_line(f"click #{el.id}"), new, Mode.REVIEW)
    time.sleep(0.38)
    print("recovered", r.ok, wg.GetWindowText(h))
    assert r.ok and wg.GetWindowText(h) == "right"
    rt.stop()
