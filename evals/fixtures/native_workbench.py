"""Native controls for the Windows benchmark. All state is synthetic, in process and local."""
from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

if __name__ == "__main__":
    import win32api as api
    import win32con as c
    import win32gui as g

    from bemtevi.core.winapi import enable_dpi_awareness

    enable_dpi_awareness()
    OUTPUT = Path(sys.argv[1]).resolve()
    TASK = sys.argv[2]
    USER = ctypes.windll.user32
    INSTANCE = api.GetModuleHandle(None)
    CLASS = 'BtvBenchWindow'
    TITLES = {
        'toolbar': 'Atlas   /   Channel monitor',
        'decimal': 'Gauge   /   Pressure calibration',
        'dialog': 'Orbit   /   Batch review',
        'resize': 'Archive   /   Inventory',
        'toggle': 'Studio   /   Export settings',
        'noop': 'Relay   /   Offline station',
    }
    state = dict(channel='North', committed=False, saves=0, presses=0, page=1, dialog_open=False)
    controls = {}
    main = 0
    child = 0
    fonts = []
    refs = []


    def record(event):
        data = dict(state, event=event, ts=time.monotonic())
        with (OUTPUT/'state.jsonl').open('a', encoding='utf8') as f:
            f.write(json.dumps(data, ensure_ascii=True)+'\n')


    def font(size, bold=False):
        f = g.LOGFONT()
        f.lfFaceName = 'Segoe UI'
        f.lfHeight = -size
        f.lfWeight = 650 if bold else 400
        handle = g.CreateFontIndirect(f)
        fonts.append(handle)
        return handle


    def add(kind, name, code, rect, style=0, parent=None, size=18, bold=False):
        box = g.CreateWindowEx(c.WS_EX_CLIENTEDGE if kind == 'Edit' else 0, kind, name,
                               c.WS_VISIBLE | c.WS_CHILD | style, *rect, parent or main, code, INSTANCE, None)
        g.SendMessage(box, c.WM_SETFONT, font(size, bold), 1)
        controls[code] = box
        return box


    def button(name, code, x, y, w=180, parent=None):
        return add('Button', name, code, (x, y, w, 44), c.WS_TABSTOP | c.BS_PUSHBUTTON, parent)


    def text(name, code, x, y, w=570, size=18, bold=False, parent=None):
        return add('Static', name, code, (x, y, w, 34), parent=parent, size=size, bold=bold)


    def label(code, value):
        g.SetWindowText(controls[code], value)


    def status(value):
        label(110, value)


    def toolbar():
        # The toolbar and its host panel have exactly the same window bounds.
        ctypes.windll.comctl32.InitCommonControls()
        host = add(CLASS, 'Zones', 345, (42, 132, 640, 50))
        bar = add('ToolbarWindow32', '', 346, (0, 0, 640, 50), 0x0800 | 0x1000 | 0x0040, host)

        class Tool(ctypes.Structure):
            _fields_ = [('bitmap', ctypes.c_int), ('id', ctypes.c_int), ('state', ctypes.c_ubyte),
                        ('style', ctypes.c_ubyte), ('pad', ctypes.c_ubyte*6),
                        ('data', ctypes.c_size_t), ('name', ctypes.c_ssize_t)]

        def msg(offset, arg=0, ptr=0):
            return USER.SendMessageW(wintypes.HWND(bar), c.WM_USER + offset, wintypes.WPARAM(arg), wintypes.LPARAM(ptr))

        msg(30, ctypes.sizeof(Tool))
        names = [ctypes.create_unicode_buffer(s) for s in ('North', 'East', 'South', 'West')]
        refs.extend(names)
        buttons = (Tool*4)()
        for i, name in enumerate(names):
            b = buttons[i]
            b.bitmap = -2
            b.id = 601+i
            b.state = 4
            b.style = 0x40
            b.name = ctypes.addressof(name)
        msg(31, 0, (42 << 16) | 145)
        if not msg(68, 4, ctypes.addressof(buttons)):
            raise RuntimeError('Unable to create the native toolbar')
        msg(33)
        g.SetWindowPos(host, 0, 42, 132, 640, g.GetWindowRect(bar)[3]-g.GetWindowRect(bar)[1],
                       c.SWP_NOACTIVATE | c.SWP_NOZORDER)
        text('Selected channel', 301, 42, 225)
        text('North', 302, 42, 262, size=24, bold=True)
        button('Save selection', 303, 42, 332, 205)


    def secondary():
        global child
        x, y, _, _ = g.GetWindowRect(main)
        child = g.CreateWindowEx(c.WS_EX_DLGMODALFRAME, CLASS, 'Review batch',
                                 c.WS_CAPTION | c.WS_SYSMENU | c.WS_POPUP, x+145, y+124, 500, 258, main, 0, INSTANCE, None)
        text('Batch 47', 521, 28, 24, 400, size=23, bold=True, parent=child)
        text('Choose a destination.', 522, 28, 74, 400, parent=child)
        button('Hold', 523, 28, 126, 130, child)
        button('Review', 524, 171, 126, 130, child)
        button('Cancel', 525, 314, 126, 130, child)
        g.EnableWindow(main, False)
        g.ShowWindow(child, c.SW_SHOWNORMAL)
        g.UpdateWindow(child)
        state['dialog_open'] = True
        record('shown')


    def dismiss(result):
        global child
        state['dialog_open'] = False
        g.EnableWindow(main, True)
        h, child = child, 0
        g.DestroyWindow(h)
        if result:
            state['destination'] = result
            label(314, result)
            status('Pending changes')
        record('closed')


    def execute(code):
        if code in range(601, 605):
            value = ('North', 'East', 'South', 'West')[code-601]
            state.update(channel=value, committed=False)
            label(302, value)
            status('Pending changes')
        elif code == 312 and not child:
            secondary()
        elif code in (523, 524, 525) and child:
            dismiss({523: 'Hold', 524: 'Review', 525: ''}[code])
        elif code == 321 and state['page'] == 1:
            state.update(page=2)
            g.ShowWindow(controls[321], c.SW_HIDE)
            g.SetWindowPos(main, 0, 120, 150, 875, 546, c.SWP_NOZORDER | c.SWP_NOACTIVATE)
            label(109, 'Inventory   /   Item 52')
            text('Storage bin', 322, 43, 157, 160)
            add('Edit', 'A04', 323, (215, 152, 365, 40), c.WS_TABSTOP | c.ES_AUTOHSCROLL)
            button('Save item', 324, 625, 346, 189)
            status('Editing')
        elif code in (330, 331, 332):
            state.update(options=[bool(g.SendMessage(controls[k], c.BM_GETCHECK, 0, 0)) for k in (330, 331, 332)])
            status('Pending changes')
        elif code == 340:
            # Native button handles the click but the requested state never changes.
            state['presses'] += 1
        elif code in (303, 308, 315, 324, 333):
            if code == 308:
                state.update(low=g.GetWindowText(controls[305]), high=g.GetWindowText(controls[307]))
            if code == 324:
                state.update(bin=g.GetWindowText(controls[323]))
            state.update(committed=True, saves=state['saves']+1)
            status('Saved')
        else:
            return
        record('button')


    def proc(h, message, wp, lp):
        if message == c.WM_COMMAND and wp >> 16 == 0:
            execute(wp & 65535)
            return 0
        if message == c.WM_CLOSE and h == child:
            dismiss('')
            return 0
        if message == c.WM_DESTROY and h == main:
            g.PostQuitMessage(0)
            return 0
        return g.DefWindowProc(h, message, wp, lp)


    def build():
        global main
        cls = g.WNDCLASS()
        cls.lpszClassName = CLASS
        cls.hInstance = INSTANCE
        cls.lpfnWndProc = proc
        cls.hbrBackground = c.COLOR_BTNFACE+1
        g.RegisterClass(cls)
        main = g.CreateWindowEx(0, CLASS, TITLES[TASK], c.WS_OVERLAPPEDWINDOW,
                                240, 164, 748, 511, 0, 0, INSTANCE, None)
        text('WORKSPACE     /     04', 108, 42, 24, 500, size=14, bold=True)
        text(TITLES[TASK].split('/')[-1].strip(), 109, 42, 57, 630, size=25, bold=True)
        text('Ready', 110, 42, 409, 630, size=16, bold=True)
        if TASK == 'toolbar':
            toolbar()
        elif TASK == 'decimal':
            for y, key, title, initial in [(135, 305, 'Minimum  (bar)', '2.50000'), (207, 307, 'Maximum  (bar)', '8.00000')]:
                text(title, key-1, 42, y+6, 202)
                add('Edit', initial, key, (250, y, 345, 41), c.WS_TABSTOP | c.ES_AUTOHSCROLL)
            button('Save limits', 308, 42, 331, 200)
        elif TASK == 'dialog':
            text('Batch 47   /   18 parts', 311, 42, 134)
            text('Unassigned', 314, 42, 196, size=22, bold=True)
            button('Destination...', 312, 42, 258, 220)
            button('Save batch', 315, 42, 332, 220)
        elif TASK == 'resize':
            text('Item 52     •     Cable, 3 m     •     Bin A04', 320, 42, 134)
            button('Edit item', 321, 42, 228)
        elif TASK == 'toggle':
            for i, label_text in enumerate(('Include labels', 'Include notes', 'Keep colors')):
                add('Button', label_text, 330+i, (42, 121+i*57, 395, 40), c.WS_TABSTOP | c.BS_AUTOCHECKBOX)
            for code in (331, 332):
                g.SendMessage(controls[code], c.BM_SETCHECK, 1, 0)
            state['options'] = [False, True, True]
            button('Save settings', 333, 42, 332, 205)
        elif TASK == 'noop':
            text('Station 9', 341, 42, 136)
            text('OFFLINE', 342, 42, 185, size=23, bold=True)
            button('Connect', 340, 42, 286)
        g.ShowWindow(main, c.SW_SHOWNORMAL)
        g.UpdateWindow(main)
        record('ready')
        (OUTPUT/'ready.json').write_text(json.dumps({'hwnd': main, 'pid': os.getpid()}))
        g.PumpMessages()


    build()
