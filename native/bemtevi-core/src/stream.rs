//! Continuous screen streaming thread: adaptive fps, change-gated frames, optional private crop
//! recomputed from the foreground window every frame. Emits `frame` events to stdout.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread::JoinHandle;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

use crate::capture::{self, diff_thumbs, thumb_bgr, RectI, THUMB_H, THUMB_W};
use crate::protocol::Out;
use crate::windows;

pub struct StreamParams {
    pub fps: f64,
    pub max_width: u32,
    pub quality: u8,
    pub cursor: bool,
    pub mode: String, // "all" | "changes"
    pub private: bool,
    pub monitor: Option<RectI>,
    pub crop: Option<[i32; 4]>,
    pub change_threshold: f64,
    pub keepalive_ms: u64,
}

impl StreamParams {
    pub fn from_json(req: &Value) -> StreamParams {
        let monitor = req.get("monitor").and_then(RectI::from_json);
        let crop = req.get("crop").and_then(|v| v.as_array()).and_then(|a| {
            if a.len() >= 4 {
                Some([a[0].as_i64()? as i32, a[1].as_i64()? as i32, a[2].as_i64()? as i32, a[3].as_i64()? as i32])
            } else {
                None
            }
        });
        StreamParams {
            fps: req.get("fps").and_then(|v| v.as_f64()).unwrap_or(4.0).clamp(0.2, 30.0),
            max_width: req.get("max_width").and_then(|v| v.as_u64()).unwrap_or(768) as u32,
            quality: req.get("quality").and_then(|v| v.as_u64()).unwrap_or(68) as u8,
            cursor: req.get("cursor").and_then(|v| v.as_bool()).unwrap_or(true),
            mode: req.get("mode").and_then(|v| v.as_str()).unwrap_or("changes").to_string(),
            private: req.get("private").and_then(|v| v.as_bool()).unwrap_or(false),
            monitor,
            crop,
            change_threshold: req.get("threshold").and_then(|v| v.as_f64()).unwrap_or(0.02),
            keepalive_ms: req.get("keepalive_ms").and_then(|v| v.as_u64()).unwrap_or(0),
        }
    }
}

pub struct StreamHandle {
    pub stop: Arc<AtomicBool>,
    pub join: Option<JoinHandle<()>>,
}

impl StreamHandle {
    pub fn stop_and_join(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(j) = self.join.take() {
            let _ = j.join();
        }
    }
}

fn now_ms() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0)
}

fn mon_from_json(v: &Value) -> Option<RectI> {
    RectI::from_json(v)
}

/// Mirror of Python monitor_for_rect: monitor containing the center of `rect`, else the primary.
pub fn pick_monitor(monitors: &[Value], rect: Option<[i32; 4]>) -> RectI {
    let mk = |v: &Value| RectI {
        l: v["left"].as_i64().unwrap_or(0) as i32,
        t: v["top"].as_i64().unwrap_or(0) as i32,
        w: v["width"].as_i64().unwrap_or(1920) as i32,
        h: v["height"].as_i64().unwrap_or(1080) as i32,
    };
    if monitors.is_empty() {
        return RectI { l: 0, t: 0, w: 1920, h: 1080 };
    }
    if let Some([l, t, r, b]) = rect {
        let cx = (l + r) / 2;
        let cy = (t + b) / 2;
        for m in monitors {
            let mr = mk(m);
            if cx >= mr.l && cx < mr.l + mr.w && cy >= mr.t && cy < mr.t + mr.h {
                return mr;
            }
        }
    }
    mk(&monitors[0])
}

