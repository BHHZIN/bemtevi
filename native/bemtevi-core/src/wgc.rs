//! Windows.Graphics.Capture (WGC): cached D3D11 frame pools and BGRA readback
//! for monitor capture or one precisely identified window.
//!
//! The legacy monitor path is opt-in: the server uses it when a `capture` request carries
//! `"backend": "wgc"`. Any WGC error is surfaced to the caller, which can fall
//! back to the GDI path in `capture.rs`.
//!
//! Monitor latency model: the frame pool is polled without waiting. When no new frame
//! is ready the last readback is reused (at most one frame interval stale),
//! which keeps p95 close to p50 instead of waiting for the next frame. The
//! staging texture is cached and recreated only when the frame size changes.
//! Window requests instead use a separate exact HWND/PID pool and require a
//! newly rendered frame; callers can fall back to window-scoped PrintWindow.

use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use windows::core::{factory, Interface};
use windows::Graphics::Capture::{
    Direct3D11CaptureFrame, Direct3D11CaptureFramePool, GraphicsCaptureItem, GraphicsCaptureSession,
};
use windows::Graphics::DirectX::Direct3D11::IDirect3DDevice;
use windows::Graphics::DirectX::DirectXPixelFormat;
use windows::Win32::Foundation::{HMODULE, HWND, POINT, RECT};
use windows::Win32::Graphics::Direct3D::{D3D_DRIVER_TYPE_HARDWARE, D3D_FEATURE_LEVEL, D3D_FEATURE_LEVEL_11_0};
use windows::Win32::Graphics::Direct3D11::{
    D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D, D3D11_CPU_ACCESS_READ,
    D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAP_READ, D3D11_MAPPED_SUBRESOURCE, D3D11_SDK_VERSION,
    D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING,
};
use windows::Win32::Graphics::Dxgi::IDXGIDevice;
use windows::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_EXTENDED_FRAME_BOUNDS};
use windows::Win32::Graphics::Gdi::{MonitorFromPoint, MONITOR_DEFAULTTONEAREST, HMONITOR};
use windows::Win32::System::Performance::{QueryPerformanceCounter, QueryPerformanceFrequency};
use windows::Win32::System::WinRT::Direct3D11::{
    CreateDirect3D11DeviceFromDXGIDevice, IDirect3DDxgiInterfaceAccess,
};
use windows::Win32::System::WinRT::Graphics::Capture::IGraphicsCaptureItemInterop;
use windows::Win32::UI::WindowsAndMessaging::{GetWindowRect, GetWindowThreadProcessId, IsIconic, IsWindow, IsWindowVisible};

#[derive(Clone, Copy, PartialEq, Eq)]
enum Source {
    Monitor(isize),
    Window(isize),
}

struct Session {
    device: ID3D11Device,
    context: ID3D11DeviceContext,
    pool: Direct3D11CaptureFramePool,
    session: GraphicsCaptureSession,
    source: Source,
    origin: (i32, i32),
    size: (i32, i32),
    item_size: (i32, i32),
    staging: Option<(ID3D11Texture2D, u32, u32)>,
    last: Option<(Vec<u8>, usize, usize)>,
}

// The server is single-threaded and every use goes through the mutex below.
unsafe impl Send for Session {}

static SESSION: OnceLock<Mutex<Option<Session>>> = OnceLock::new();

fn slot() -> &'static Mutex<Option<Session>> {
    SESSION.get_or_init(|| Mutex::new(None))
}

