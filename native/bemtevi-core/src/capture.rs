//! Screen capture (GDI BitBlt into a DIB section), crop, area-average downscale,
//! cursor marker, JPEG encode and perceptual diff. All hot paths stay native.

use std::ffi::c_void;
use std::ptr::null_mut;
use std::time::Instant;

use serde_json::{json, Value};
use windows_sys::Win32::Foundation::POINT;
use windows_sys::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, SelectObject, BITMAPINFO,
    BITMAPINFOHEADER, BI_RGB, CAPTUREBLT, DIB_RGB_COLORS, HDC, SRCCOPY,
};
use windows_sys::Win32::UI::WindowsAndMessaging::GetCursorPos;

#[derive(Clone, Copy, Debug)]
pub struct RectI {
    pub l: i32,
    pub t: i32,
    pub w: i32,
    pub h: i32,
}

impl RectI {
    pub fn from_json(v: &Value) -> Option<RectI> {
        if let Some(arr) = v.as_array() {
            if arr.len() >= 4 {
                return Some(RectI {
                    l: arr[0].as_i64()? as i32,
                    t: arr[1].as_i64()? as i32,
                    w: arr[2].as_i64()? as i32,
                    h: arr[3].as_i64()? as i32,
                });
            }
        }
        if let Some(obj) = v.as_object() {
            return Some(RectI {
                l: obj.get("left")?.as_i64()? as i32,
                t: obj.get("top")?.as_i64()? as i32,
                w: obj.get("width")?.as_i64()? as i32,
                h: obj.get("height")?.as_i64()? as i32,
            });
        }
        None
    }
}

