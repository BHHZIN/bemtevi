//! Window/monitor/process helpers (Win32): monitors, foreground window, z-order list, elevation.

use std::collections::HashMap;
use std::ffi::c_void;
use std::sync::{Mutex, OnceLock};

use serde_json::{json, Value};
use windows_sys::Win32::Foundation::{CloseHandle, FreeLibrary, HWND, LPARAM, RECT};
use windows_sys::Win32::Graphics::Gdi::{
    EnumDisplayDevicesW, EnumDisplayMonitors, GetMonitorInfoW, DISPLAY_DEVICEW, HMONITOR,
    MONITORINFOEXW,
};
use windows_sys::Win32::Security::{GetTokenInformation, TokenElevation, TOKEN_ELEVATION, TOKEN_QUERY};
use windows_sys::Win32::System::Threading::{
    GetCurrentProcess, GetCurrentProcessId, OpenProcess, OpenProcessToken, QueryFullProcessImageNameW,
    PROCESS_QUERY_LIMITED_INFORMATION,
};
use windows_sys::Win32::UI::HiDpi::{
    SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    BringWindowToTop, EnumWindows, GetClassNameW, GetForegroundWindow, GetWindowRect,
    GetWindowTextLengthW, GetWindowTextW, GetWindowThreadProcessId, IsIconic, IsWindowVisible,
    SetForegroundWindow, ShowWindow, SW_RESTORE,
};

pub fn enable_dpi_awareness() {
    static ONCE: OnceLock<()> = OnceLock::new();
    ONCE.get_or_init(|| unsafe {
        let ok = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        if ok == 0 {
            // Older builds: PROCESS_PER_MONITOR_DPI_AWARE via shcore.
            #[cfg(target_os = "windows")]
            {
                let lib = windows_sys::Win32::System::LibraryLoader::LoadLibraryA(b"shcore.dll\0".as_ptr());
                if !lib.is_null() {
                    let f = windows_sys::Win32::System::LibraryLoader::GetProcAddress(
                        lib,
                        b"SetProcessDpiAwareness\0".as_ptr(),
                    );
                    if let Some(f) = f {
                        let func: unsafe extern "system" fn(i32) -> i32 = std::mem::transmute(f);
                        let _ = func(2);
                    }
                    FreeLibrary(lib);
                }
            }
        }
    });
}

pub fn virtual_screen() -> (i32, i32, i32, i32) {
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GetSystemMetrics, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
        SM_YVIRTUALSCREEN,
    };
    unsafe {
        (
            GetSystemMetrics(SM_XVIRTUALSCREEN),
            GetSystemMetrics(SM_YVIRTUALSCREEN),
            GetSystemMetrics(SM_CXVIRTUALSCREEN).max(1),
            GetSystemMetrics(SM_CYVIRTUALSCREEN).max(1),
        )
    }
}

pub fn cursor_pos() -> (i32, i32) {
    crate::capture::cursor_pos()
}

// ---------------------------------------------------------------------------
// Monitors
// ---------------------------------------------------------------------------

pub fn monitors() -> Vec<Value> {
    struct Acc {
        out: Vec<Value>,
    }
    unsafe extern "system" fn cb(hmon: HMONITOR, _hdc: *mut c_void, _rc: *mut RECT, data: LPARAM) -> i32 {
        let acc = &mut *(data as *mut Acc);
        let mut mi: MONITORINFOEXW = std::mem::zeroed();
        mi.monitorInfo.cbSize = std::mem::size_of::<MONITORINFOEXW>() as u32;
        if GetMonitorInfoW(hmon, &mut mi.monitorInfo as *mut _ as *mut _) != 0 {
            let r = mi.monitorInfo.rcMonitor;
            let device = String::from_utf16_lossy(
                &mi.szDevice[..mi.szDevice.iter().position(|&c| c == 0).unwrap_or(32)],
            );
            let mut name = String::new();
            let mut dd: DISPLAY_DEVICEW = std::mem::zeroed();
            dd.cb = std::mem::size_of::<DISPLAY_DEVICEW>() as u32;
            if EnumDisplayDevicesW(mi.szDevice.as_ptr(), 0, &mut dd, 0) != 0 {
                let end = dd.DeviceString.iter().position(|&c| c == 0).unwrap_or(128);
                name = String::from_utf16_lossy(&dd.DeviceString[..end]);
            }
            let primary = (mi.monitorInfo.dwFlags & 1) != 0; // MONITORINFOF_PRIMARY
            acc.out.push(json!({
                "left": r.left, "top": r.top, "width": r.right - r.left, "height": r.bottom - r.top,
                "is_primary": primary,
                "name": if name.is_empty() { device.clone() } else { name },
                "device": device,
            }));
        }
        1
    }
    let mut acc = Acc { out: Vec::new() };
    unsafe {
        EnumDisplayMonitors(std::ptr::null_mut(), std::ptr::null(), Some(cb), &mut acc as *mut Acc as LPARAM);
    }
    // primary first, stable otherwise
    acc.out.sort_by_key(|m| if m["is_primary"].as_bool().unwrap_or(false) { 0 } else { 1 });
    if acc.out.is_empty() {
        let (vx, vy, vw, vh) = virtual_screen();
        acc.out.push(json!({"left": vx, "top": vy, "width": vw, "height": vh, "is_primary": true, "name": "virtual", "device": ""}));
    }
    acc.out
}