fn create(source: Source, origin: (i32, i32), size: (i32, i32)) -> Result<Session, String> {
    unsafe {
        let mut device: Option<ID3D11Device> = None;
        let mut context: Option<ID3D11DeviceContext> = None;
        let mut level = D3D_FEATURE_LEVEL::default();
        let levels = [D3D_FEATURE_LEVEL_11_0];
        D3D11CreateDevice(
            None,
            D3D_DRIVER_TYPE_HARDWARE,
            HMODULE::default(),
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,
            Some(&levels),
            D3D11_SDK_VERSION,
            Some(&mut device),
            Some(&mut level),
            Some(&mut context),
        ).map_err(|e| format!("D3D11CreateDevice: {e}"))?;
        let device = device.ok_or("D3D11CreateDevice returned no device")?;
        let context = context.ok_or("D3D11CreateDevice returned no context")?;
        let dxgi: IDXGIDevice = device.cast().map_err(|e| format!("IDXGIDevice: {e}"))?;
        let inspectable = CreateDirect3D11DeviceFromDXGIDevice(&dxgi)
            .map_err(|e| format!("CreateDirect3D11DeviceFromDXGIDevice: {e}"))?;
        let winrt_device: IDirect3DDevice = inspectable.cast().map_err(|e| format!("IDirect3DDevice: {e}"))?;
        let interop = factory::<GraphicsCaptureItem, IGraphicsCaptureItemInterop>()
            .map_err(|e| format!("GraphicsCaptureItem factory: {e}"))?;
        let item: GraphicsCaptureItem = match source {
            Source::Monitor(hmon) => interop.CreateForMonitor(HMONITOR(hmon as *mut std::ffi::c_void))
                .map_err(|e| format!("CreateForMonitor: {e}"))?,
            Source::Window(hwnd) => interop.CreateForWindow(HWND(hwnd as *mut std::ffi::c_void))
                .map_err(|e| format!("CreateForWindow: {e}"))?,
        };
        let sz = item.Size().map_err(|e| format!("GraphicsCaptureItem.Size: {e}"))?;
        let pool = Direct3D11CaptureFramePool::CreateFreeThreaded(
            &winrt_device,
            DirectXPixelFormat::B8G8R8A8UIntNormalized,
            2,
            sz,
        ).map_err(|e| format!("CreateFreeThreaded: {e}"))?;
        let session = pool.CreateCaptureSession(&item).map_err(|e| format!("CreateCaptureSession: {e}"))?;
        if matches!(source, Source::Window(_)) {
            // The independent window image must not include the system pointer.
            session.SetIsCursorCaptureEnabled(false).map_err(|e| format!("SetIsCursorCaptureEnabled: {e}"))?;
        } else {
            let _ = session.SetIsCursorCaptureEnabled(false);
        }
        session.StartCapture().map_err(|e| format!("StartCapture: {e}"))?;
        Ok(Session {
            device,
            context,
            pool,
            session,
            source,
            origin,
            size,
            item_size: (sz.Width, sz.Height),
            staging: None,
            last: None,
        })
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        let _ = self.session.Close();
        let _ = self.pool.Close();
    }
}

/// Grab `(x, y, w, h)` (virtual-screen coords) from the monitor `(l, t, w, h)`
/// as top-down BGRA using WGC.
pub fn grab_bgra(mon: (i32, i32, i32, i32), x: i32, y: i32, w: i32, h: i32) -> Result<Vec<u8>, String> {
    let (ml, mt, mw, mh) = mon;
    if w <= 0 || h <= 0 {
        return Err(format!("região inválida para captura WGC: {w}x{h}"));
    }
    let hmon = unsafe { MonitorFromPoint(POINT { x: ml + mw / 2, y: mt + mh / 2 }, MONITOR_DEFAULTTONEAREST) };
    let hmon = hmon.0 as isize;
    let mut guard = slot().lock().map_err(|_| "wgc: lock envenenado".to_string())?;
    let stale = match guard.as_ref() {
        Some(s) => s.source != Source::Monitor(hmon) || s.origin != (ml, mt) || s.size != (mw, mh),
        None => true,
    };
    if stale {
        *guard = None;
        let s = create(Source::Monitor(hmon), (ml, mt), (mw, mh)).map_err(|e| format!("wgc: {e}"))?;
        *guard = Some(s);
    }
    let s = guard.as_mut().ok_or("wgc: sessão ausente")?;
    refresh(s)?;
    let (full, fw, fh) = s.last.as_ref().ok_or("wgc: sem frame")?;
    Ok(crop(full, *fw, *fh, x - ml, y - mt, w, h))
}

const MAX_WINDOW_PIXELS: usize = 25_000_000;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct WindowTarget {
    hwnd: isize,
    pid: u32,
    rect: [i32; 4],
    visible: Option<[i32; 4]>,
}

fn dimensions(rect: [i32; 4]) -> Option<(usize, usize)> {
    let w = rect[2].checked_sub(rect[0])?;
    let h = rect[3].checked_sub(rect[1])?;
    if !(1..=16384).contains(&w) || !(1..=16384).contains(&h) {
        return None;
    }
    let (w, h) = (w as usize, h as usize);
    (w * h <= MAX_WINDOW_PIXELS).then_some((w, h))
}

fn contained(inner: [i32; 4], outer: [i32; 4]) -> bool {
    inner[0] >= outer[0] && inner[1] >= outer[1] && inner[2] <= outer[2] && inner[3] <= outer[3]
}

fn rect_array(r: RECT) -> [i32; 4] {
    [r.left, r.top, r.right, r.bottom]
}

