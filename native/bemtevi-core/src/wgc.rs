//! Windows.Graphics.Capture (WGC) desktop capture: a D3D11 device plus one
//! cached `Direct3D11CaptureFramePool` session per monitor, read back to BGRA.
//!
//! Opt-in only: the server uses this when a `capture` request carries
//! `"backend": "wgc"`. Any WGC error is surfaced to the caller, which can fall
//! back to the GDI path in `capture.rs`.
//!
//! Latency model: the frame pool is polled without waiting. When no new frame
//! is ready the last readback is reused (at most one frame interval stale),
//! which keeps p95 close to p50 instead of waiting for the next frame. The
//! staging texture is cached and recreated only when the frame size changes.

use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use windows::core::{factory, Interface};
use windows::Graphics::Capture::{
    Direct3D11CaptureFrame, Direct3D11CaptureFramePool, GraphicsCaptureItem, GraphicsCaptureSession,
};
use windows::Graphics::DirectX::Direct3D11::IDirect3DDevice;
use windows::Graphics::DirectX::DirectXPixelFormat;
use windows::Win32::Foundation::{HMODULE, POINT};
use windows::Win32::Graphics::Direct3D::{D3D_DRIVER_TYPE_HARDWARE, D3D_FEATURE_LEVEL, D3D_FEATURE_LEVEL_11_0};
use windows::Win32::Graphics::Direct3D11::{
    D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D, D3D11_CPU_ACCESS_READ,
    D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAP_READ, D3D11_MAPPED_SUBRESOURCE, D3D11_SDK_VERSION,
    D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING,
};
use windows::Win32::Graphics::Dxgi::IDXGIDevice;
use windows::Win32::Graphics::Gdi::{MonitorFromPoint, MONITOR_DEFAULTTONEAREST, HMONITOR};
use windows::Win32::System::WinRT::Direct3D11::{
    CreateDirect3D11DeviceFromDXGIDevice, IDirect3DDxgiInterfaceAccess,
};
use windows::Win32::System::WinRT::Graphics::Capture::IGraphicsCaptureItemInterop;

struct Session {
    device: ID3D11Device,
    context: ID3D11DeviceContext,
    pool: Direct3D11CaptureFramePool,
    session: GraphicsCaptureSession,
    hmon: isize,
    origin: (i32, i32),
    size: (i32, i32),
    staging: Option<(ID3D11Texture2D, u32, u32)>,
    last: Option<(Vec<u8>, usize, usize)>,
}

// The server is single-threaded and every use goes through the mutex below.
unsafe impl Send for Session {}

static SESSION: OnceLock<Mutex<Option<Session>>> = OnceLock::new();

fn slot() -> &'static Mutex<Option<Session>> {
    SESSION.get_or_init(|| Mutex::new(None))
}

fn create(hmon: isize, origin: (i32, i32), size: (i32, i32)) -> windows::core::Result<Session> {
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
        )?;
        let device = device.unwrap();
        let context = context.unwrap();
        let dxgi: IDXGIDevice = device.cast()?;
        let inspectable = CreateDirect3D11DeviceFromDXGIDevice(&dxgi)?;
        let winrt_device: IDirect3DDevice = inspectable.cast()?;
        let interop = factory::<GraphicsCaptureItem, IGraphicsCaptureItemInterop>()?;
        let item: GraphicsCaptureItem = interop.CreateForMonitor(HMONITOR(hmon as *mut std::ffi::c_void))?;
        let sz = item.Size()?;
        let pool = Direct3D11CaptureFramePool::CreateFreeThreaded(
            &winrt_device,
            DirectXPixelFormat::B8G8R8A8UIntNormalized,
            2,
            sz,
        )?;
        let session = pool.CreateCaptureSession(&item)?;
        let _ = session.SetIsCursorCaptureEnabled(false);
        session.StartCapture()?;
        Ok(Session {
            device,
            context,
            pool,
            session,
            hmon,
            origin,
            size,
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
        Some(s) => s.hmon != hmon || s.origin != (ml, mt) || s.size != (mw, mh),
        None => true,
    };
    if stale {
        *guard = None;
        let s = create(hmon, (ml, mt), (mw, mh)).map_err(|e| format!("wgc: {e}"))?;
        *guard = Some(s);
    }
    let s = guard.as_mut().ok_or("wgc: sessão ausente")?;
    refresh(s)?;
    let (full, fw, fh) = s.last.as_ref().ok_or("wgc: sem frame")?;
    Ok(crop(full, *fw, *fh, x - ml, y - mt, w, h))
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