// ---------------------------------------------------------------------------
// Process helpers
// ---------------------------------------------------------------------------

fn name_cache() -> &'static Mutex<HashMap<u32, String>> {
    static CACHE: OnceLock<Mutex<HashMap<u32, String>>> = OnceLock::new();
    CACHE.get_or_init(|| Mutex::new(HashMap::new()))
}

pub fn process_name(pid: u32) -> String {
    if pid == 0 {
        return "?".into();
    }
    if let Ok(c) = name_cache().lock() {
        if let Some(n) = c.get(&pid) {
            return n.clone();
        }
    }
    let mut name = String::from("?");
    unsafe {
        let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if !h.is_null() {
            let mut buf = [0u16; 1024];
            let mut size = buf.len() as u32;
            if QueryFullProcessImageNameW(h, 0, buf.as_mut_ptr(), &mut size) != 0 {
                let path = String::from_utf16_lossy(&buf[..size as usize]);
                name = path.rsplit(['\\', '/']).next().unwrap_or(&path).to_string();
            }
            CloseHandle(h);
        }
    }
    if name != "?" {
        if let Ok(mut c) = name_cache().lock() {
            if c.len() > 512 {
                c.clear();
            }
            c.insert(pid, name.clone());
        }
    }
    name
}

pub fn process_elevated(pid: u32) -> Option<bool> {
    if pid == 0 {
        return None;
    }
    unsafe {
        let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if h.is_null() {
            return None;
        }
        let mut tok: windows_sys::Win32::Foundation::HANDLE = std::ptr::null_mut();
        let mut elevated = None;
        if OpenProcessToken(h, TOKEN_QUERY, &mut tok) != 0 {
            let mut elev: TOKEN_ELEVATION = std::mem::zeroed();
            let mut ret: u32 = 0;
            if GetTokenInformation(
                tok,
                TokenElevation,
                &mut elev as *mut _ as *mut c_void,
                std::mem::size_of::<TOKEN_ELEVATION>() as u32,
                &mut ret,
            ) != 0
            {
                elevated = Some(elev.TokenIsElevated != 0);
            }
            CloseHandle(tok);
        }
        CloseHandle(h);
        elevated
    }
}

pub fn self_elevated() -> bool {
    unsafe { process_elevated(GetCurrentProcessId()).unwrap_or(false) }
}

// ---------------------------------------------------------------------------
// Windows
// ---------------------------------------------------------------------------

pub fn window_rect(hwnd: HWND) -> [i32; 4] {
    let mut r = RECT { left: 0, top: 0, right: 0, bottom: 0 };
    unsafe {
        if GetWindowRect(hwnd, &mut r) == 0 {
            return [0, 0, 0, 0];
        }
    }
    [r.left, r.top, r.right, r.bottom]
}

fn window_pid(hwnd: HWND) -> u32 {
    let mut pid: u32 = 0;
    unsafe {
        GetWindowThreadProcessId(hwnd, &mut pid);
    }
    pid
}

fn window_text(hwnd: HWND) -> String {
    unsafe {
        let len = GetWindowTextLengthW(hwnd);
        if len <= 0 {
            return String::new();
        }
        let mut buf = vec![0u16; (len + 1) as usize];
        let n = GetWindowTextW(hwnd, buf.as_mut_ptr(), len + 1);
        if n <= 0 {
            return String::new();
        }
        String::from_utf16_lossy(&buf[..n as usize])
    }
}

fn window_class(hwnd: HWND) -> String {
    let mut buf = [0u16; 256];
    unsafe {
        let n = GetClassNameW(hwnd, buf.as_mut_ptr(), 256);
        if n <= 0 {
            return String::new();
        }
        String::from_utf16_lossy(&buf[..n as usize])
    }
}

fn window_json(hwnd: HWND, _fg: HWND, foreground: bool) -> Value {
    let rect = window_rect(hwnd);
    let title = window_text(hwnd);
    let cls = window_class(hwnd);
    let pid = window_pid(hwnd);
    json!({
        "hwnd": hwnd as usize as i64,
        "title": title,
        "process": process_name(pid),
        "class_name": cls,
        "rect": rect,
        "foreground": foreground,
        "pid": pid,
    })
}