fn validate_window(hwnd: isize, pid: u32, expected: [i32; 4]) -> Result<WindowTarget, String> {
    if hwnd <= 0 || pid == 0 || dimensions(expected).is_none() {
        return Err("wgc window: invalid exact target or geometry".into());
    }
    unsafe {
        let handle = HWND(hwnd as *mut std::ffi::c_void);
        let mut owner = 0u32;
        let mut bounds = RECT::default();
        if !IsWindow(handle).as_bool() || !IsWindowVisible(handle).as_bool() || IsIconic(handle).as_bool()
            || GetWindowThreadProcessId(handle, Some(&mut owner)) == 0 || owner != pid
            || GetWindowRect(handle, &mut bounds).is_err() || rect_array(bounds) != expected {
            return Err("wgc window: exact window owner or geometry changed".into());
        }
        let mut visible = RECT::default();
        let visible = if DwmGetWindowAttribute(handle, DWMWA_EXTENDED_FRAME_BOUNDS,
            (&mut visible as *mut RECT).cast(), std::mem::size_of::<RECT>() as u32).is_ok() {
            let value = rect_array(visible);
            if dimensions(value).is_some() && contained(value, expected) { Some(value) } else { None }
        } else {
            None
        };
        Ok(WindowTarget { hwnd, pid, rect: expected, visible })
    }
}

struct WindowCache {
    target: WindowTarget,
    session: Session,
}

static WINDOW_SESSION: OnceLock<Mutex<Option<WindowCache>>> = OnceLock::new();

fn window_slot() -> &'static Mutex<Option<WindowCache>> {
    WINDOW_SESSION.get_or_init(|| Mutex::new(None))
}

/// Close a cached window pool when the local binding is released. This cannot
/// close a different currently authorized target.
pub fn release_window(hwnd: isize, pid: u32) {
    if let Ok(mut slot) = window_slot().lock() {
        if slot.as_ref().is_some_and(|cached| cached.target.hwnd == hwnd && cached.target.pid == pid) {
            *slot = None;
        }
    }
}

fn qpc_ticks() -> Result<i64, String> {
    unsafe {
        let mut count = 0i64;
        let mut frequency = 0i64;
        QueryPerformanceCounter(&mut count).map_err(|e| format!("wgc clock: {e}"))?;
        QueryPerformanceFrequency(&mut frequency).map_err(|e| format!("wgc clock: {e}"))?;
        if count < 0 || frequency <= 0 {
            return Err("wgc window: invalid performance clock".into());
        }
        i64::try_from((count as i128 * 10_000_000) / frequency as i128)
            .map_err(|_| "wgc window: invalid capture timestamp".into())
    }
}

fn frame_fits(target: WindowTarget, size: (usize, usize)) -> bool {
    dimensions(target.rect) == Some(size) || target.visible.and_then(dimensions) == Some(size)
}

/// Map the captured content to the exact caller-provided physical window rect.
/// Invisible resize borders may be absent in WGC; pad only known DWM offsets,
/// never rescale or read other windows to manufacture missing pixels.
fn align_window_frame(target: WindowTarget, frame: Vec<u8>, fw: usize, fh: usize) -> Result<Vec<u8>, String> {
    let (w, h) = dimensions(target.rect).ok_or("wgc window: invalid geometry")?;
    if fw == 0 || fh == 0 || fw.checked_mul(fh).and_then(|n| n.checked_mul(4)) != Some(frame.len()) {
        return Err("wgc window: invalid frame buffer".into());
    }
    if (fw, fh) == (w, h) {
        return Ok(frame);
    }
    let visible = target.visible.filter(|rect| dimensions(*rect) == Some((fw, fh)) && contained(*rect, target.rect))
        .ok_or("wgc window: frame geometry cannot be mapped to the exact target")?;
    let x = (visible[0] - target.rect[0]) as usize;
    let y = (visible[1] - target.rect[1]) as usize;
    let mut result = vec![0u8; w * h * 4];
    for row in 0..fh {
        let src = row * fw * 4;
        let dst = ((y + row) * w + x) * 4;
        result[dst..dst + fw * 4].copy_from_slice(&frame[src..src + fw * 4]);
    }
    Ok(result)
}