/// Grab a rectangle of the desktop as top-down BGRA (4 bytes/px) via GDI BitBlt.
pub fn grab_bgra(x: i32, y: i32, w: i32, h: i32) -> Result<Vec<u8>, String> {
    if w <= 0 || h <= 0 {
        return Err(format!("região inválida para captura: {w}x{h}"));
    }
    if w > 16000 || h > 16000 {
        return Err(format!("região grande demais: {w}x{h}"));
    }
    unsafe {
        let screen: HDC = windows_sys::Win32::Graphics::Gdi::GetDC(null_mut());
        if screen.is_null() {
            return Err("GetDC(NULL) falhou".into());
        }
        let mem = CreateCompatibleDC(screen);
        if mem.is_null() {
            windows_sys::Win32::Graphics::Gdi::ReleaseDC(null_mut(), screen);
            return Err("CreateCompatibleDC falhou".into());
        }
        let mut bmi: BITMAPINFO = std::mem::zeroed();
        bmi.bmiHeader = BITMAPINFOHEADER {
            biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
            biWidth: w,
            biHeight: -h, // top-down
            biPlanes: 1,
            biBitCount: 32,
            biCompression: BI_RGB,
            biSizeImage: 0,
            biXPelsPerMeter: 0,
            biYPelsPerMeter: 0,
            biClrUsed: 0,
            biClrImportant: 0,
        };
        let mut bits: *mut c_void = null_mut();
        let bmp = CreateDIBSection(screen, &bmi, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
        if bmp.is_null() || bits.is_null() {
            DeleteDC(mem);
            windows_sys::Win32::Graphics::Gdi::ReleaseDC(null_mut(), screen);
            return Err("CreateDIBSection falhou".into());
        }
        let old = SelectObject(mem, bmp);
        let ok = BitBlt(mem, 0, 0, w, h, screen, x, y, SRCCOPY | CAPTUREBLT);
        SelectObject(mem, old);
        let mut out = Vec::new();
        if ok != 0 {
            let len = (w as usize) * (h as usize) * 4;
            out.resize(len, 0);
            std::ptr::copy_nonoverlapping(bits as *const u8, out.as_mut_ptr(), len);
        }
        DeleteObject(bmp);
        DeleteDC(mem);
        windows_sys::Win32::Graphics::Gdi::ReleaseDC(null_mut(), screen);
        if ok == 0 {
            return Err("BitBlt falhou".into());
        }
        Ok(out)
    }
}

/// BGRA (4Bpp) → BGR (3Bpp, what jpeg-encoder's ColorType::Bgr expects).
pub fn bgra_to_bgr(src: &[u8], pixels: usize) -> Vec<u8> {
    let mut out = vec![0u8; pixels * 3];
    for i in 0..pixels {
        let s = i * 4;
        let d = i * 3;
        out[d] = src[s];
        out[d + 1] = src[s + 1];
        out[d + 2] = src[s + 2];
    }
    out
}

/// Fused area-average downscale + BGRA→BGR (single pass over the source; no intermediate copy).
pub fn resize_bgra_to_bgr(src: &[u8], sw: usize, sh: usize, dw: usize, dh: usize) -> Vec<u8> {
    let mut out = vec![0u8; dw * dh * 3];
    if sw == 0 || sh == 0 || dw == 0 || dh == 0 || src.len() < sw * sh * 4 {
        return out;
    }
    for dy in 0..dh {
        let y0 = dy * sh / dh;
        let mut y1 = (dy + 1) * sh / dh;
        if y1 <= y0 {
            y1 = y0 + 1;
        }
        let y1 = y1.min(sh);
        for dx in 0..dw {
            let x0 = dx * sw / dw;
            let mut x1 = (dx + 1) * sw / dw;
            if x1 <= x0 {
                x1 = x0 + 1;
            }
            let x1 = x1.min(sw);
            let (mut b, mut g, mut r) = (0u32, 0u32, 0u32);
            for y in y0..y1 {
                let row = y * sw * 4;
                for x in x0..x1 {
                    let p = row + x * 4;
                    b += src[p] as u32;
                    g += src[p + 1] as u32;
                    r += src[p + 2] as u32;
                }
            }
            let n = ((x1 - x0) * (y1 - y0)).max(1) as u32;
            let d = (dy * dw + dx) * 3;
            out[d] = (b / n) as u8;
            out[d + 1] = (g / n) as u8;
            out[d + 2] = (r / n) as u8;
        }
    }
    out
}

/// Area-average downscale on BGR24 (good quality for fractional factors ~0.66, fast enough).
pub fn resize_bgr(src: &[u8], sw: usize, sh: usize, dw: usize, dh: usize) -> Vec<u8> {
    if sw == dw && sh == dh {
        return src.to_vec();
    }
    let mut out = vec![0u8; dw * dh * 3];
    if sw == 0 || sh == 0 || dw == 0 || dh == 0 {
        return out;
    }
    for dy in 0..dh {
        let y0 = dy * sh / dh;
        let mut y1 = (dy + 1) * sh / dh;
        if y1 <= y0 {
            y1 = y0 + 1;
        }
        let y1 = y1.min(sh);
        for dx in 0..dw {
            let x0 = dx * sw / dw;
            let mut x1 = (dx + 1) * sw / dw;
            if x1 <= x0 {
                x1 = x0 + 1;
            }
            let x1 = x1.min(sw);
            let mut acc0: u32 = 0;
            let mut acc1: u32 = 0;
            let mut acc2: u32 = 0;
            for y in y0..y1 {
                let row = y * sw * 3;
                for x in x0..x1 {
                    let p = row + x * 3;
                    acc0 += src[p] as u32;
                    acc1 += src[p + 1] as u32;
                    acc2 += src[p + 2] as u32;
                }
            }
            let n = ((x1 - x0) * (y1 - y0)).max(1) as u32;
            let d = (dy * dw + dx) * 3;
            out[d] = (acc0 / n) as u8;
            out[d + 1] = (acc1 / n) as u8;
            out[d + 2] = (acc2 / n) as u8;
        }
    }
    out
}

#[inline]
fn put_px(buf: &mut [u8], w: usize, x: i32, y: i32, bgr: [u8; 3]) {
    if x < 0 || y < 0 {
        return;
    }
    let (x, y) = (x as usize, y as usize);
    if x >= w {
        return;
    }
    let idx = (y * w + x) * 3;
    if idx + 2 < buf.len() {
        buf[idx] = bgr[0];
        buf[idx + 1] = bgr[1];
        buf[idx + 2] = bgr[2];
    }
}

/// Yellow (#FFD60A) ring + crosshair — same marker the Python capture draws on the image.
pub fn draw_cursor_bgr(buf: &mut [u8], w: usize, h: usize, ix: i32, iy: i32) {
    let orange = [10u8, 214, 255]; // yellow #FFD60A in BGR
    let r = 11i32;
    let r2 = (r + 1) * (r + 1);
    let r_in = (r - 3) * (r - 3);
    for dy in -(r + 1)..=(r + 1) {
        for dx in -(r + 1)..=(r + 1) {
            let d = dx * dx + dy * dy;
            if d <= r2 && d >= r_in {
                let (x, y) = (ix + dx, iy + dy);
                if y >= 0 && (y as usize) < h {
                    put_px(buf, w, x, y, orange);
                }
            }
        }
    }
    for t in -1..=1 {
        for x in (ix - r - 5)..=(ix - r + 3) {
            put_px(buf, w, x, iy + t, orange);
        }
        for x in (ix + r - 3)..=(ix + r + 5) {
            put_px(buf, w, x, iy + t, orange);
        }
        for y in (iy - r - 5)..=(iy - r + 3) {
            if y >= 0 && (y as usize) < h {
                put_px(buf, w, ix + t, y, orange);
            }
        }
        for y in (iy + r - 3)..=(iy + r + 5) {
            if y >= 0 && (y as usize) < h {
                put_px(buf, w, ix + t, y, orange);
            }
        }
    }
}

pub fn cursor_pos() -> (i32, i32) {
    let mut p = POINT { x: 0, y: 0 };
    unsafe {
        if GetCursorPos(&mut p) != 0 {
            (p.x, p.y)
        } else {
            (0, 0)
        }
    }
}

pub fn encode_jpeg_bgr(bgr: &[u8], w: usize, h: usize, quality: u8) -> Result<Vec<u8>, String> {
    let mut out: Vec<u8> = Vec::with_capacity((w * h) / 3 + 4096);
    let enc = jpeg_encoder::Encoder::new(&mut out, quality.clamp(1, 100));
    enc.encode(bgr, w as u16, h as u16, jpeg_encoder::ColorType::Bgr)
        .map_err(|e| format!("jpeg: {e}"))?;
    Ok(out)
}

#[derive(Clone)]
pub struct Capture {
    pub backend: &'static str,
    pub jpeg: Vec<u8>,
    pub img_w: usize,
    pub img_h: usize,
    pub cap: RectI,
    pub capture_ms: f64,
    pub encode_ms: f64,
    pub bgr: Vec<u8>, // processed BGR image (kept in memory only, used for thumbs)
}

/// One full capture pass: grab → crop clamp → scale → cursor → JPEG.
pub fn capture(
    mon: RectI,
    crop: Option<[i32; 4]>,
    max_width: u32,
    cursor: bool,
    quality: u8,
) -> Result<Capture, String> {
    capture_with(mon, crop, max_width, cursor, quality, "gdi")
}

/// Like [`capture`], with a selectable capture backend ("gdi" or "wgc").
pub fn capture_with(
    mon: RectI,
    crop: Option<[i32; 4]>,
    max_width: u32,
    cursor: bool,
    quality: u8,
    backend: &str,
) -> Result<Capture, String> {
    let t0 = Instant::now();
    let (ml, mt, mw, mh) = (mon.l, mon.t, mon.w, mon.h);
    if mw <= 0 || mh <= 0 {
        return Err(format!("monitor inválido: {}x{}", mw, mh));
    }
    let cap = match crop {
        Some([cl, ct, cw, ch]) => {
            let x0 = (cl - ml).clamp(0, mw - 1);
            let y0 = (ct - mt).clamp(0, mh - 1);
            let x1 = (cl + cw - ml).clamp(x0 + 1, mw);
            let y1 = (ct + ch - mt).clamp(y0 + 1, mh);
            RectI { l: ml + x0, t: mt + y0, w: x1 - x0, h: y1 - y0 }
        }
        None => RectI { l: ml, t: mt, w: mw, h: mh },
    };
    let wgc = backend.eq_ignore_ascii_case("wgc");
    let bgra = if wgc {
        crate::wgc::grab_bgra((ml, mt, mw, mh), cap.l, cap.t, cap.w, cap.h)?
    } else {
        grab_bgra(cap.l, cap.t, cap.w, cap.h)?
    };
    let (mut out_w, mut out_h) = (cap.w as usize, cap.h as usize);
    let mut scale = 1.0f64;
    let mut bgr;
    if max_width > 0 && cap.w > max_width as i32 {
        scale = max_width as f64 / cap.w as f64;
        out_w = max_width as usize;
        out_h = ((cap.h as f64 * scale).round() as usize).max(1);
        bgr = resize_bgra_to_bgr(&bgra, cap.w as usize, cap.h as usize, out_w, out_h);
    } else {
        let pixels = (cap.w as usize) * (cap.h as usize);
        bgr = bgra_to_bgr(&bgra, pixels);
    }
    if cursor {
        let (cx, cy) = cursor_pos();
        let ix = ((cx - cap.l) as f64 * scale).round() as i32;
        let iy = ((cy - cap.t) as f64 * scale).round() as i32;
        if ix >= -12 && ix <= out_w as i32 + 12 && iy >= -12 && iy <= out_h as i32 + 12 {
            draw_cursor_bgr(&mut bgr, out_w, out_h, ix, iy);
        }
    }
    let cap_ms = t0.elapsed().as_secs_f64() * 1000.0;
    let t1 = Instant::now();
    let jpeg = encode_jpeg_bgr(&bgr, out_w, out_h, quality)?;
    let enc_ms = t1.elapsed().as_secs_f64() * 1000.0;
    Ok(Capture {
        backend: if wgc { "wgc" } else { "gdi" },
        jpeg,
        img_w: out_w,
        img_h: out_h,
        cap,
        capture_ms: cap_ms,
        encode_ms: enc_ms,
        bgr,
    })
}

// ---------------------------------------------------------------------------
// Perceptual diff (96x54 luma thumbnails, fraction of cells changed >= 30/255)
// ---------------------------------------------------------------------------

pub const THUMB_W: usize = 96;
pub const THUMB_H: usize = 54;

pub fn thumb_bgr(bgr: &[u8], w: usize, h: usize) -> Vec<u8> {
    let mut thumb = vec![0u8; THUMB_W * THUMB_H];
    if w == 0 || h == 0 || bgr.len() < w * h * 3 {
        return thumb;
    }
    for ty in 0..THUMB_H {
        let y0 = ty * h / THUMB_H;
        let y1 = (((ty + 1) * h) / THUMB_H).max(y0 + 1).min(h);
        for tx in 0..THUMB_W {
            let x0 = tx * w / THUMB_W;
            let x1 = (((tx + 1) * w) / THUMB_W).max(x0 + 1).min(w);
            let (mut r, mut g, mut b) = (0u32, 0u32, 0u32);
            for y in y0..y1 {
                let row = y * w * 3;
                for x in x0..x1 {
                    let p = row + x * 3;
                    b += bgr[p] as u32;
                    g += bgr[p + 1] as u32;
                    r += bgr[p + 2] as u32;
                }
            }
            let n = ((x1 - x0) * (y1 - y0)).max(1) as u32;
            let (r, g, b) = ((r / n) as f32, (g / n) as f32, (b / n) as f32);
            let y = (0.299 * r + 0.587 * g + 0.114 * b).round().clamp(0.0, 255.0) as u8;
            thumb[ty * THUMB_W + tx] = y;
        }
    }
    thumb
}

pub fn diff_thumbs(a: &[u8], b: &[u8]) -> f64 {
    if a.len() != THUMB_W * THUMB_H || b.len() != THUMB_W * THUMB_H {
        return 1.0;
    }
    let mut changed = 0usize;
    for i in 0..a.len() {
        if (a[i] as i32 - b[i] as i32).abs() >= 30 {
            changed += 1;
        }
    }
    (changed as f64 / a.len() as f64 * 10000.0).round() / 10000.0
}

/// Decode two JPEGs and compute the same score as Python's image_diff_score.
pub fn jpeg_diff_score(a: &[u8], b: &[u8]) -> f64 {
    match (jpeg_luma_thumb(a), jpeg_luma_thumb(b)) {
        (Some(ta), Some(tb)) => diff_thumbs(&ta, &tb),
        _ => 1.0,
    }
}

pub fn jpeg_luma_thumb(jpeg: &[u8]) -> Option<Vec<u8>> {
    let mut dec = zune_jpeg::JpegDecoder::new(std::io::Cursor::new(jpeg));
    let pixels = dec.decode().ok()?;
    let info = dec.info()?;
    let _ = &info;
    let w = info.width as usize;
    let h = info.height as usize;
    if w == 0 || h == 0 || pixels.len() < w * h * 3 {
        return None;
    }
    let mut thumb = vec![0u8; THUMB_W * THUMB_H];
    for ty in 0..THUMB_H {
        let y0 = ty * h / THUMB_H;
        let y1 = (((ty + 1) * h) / THUMB_H).max(y0 + 1).min(h);
        for tx in 0..THUMB_W {
            let x0 = tx * w / THUMB_W;
            let x1 = (((tx + 1) * w) / THUMB_W).max(x0 + 1).min(w);
            let (mut r, mut g, mut b) = (0u32, 0u32, 0u32);
            for y in y0..y1 {
                let row = y * w * 3;
                for x in x0..x1 {
                    let p = row + x * 3;
                    r += pixels[p] as u32;
                    g += pixels[p + 1] as u32;
                    b += pixels[p + 2] as u32;
                }
            }
            let n = ((x1 - x0) * (y1 - y0)).max(1) as u32;
            let y = (0.299 * (r / n) as f32 + 0.587 * (g / n) as f32 + 0.114 * (b / n) as f32)
                .round()
                .clamp(0.0, 255.0) as u8;
            thumb[ty * THUMB_W + tx] = y;
        }
    }
    Some(thumb)
}

/// Capture-result JSON header (without blob) for responses.
pub fn capture_header(c: &Capture) -> Value {
    json!({
        "ok": true,
        "image_w": c.img_w,
        "image_h": c.img_h,
        "capture": [c.cap.l, c.cap.t, c.cap.w, c.cap.h],
        "capture_ms": (c.capture_ms * 100.0).round() / 100.0,
        "encode_ms": (c.encode_ms * 100.0).round() / 100.0,
        "jpeg_bytes": c.jpeg.len(),
        "backend": c.backend,
    })
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn diff_thumbs_counts_changed_cells() {
        let a = vec![100u8; THUMB_W * THUMB_H];
        let mut b = a.clone();
        assert_eq!(diff_thumbs(&a, &b), 0.0);
        // change 10% of cells by 40 (> 30 threshold)
        for i in 0..(THUMB_W * THUMB_H / 10) {
            b[i] = 140;
        }
        let score = diff_thumbs(&a, &b);
        assert!((score - 0.1).abs() < 0.01, "score={score}");
        b[0] = 120; // delta 20 below threshold → not counted
        assert!((diff_thumbs(&a, &b) - score).abs() <= 0.001);
        assert_eq!(diff_thumbs(&a, &[]), 1.0);
    }

    #[test]
    fn resize_bgra_to_bgr_averages_blocks() {
        // 2x2 BGRA image: two blue-ish and two red-ish pixels → 1x1 BGR average
        let src = vec![
            200, 0, 0, 255, 200, 0, 0, 255, // B=200 (2 px)
            0, 0, 200, 255, 0, 0, 200, 255, // R=200 (2 px)
        ];
        let out = resize_bgra_to_bgr(&src, 2, 2, 1, 1);
        assert_eq!(out, vec![100, 0, 100]);
        // no-op size mismatch safety
        assert!(resize_bgra_to_bgr(&[], 2, 2, 1, 1).iter().all(|&v| v == 0));
    }

    #[test]
    fn draw_cursor_is_visible_and_bounded() {
        let mut img = vec![0u8; 100 * 100 * 3];
        draw_cursor_bgr(&mut img, 100, 100, 50, 50);
        assert!(img.iter().any(|&v| v != 0));
        let mut tiny = vec![0u8; 4 * 4 * 3];
        draw_cursor_bgr(&mut tiny, 4, 4, 2, 2); // must not panic on out-of-bounds drawing
    }
}