pub fn foreground_window() -> Option<Value> {
    unsafe {
        let hwnd = GetForegroundWindow();
        if hwnd.is_null() {
            return None;
        }
        Some(window_json(hwnd, hwnd, true))
    }
}

pub fn list_windows(limit: usize) -> Vec<Value> {
    struct Acc {
        fg: HWND,
        out: Vec<Value>,
        limit: usize,
    }
    unsafe extern "system" fn cb(hwnd: HWND, data: LPARAM) -> i32 {
        let acc = &mut *(data as *mut Acc);
        if acc.out.len() >= acc.limit {
            return 0; // stop enumeration once we have enough (EnumWindows is z-order top→bottom)
        }
        if IsWindowVisible(hwnd) == 0 {
            return 1;
        }
        let title = window_text(hwnd);
        if title.trim().is_empty() {
            return 1;
        }
        let r = window_rect(hwnd);
        if r[2] - r[0] < 40 || r[3] - r[1] < 30 {
            return 1;
        }
        let cls = window_class(hwnd);
        if matches!(cls.as_str(), "Progman" | "Shell_TrayWnd" | "WorkerW") {
            return 1;
        }
        let pid = window_pid(hwnd);
        acc.out.push(json!({
            "hwnd": hwnd as usize as i64,
            "title": title.trim(),
            "process": process_name(pid),
            "class_name": cls,
            "rect": r,
            "foreground": hwnd == acc.fg,
            "pid": pid,
        }));
        1
    }
    let mut acc = Acc {
        fg: unsafe { GetForegroundWindow() },
        out: Vec::new(),
        limit: limit.max(1),
    };
    unsafe {
        EnumWindows(Some(cb), &mut acc as *mut Acc as LPARAM);
    }
    acc.out
}

/// Best-effort foreground activation (restore if minimized, ALT tap fallback, attach input threads).
pub fn bring_to_front(hwnd: i64) -> bool {
    let h = hwnd as usize as HWND;
    if h.is_null() {
        return false;
    }
    unsafe {
        if IsIconic(h) != 0 {
            ShowWindow(h, SW_RESTORE);
        }
        let mut ok = SetForegroundWindow(h) != 0;
        if !ok {
            // Tap ALT to unlock SetForegroundWindow.
            let user32 = windows_sys::Win32::System::LibraryLoader::GetModuleHandleA(b"user32.dll\0".as_ptr());
            if !user32.is_null() {
                let f = windows_sys::Win32::System::LibraryLoader::GetProcAddress(user32, b"keybd_event\0".as_ptr());
                if let Some(f) = f {
                    let kb: unsafe extern "system" fn(u8, u8, u32, usize) = std::mem::transmute(f);
                    kb(0x12, 0, 0, 0);
                    kb(0x12, 0, 2, 0);
                }
            }
            ok = SetForegroundWindow(h) != 0;
        }
        if !ok {
            let fg = GetForegroundWindow();
            let cur_tid = windows_sys::Win32::System::Threading::GetCurrentThreadId();
            let fg_tid = if !fg.is_null() { GetWindowThreadProcessId(fg, std::ptr::null_mut()) } else { 0 };
            let tgt_tid = GetWindowThreadProcessId(h, std::ptr::null_mut());
            let user32 = windows_sys::Win32::System::LibraryLoader::GetModuleHandleA(b"user32.dll\0".as_ptr());
            if !user32.is_null() {
                if let Some(f) = windows_sys::Win32::System::LibraryLoader::GetProcAddress(user32, b"AttachThreadInput\0".as_ptr()) {
                    let attach: unsafe extern "system" fn(u32, u32, i32) -> i32 = std::mem::transmute(f);
                    attach(cur_tid, fg_tid, 1);
                    attach(cur_tid, tgt_tid, 1);
                    BringWindowToTop(h);
                    let _ = SetForegroundWindow(h);
                    attach(cur_tid, fg_tid, 0);
                    attach(cur_tid, tgt_tid, 0);
                }
            }
        }
        // Wait up to ~0.5 s for it to actually become foreground.
        let t0 = std::time::Instant::now();
        while t0.elapsed().as_secs_f64() < 0.5 {
            if GetForegroundWindow() == h {
                return true;
            }
            std::thread::sleep(std::time::Duration::from_millis(15));
        }
        GetForegroundWindow() == h
    }
}

#[allow(dead_code)]
pub fn current_pid() -> u32 {
    unsafe { GetCurrentProcessId() }
}

#[allow(dead_code)]
pub fn current_process() -> windows_sys::Win32::Foundation::HANDLE {
    unsafe { GetCurrentProcess() }
}