/// A fresh window frame must have been rendered after this request began.
/// Reuse the GPU session and staging texture, not a previous window screenshot.
/// A quiet/minimized/unsupported target can fail for the caller's PrintWindow
/// fallback. Never capture the monitor as a substitute for a window.
pub fn grab_window_bgra(hwnd: isize, pid: u32, rect: [i32; 4]) -> Result<Vec<u8>, String> {
    let requested_at = qpc_ticks()?;
    let mut slot = window_slot().lock().map_err(|_| "wgc window: lock unavailable".to_string())?;
    let target = match validate_window(hwnd, pid, rect) {
        Ok(target) => target,
        Err(err) => { *slot = None; return Err(err); }
    };
    let stale = slot.as_ref().is_none_or(|cached| cached.target != target);
    if stale {
        *slot = None;
        let (w, h) = dimensions(rect).ok_or("wgc window: invalid geometry")?;
        let session = create(Source::Window(hwnd), (rect[0], rect[1]), (w as i32, h as i32))
            .map_err(|e| format!("wgc window: {e}"))?;
        if session.item_size.0 <= 0 || session.item_size.1 <= 0
            || !frame_fits(target, (session.item_size.0 as usize, session.item_size.1 as usize)) {
            return Err("wgc window: capture item geometry is not the exact target".into());
        }
        *slot = Some(WindowCache { target, session });
    }
    let deadline = Instant::now() + Duration::from_millis(if stale { 900 } else { 75 });
    let cache = slot.as_mut().ok_or("wgc window: capture session unavailable")?;
    let captured = (|| -> Result<Option<Vec<u8>>, String> {
        loop {
            if let Ok(frame) = cache.session.pool.TryGetNextFrame() {
                let timestamp = frame.SystemRelativeTime().map_err(|e| format!("wgc window timestamp: {e}"))?.Duration;
                if timestamp >= requested_at {
                    let size = frame.ContentSize().map_err(|e| format!("wgc window size: {e}"))?;
                    if size.Width <= 0 || size.Height <= 0 || !frame_fits(target, (size.Width as usize, size.Height as usize)) {
                        return Err("wgc window: frame content geometry changed".into());
                    }
                    let (pixels, fw, fh) = read_frame(&mut cache.session, &frame)?;
                    let _ = frame.Close();
                    if (fw, fh) != (size.Width as usize, size.Height as usize) {
                        return Err("wgc window: texture and content geometry differ".into());
                    }
                    return align_window_frame(target, pixels, fw, fh).map(Some);
                }
                let _ = frame.Close();
            }
            if Instant::now() >= deadline {
                return Ok(None);
            }
            std::thread::sleep(Duration::from_millis(4));
        }
    })();
    // Even an otherwise valid result must be discarded after move, resize,
    // title/owner replacement, or a change to the DWM alignment.
    if validate_window(hwnd, pid, rect).ok() != Some(target) {
        *slot = None;
        return Err("wgc window: target changed during capture".into());
    }
    match captured {
        Ok(Some(frame)) => Ok(frame),
        Ok(None) => Err("wgc window: no newly rendered frame".into()),
        Err(err) => { *slot = None; Err(err) }
    }
}

/// Take the newest available frame without waiting; keep the previous one if none.
fn refresh(s: &mut Session) -> Result<(), String> {
    let first = s.last.is_none();
    let deadline = Instant::now() + Duration::from_millis(if first { 1500 } else { 0 });
    loop {
        match s.pool.TryGetNextFrame() {
            Ok(frame) => {
                let sz = frame.ContentSize().map_err(|e| format!("wgc size: {e}"))?;
                if sz.Width > 0 && sz.Height > 0 {
                    let (full, fw, fh) = read_frame(s, &frame)?;
                    s.last = Some((full, fw, fh));
                    return Ok(());
                }
            }
            Err(e) => {
                if s.last.is_none() && Instant::now() >= deadline {
                    return Err(format!("wgc frame: {e:?}"));
                }
            }
        }
        if Instant::now() >= deadline {
            return if s.last.is_some() {
                Ok(())
            } else {
                Err("wgc: nenhum frame em 1,5 s".into())
            };
        }
        std::thread::sleep(Duration::from_millis(8));
    }
}