pub fn start(params: StreamParams, out: Arc<Out>) -> StreamHandle {
    let stop = Arc::new(AtomicBool::new(false));
    let stop2 = stop.clone();
    let join = std::thread::spawn(move || {
        let interval_s = 1.0 / params.fps.clamp(0.2, 30.0);
        let interval = Duration::from_secs_f64(interval_s);
        let mut monitors = windows::monitors();
        let mut next = Instant::now();
        let mut seq: u64 = 0;
        let mut sent_any = false;
        let mut last_thumb = vec![0u8; THUMB_W * THUMB_H];
        let mut last_sent = Instant::now();
        let mut consecutive_errors = 0u32;
        let mut frame_iter: u64 = 0;
        while !stop2.load(Ordering::SeqCst) {
            let now = Instant::now();
            if now < next {
                let wait = (next - now).min(Duration::from_millis(4));
                std::thread::sleep(wait);
                continue;
            }
            next += interval;
            if next < now {
                next = now + interval;
            }
            frame_iter += 1;
            if frame_iter % 240 == 0 {
                monitors = windows::monitors();
            }
            // Resolve monitor/crop for this frame (private mode follows the foreground window).
            let fg_rect: Option<[i32; 4]> = if params.private {
                windows::foreground_window().and_then(|w| {
                    let r = w.get("rect")?.as_array()?;
                    if r.len() == 4 {
                        Some([r[0].as_i64()? as i32, r[1].as_i64()? as i32, r[2].as_i64()? as i32, r[3].as_i64()? as i32])
                    } else {
                        None
                    }
                })
            } else {
                None
            };
            let mon = match params.monitor {
                Some(m) => m,
                None => {
                    let pick_rect = if params.private {
                        fg_rect.and_then(|[l, t, r, b]| if r - l >= 80 { Some([l, t, r, b]) } else { None })
                    } else {
                        None
                    };
                    pick_monitor(&monitors, pick_rect)
                }
            };
            let mut used_private = false;
            let crop = if params.private {
                match fg_rect {
                    Some([l, t, r, b]) if r - l >= 80 && b - t >= 60 => {
                        used_private = true;
                        Some([l, t, r - l, b - t])
                    }
                    _ => params.crop,
                }
            } else {
                params.crop
            };
            let t_cap = Instant::now();
            match capture::capture(mon, crop, params.max_width, params.cursor, params.quality) {
                Ok(c) => {
                    consecutive_errors = 0;
                    let thumb = thumb_bgr(&c.bgr, c.img_w, c.img_h);
                    let diff = if sent_any { diff_thumbs(&last_thumb, &thumb) } else { 1.0 };
                    let keepalive_due = params.keepalive_ms > 0
                        && last_sent.elapsed() >= Duration::from_millis(params.keepalive_ms);
                    let should_send = !sent_any || params.mode == "all" || diff >= params.change_threshold || keepalive_due;
                    if should_send {
                        let total_ms = t_cap.elapsed().as_secs_f64() * 1000.0;
                        let header = json!({
                            "event": "frame",
                            "seq": seq,
                            "ts_ms": now_ms(),
                            "monitor": [mon.l, mon.t, mon.w, mon.h],
                            "capture": [c.cap.l, c.cap.t, c.cap.w, c.cap.h],
                            "image_w": c.img_w,
                            "image_h": c.img_h,
                            "capture_ms": (c.capture_ms * 10.0).round() / 10.0,
                            "encode_ms": (c.encode_ms * 10.0).round() / 10.0,
                            "total_ms": (total_ms * 10.0).round() / 10.0,
                            "diff": diff,
                            "mode": params.mode,
                            "private": used_private || (params.private && crop.is_some()),
                            "fps": params.fps,
                        });
                        out.blob(header, &c.jpeg);
                        last_thumb.copy_from_slice(&thumb);
                        sent_any = true;
                        last_sent = Instant::now();
                        seq += 1;
                    }
                }
                Err(e) => {
                    consecutive_errors += 1;
                    if consecutive_errors <= 3 || consecutive_errors % 50 == 0 {
                        out.json(json!({"event": "stream_error", "message": e.to_string(), "count": consecutive_errors}));
                    }
                    std::thread::sleep(Duration::from_millis(120));
                }
            }
        }
        out.json(json!({"event": "stream_stopped", "frames": seq}));
    });
    StreamHandle { stop, join: Some(join) }
}

#[allow(dead_code)]
fn _unused(v: &Value) -> Option<RectI> {
    mon_from_json(v)
}