fn read_frame(s: &mut Session, frame: &Direct3D11CaptureFrame) -> Result<(Vec<u8>, usize, usize), String> {
    unsafe {
        let surface = frame.Surface().map_err(|e| format!("wgc surface: {e}"))?;
        let access: IDirect3DDxgiInterfaceAccess = surface.cast().map_err(|e| format!("wgc cast: {e}"))?;
        let tex: ID3D11Texture2D = access.GetInterface().map_err(|e| format!("wgc texture: {e}"))?;
        let mut desc = D3D11_TEXTURE2D_DESC::default();
        tex.GetDesc(&mut desc);
        if matches!(s.source, Source::Window(_))
            && dimensions([0, 0, i32::try_from(desc.Width).unwrap_or(0), i32::try_from(desc.Height).unwrap_or(0)]).is_none() {
            return Err("wgc window: invalid staging texture dimensions".into());
        }
        let reuse = matches!(&s.staging, Some((_, sw, sh)) if *sw == desc.Width && *sh == desc.Height);
        if !reuse {
            let mut sd = desc;
            sd.Usage = D3D11_USAGE_STAGING;
            sd.BindFlags = 0;
            sd.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
            sd.MiscFlags = 0;
            let mut staging: Option<ID3D11Texture2D> = None;
            s.device
                .CreateTexture2D(&sd, None, Some(&mut staging))
                .map_err(|e| format!("wgc staging: {e}"))?;
            let staging = staging.ok_or("wgc: staging nulo")?;
            s.staging = Some((staging, desc.Width, desc.Height));
        }
        let staging = &s.staging.as_ref().unwrap().0;
        s.context.CopyResource(staging, &tex);
        let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
        s.context
            .Map(staging, 0, D3D11_MAP_READ, 0, Some(&mut mapped))
            .map_err(|e| format!("wgc map: {e}"))?;
        let src = mapped.pData as *const u8;
        let pitch = mapped.RowPitch as usize;
        let (tw, th) = (desc.Width as usize, desc.Height as usize);
        if src.is_null() || pitch < tw * 4 {
            s.context.Unmap(staging, 0);
            return Err("wgc: invalid mapped texture".into());
        }
        let mut out = vec![0u8; tw * th * 4];
        for row in 0..th {
            let src_off = row * pitch;
            let dst_off = row * tw * 4;
            std::ptr::copy_nonoverlapping(src.add(src_off), out.as_mut_ptr().add(dst_off), tw * 4);
        }
        s.context.Unmap(staging, 0);
        Ok((out, tw, th))
    }
}

fn crop(full: &[u8], fw: usize, fh: usize, sx: i32, sy: i32, w: i32, h: i32) -> Vec<u8> {
    let x0 = sx.clamp(0, fw as i32 - 1) as usize;
    let y0 = sy.clamp(0, fh as i32 - 1) as usize;
    let x1 = ((sx + w).clamp(x0 as i32 + 1, fw as i32)) as usize;
    let y1 = ((sy + h).clamp(y0 as i32 + 1, fh as i32)) as usize;
    let (rw, rh) = (x1 - x0, y1 - y0);
    let mut out = vec![0u8; rw * rh * 4];
    for row in 0..rh {
        let src = ((y0 + row) * fw + x0) * 4;
        let dst = row * rw * 4;
        out[dst..dst + rw * 4].copy_from_slice(&full[src..src + rw * 4]);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn target(rect: [i32; 4], visible: Option<[i32; 4]>) -> WindowTarget {
        WindowTarget { hwnd: 123, pid: 456, rect, visible }
    }

    #[test]
    fn window_bounds_are_checked_without_integer_wrap() {
        assert_eq!(dimensions([-1800, 10, -1700, 50]), Some((100, 40)));
        assert!(dimensions([i32::MIN, 0, i32::MAX, 1]).is_none());
        assert!(dimensions([0, 0, 16000, 16000]).is_none());
        assert!(dimensions([0, 0, 0, 5]).is_none());
    }

    #[test]
    fn full_window_pixels_remain_exact() {
        let window = target([-5, 10, 0, 15], Some([-4, 11, -1, 14]));
        let pixels = vec![42; 5 * 5 * 4];
        assert_eq!(align_window_frame(window, pixels.clone(), 5, 5).unwrap(), pixels);
        assert!(frame_fits(window, (3, 3)));
        assert!(!frame_fits(window, (4, 4)));
    }

    #[test]
    fn known_invisible_resize_borders_are_padded_without_scaling() {
        let window = target([-8, 10, -2, 15], Some([-7, 12, -3, 14]));
        let pixels = (1u8..=32).collect::<Vec<_>>();
        let actual = align_window_frame(window, pixels.clone(), 4, 2).unwrap();
        assert_eq!(actual.len(), 6 * 5 * 4);
        for y in 0..5 {
            for x in 0..6 {
                let at = (y * 6 + x) * 4;
                let expected = if (1..5).contains(&x) && (2..4).contains(&y) {
                    &pixels[((y - 2) * 4 + x - 1) * 4..((y - 2) * 4 + x) * 4]
                } else { &[0, 0, 0, 0] };
                assert_eq!(&actual[at..at + 4], expected);
            }
        }
        assert!(align_window_frame(window, vec![0; 3 * 3 * 4], 3, 3).is_err());
        assert!(align_window_frame(window, vec![0; 5], 4, 2).is_err());
        assert!(align_window_frame(target(window.rect, Some([-9, 12, -5, 14])), pixels, 4, 2).is_err());
    }
}
