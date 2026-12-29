//! JSON-lines request server (stdio). One daemon per Python process; keeps UIA COM objects alive.

use std::io::{self, BufRead};
use std::sync::Arc;
use std::time::Instant;

use base64::Engine;
use serde_json::{json, Value};

use crate::capture::{self, diff_thumbs, jpeg_diff_score, thumb_bgr, RectI};
use crate::input;
use crate::protocol::Out;
use crate::stream::{self, StreamHandle, StreamParams};
use crate::uia::Uia;
use crate::windows;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");

fn pct(sorted: &[f64], p: f64) -> f64 {
    if sorted.is_empty() {
        return 0.0;
    }
    let idx = ((sorted.len() - 1) as f64 * p).round() as usize;
    sorted[idx.min(sorted.len() - 1)]
}

fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

fn primary_monitor() -> RectI {
    let mons = windows::monitors();
    let m = &mons[0];
    RectI {
        l: m["left"].as_i64().unwrap_or(0) as i32,
        t: m["top"].as_i64().unwrap_or(0) as i32,
        w: m["width"].as_i64().unwrap_or(1920) as i32,
        h: m["height"].as_i64().unwrap_or(1080) as i32,
    }
}

struct State {
    uia: Option<Uia>,
    uia_err: Option<String>,
    stream: Option<StreamHandle>,
    baseline: Option<Vec<u8>>,
}

impl State {
    fn new() -> State {
        let (uia, uia_err) = match Uia::new() {
            Ok(u) => (Some(u), None),
            Err(e) => (None, Some(e)),
        };
        State { uia, uia_err, stream: None, baseline: None }
    }

    fn stop_stream(&mut self) {
        if let Some(mut h) = self.stream.take() {
            h.stop_and_join();
        }
    }
}

pub fn serve() {
    windows::enable_dpi_awareness();
    let out = Arc::new(Out::new());
    let mut st = State::new();
    let stdin = io::stdin();
    for line in stdin.lock().lines() {
        let line = match line {
            Ok(l) => l,
            Err(_) => break,
        };
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let req: Value = match serde_json::from_str(line) {
            Ok(v) => v,
            Err(e) => {
                out.json(json!({"ok": false, "error": format!("json inválido: {e}")}));
                continue;
            }
        };
        let id = req.get("id").cloned().unwrap_or(Value::Null);
        let cmd = req.get("cmd").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let mut shutdown = false;
        match cmd.as_str() {
            "ping" => out.json(json!({"id": id, "ok": true, "pong": true, "version": VERSION})),
            "info" => {
                let mons = windows::monitors();
                let fg = windows::foreground_window();
                let (cx, cy) = windows::cursor_pos();
                out.json(json!({
                    "id": id, "ok": true, "version": VERSION, "pid": std::process::id(),
                    "self_elevated": windows::self_elevated(), "monitors": mons, "foreground": fg,
                    "cursor": [cx, cy], "uia_ready": st.uia.is_some(), "uia_error": st.uia_err,
                    "streaming": st.stream.is_some(),
                }));
            }
            "monitors" => out.json(json!({"id": id, "ok": true, "monitors": windows::monitors()})),
            "foreground" => {
                out.json(json!({"id": id, "ok": true, "window": windows::foreground_window()}));
            }
            "windows" => {
                let limit = req.get("limit").and_then(|v| v.as_u64()).unwrap_or(20) as usize;
                out.json(json!({"id": id, "ok": true, "windows": windows::list_windows(limit)}));
            }
            "focus" => {
                let hwnd = req.get("hwnd").and_then(|v| v.as_i64()).unwrap_or(0);
                let ok = windows::bring_to_front(hwnd);
                out.json(json!({"id": id, "ok": ok, "hwnd": hwnd}));
            }
            "capture" => {
                let mon = req.get("monitor").and_then(RectI::from_json).unwrap_or_else(primary_monitor);
                let crop = req.get("crop").and_then(|v| v.as_array()).and_then(|a| {
                    if a.len() >= 4 {
                        Some([
                            a[0].as_i64()? as i32,
                            a[1].as_i64()? as i32,
                            a[2].as_i64()? as i32,
                            a[3].as_i64()? as i32,
                        ])
                    } else {
                        None
                    }
                });
                let max_width = req.get("max_width").and_then(|v| v.as_u64()).unwrap_or(1280) as u32;
                let cursor = req.get("cursor").and_then(|v| v.as_bool()).unwrap_or(true);
                let quality = req.get("quality").and_then(|v| v.as_u64()).unwrap_or(72) as u8;
                let backend = req.get("backend").and_then(|v| v.as_str()).unwrap_or("gdi").to_string();
                let set_baseline = req.get("set_baseline").and_then(|v| v.as_bool()).unwrap_or(false);
                let diff_baseline = req.get("diff_baseline").and_then(|v| v.as_bool()).unwrap_or(false);
                let t_all = Instant::now();
                match capture::capture_with(mon, crop, max_width, cursor, quality, &backend) {
                    Ok(c) => {
                        let mut header = capture::capture_header(&c);
                        if let Some(obj) = header.as_object_mut() {
                            obj.insert("id".into(), id.clone());
                            obj.insert("ok".into(), Value::Bool(true));
                            obj.insert("total_ms".into(), json!(round1(t_all.elapsed().as_secs_f64() * 1000.0)));
                        }
                        if set_baseline || diff_baseline {
                            let thumb = thumb_bgr(&c.bgr, c.img_w, c.img_h);
                            if diff_baseline {
                                let score = match &st.baseline {
                                    Some(b) => diff_thumbs(b, &thumb),
                                    None => 1.0,
                                };
                                if let Some(obj) = header.as_object_mut() {
                                    obj.insert("diff".into(), json!(score));
                                }
                                st.baseline = Some(thumb);
                            } else {
                                st.baseline = Some(thumb);
                            }
                        }
                        out.blob(header, &c.jpeg);
                    }
                    Err(e) => out.json(json!({"id": id, "ok": false, "error": e})),
                }
            }
            "capture_window" => {
                let target = (|| -> Option<(isize, u32, [i32; 4])> {
                    let hwnd = isize::try_from(req.get("hwnd")?.as_u64()?).ok()?;
                    let pid = u32::try_from(req.get("pid")?.as_u64()?).ok()?;
                    let values = req.get("rect")?.as_array()?;
                    if values.len() != 4 { return None; }
                    let mut rect = [0i32; 4];
                    for (dest, value) in rect.iter_mut().zip(values) {
                        *dest = i32::try_from(value.as_i64()?).ok()?;
                    }
                    Some((hwnd, pid, rect))
                })();
                if let Some((hwnd, pid, rect)) = target {
                    let started = Instant::now();
                    match crate::wgc::grab_window_bgra(hwnd, pid, rect) {
                        Ok(pixels) => out.blob(json!({
                            "id": id, "ok": true, "backend": "wgc_window", "format": "bgra8",
                            "hwnd": hwnd, "pid": pid, "rect": rect,
                            "image_w": rect[2] - rect[0], "image_h": rect[3] - rect[1],
                            "capture_ms": round1(started.elapsed().as_secs_f64() * 1000.0),
                        }), &pixels),
                        Err(e) => out.json(json!({"id": id, "ok": false, "error": e})),
                    }
                } else {
                    out.json(json!({"id": id, "ok": false, "error": "wgc window requires exact hwnd, pid and rect"}));
                }
            }
            "release_window_capture" => {
                let hwnd = req.get("hwnd").and_then(Value::as_u64).and_then(|v| isize::try_from(v).ok());
                let pid = req.get("pid").and_then(Value::as_u64).and_then(|v| u32::try_from(v).ok());
                if let (Some(hwnd), Some(pid)) = (hwnd, pid) {
                    crate::wgc::release_window(hwnd, pid);
                    out.json(json!({"id": id, "ok": true}));
                } else {
                    out.json(json!({"id": id, "ok": false, "error": "wgc window release requires exact hwnd and pid"}));
                }
            }
            "input_move" => {
                let x = req.get("x").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                let y = req.get("y").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                out.json(json!({"id": id, "ok": input::move_to(x, y), "x": x, "y": y}));
            }
            "input_click" => {
                let x = req.get("x").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                let y = req.get("y").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                let button = req.get("button").and_then(|v| v.as_str()).unwrap_or("left");
                let count = req.get("count").and_then(|v| v.as_u64()).unwrap_or(1) as u32;
                out.json(json!({"id": id, "ok": input::click(x, y, button, count)}));
            }
            "input_scroll" => {
                let x = req.get("x").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                let y = req.get("y").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                let dx = req.get("dx").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                let dy = req.get("dy").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                out.json(json!({"id": id, "ok": input::scroll(x, y, dx, dy)}));
            }
            "input_key" => {
                let keys = req.get("keys").and_then(|v| v.as_str()).unwrap_or("");
                out.json(json!({"id": id, "ok": input::press(keys), "keys": keys}));
            }
            "input_type" => {
                let text = req.get("text").and_then(|v| v.as_str()).unwrap_or("");
                out.json(json!({"id": id, "ok": input::type_text(text), "chars": text.chars().count()}));
            }
            "baseline_clear" => {
                st.baseline = None;
                out.json(json!({"id": id, "ok": true}));
            }
            "jpeg_diff" => {
                let dec = base64::engine::general_purpose::STANDARD;
                let a = req.get("a").and_then(|v| v.as_str()).and_then(|s| dec.decode(s).ok());
                let b = req.get("b").and_then(|v| v.as_str()).and_then(|s| dec.decode(s).ok());
                match (a, b) {
                    (Some(a), Some(b)) => out.json(json!({"id": id, "ok": true, "diff": jpeg_diff_score(&a, &b)})),
                    _ => out.json(json!({"id": id, "ok": false, "error": "a/b base64 ausente ou inválido"})),
                }
            }
            "uia" => {
                let hwnd = req.get("hwnd").and_then(|v| v.as_i64()).unwrap_or(0);
                let max_elements = req.get("max_elements").and_then(|v| v.as_u64()).unwrap_or(140) as usize;
                let budget_ms = req.get("budget_ms").and_then(|v| v.as_u64()).unwrap_or(1100);
                let max_depth = req.get("max_depth").and_then(|v| v.as_u64()).unwrap_or(8) as usize;
                let t0 = Instant::now();
                match &st.uia {
                    Some(u) => {
                        let els = u.enumerate(hwnd, max_elements, budget_ms, max_depth);
                        out.json(json!({
                            "id": id, "ok": true, "elements": els,
                            "ms": round1(t0.elapsed().as_secs_f64() * 1000.0),
                        }));
                    }
                    None => out.json(json!({"id": id, "ok": false, "error": st.uia_err.clone().unwrap_or_else(|| "UIA indisponível".into())})),
                }
            }
            "validate" => {
                let hwnd = req.get("hwnd").and_then(|v| v.as_i64()).unwrap_or(0);
                let role = req.get("role").and_then(|v| v.as_str()).unwrap_or("");
                let name = req.get("name").and_then(|v| v.as_str()).unwrap_or("");
                let runtime_id = req.get("runtime_id").and_then(|v| v.as_str()).unwrap_or("");
                let budget_ms = req.get("budget_ms").and_then(|v| v.as_u64()).unwrap_or(700);
                let rect: [i64; 4] = match req.get("rect").and_then(|v| v.as_array()) {
                    Some(a) if a.len() >= 4 => [
                        a[0].as_i64().unwrap_or(0),
                        a[1].as_i64().unwrap_or(0),
                        a[2].as_i64().unwrap_or(0),
                        a[3].as_i64().unwrap_or(0),
                    ],
                    _ => [0, 0, 0, 0],
                };
                let t0 = Instant::now();
                match &st.uia {
                    Some(u) => {
                        let valid = u.validate(hwnd, role, name, runtime_id, rect, budget_ms);
                        out.json(json!({"id": id, "ok": true, "valid": valid, "ms": round1(t0.elapsed().as_secs_f64() * 1000.0)}));
                    }
                    None => out.json(json!({"id": id, "ok": false, "error": st.uia_err.clone().unwrap_or_else(|| "UIA indisponível".into())})),
                }
            }
            "stream_start" => {
                st.stop_stream();
                let params = StreamParams::from_json(&req);
                let meta = json!({"fps": params.fps, "max_width": params.max_width, "mode": params.mode, "private": params.private});
                st.stream = Some(stream::start(params, out.clone()));
                out.json(json!({"id": id, "ok": true, "started": true, "stream": meta}));
            }
            "stream_stop" => {
                let had = st.stream.is_some();
                st.stop_stream();
                out.json(json!({"id": id, "ok": true, "stopped": had}));
            }
            "bench" => {
                let n = req.get("n").and_then(|v| v.as_u64()).unwrap_or(15).clamp(1, 200) as usize;
                let max_width = req.get("max_width").and_then(|v| v.as_u64()).unwrap_or(1280) as u32;
                let quality = req.get("quality").and_then(|v| v.as_u64()).unwrap_or(72) as u8;
                let mon = primary_monitor();
                // warm-up
                let _ = capture::capture(mon, None, max_width, true, quality);
                let _ = capture::capture(mon, None, max_width, true, quality);
                let mut caps = Vec::with_capacity(n);
                let mut encs = Vec::with_capacity(n);
                let mut tots = Vec::with_capacity(n);
                let mut bytes = Vec::with_capacity(n);
                let mut w = 0usize;
                let mut h = 0usize;
                let mut err: Option<String> = None;
                for _ in 0..n {
                    let t0 = Instant::now();
                    match capture::capture(mon, None, max_width, true, quality) {
                        Ok(c) => {
                            caps.push(c.capture_ms);
                            encs.push(c.encode_ms);
                            tots.push(t0.elapsed().as_secs_f64() * 1000.0);
                            bytes.push(c.jpeg.len() as f64);
                            w = c.img_w;
                            h = c.img_h;
                        }
                        Err(e) => {
                            err = Some(e);
                            break;
                        }
                    }
                }
                if let Some(e) = err {
                    out.json(json!({"id": id, "ok": false, "error": e}));
                } else {
                    caps.sort_by(|a, b| a.partial_cmp(b).unwrap());
                    encs.sort_by(|a, b| a.partial_cmp(b).unwrap());
                    tots.sort_by(|a, b| a.partial_cmp(b).unwrap());
                    let avg_bytes = bytes.iter().sum::<f64>() / bytes.len().max(1) as f64;
                    let mut res = json!({
                        "id": id, "ok": true, "n": n, "image": format!("{w}x{h}"),
                        "capture_ms": {"p50": round1(pct(&caps, 0.5)), "p95": round1(pct(&caps, 0.95))},
                        "encode_ms": {"p50": round1(pct(&encs, 0.5)), "p95": round1(pct(&encs, 0.95))},
                        "total_ms": {"p50": round1(pct(&tots, 0.5)), "p95": round1(pct(&tots, 0.95))},
                        "jpeg_bytes_avg": avg_bytes.round() as i64,
                    });
                    if req.get("uia").and_then(|v| v.as_bool()).unwrap_or(false) {
                        if let (Some(u), Some(fg)) = (&st.uia, windows::foreground_window()) {
                            let hwnd = fg["hwnd"].as_i64().unwrap_or(0);
                            let mut uias = Vec::new();
                            let mut counts = Vec::new();
                            for _ in 0..n.min(8) {
                                let t0 = Instant::now();
                                let els = u.enumerate(hwnd, 120, 1100, 8);
                                uias.push(t0.elapsed().as_secs_f64() * 1000.0);
                                counts.push(els.len() as f64);
                            }
                            uias.sort_by(|a, b| a.partial_cmp(b).unwrap());
                            let avg_els = counts.iter().sum::<f64>() / counts.len().max(1) as f64;
                            if let Some(obj) = res.as_object_mut() {
                                obj.insert("uia_ms".into(), json!({"p50": round1(pct(&uias, 0.5)), "p95": round1(pct(&uias, 0.95))}));
                                obj.insert("uia_elements_avg".into(), json!(avg_els.round() as i64));
                            }
                        }
                    }
                    out.json(res);
                }
            }
            "shutdown" => {
                st.stop_stream();
                out.json(json!({"id": id, "ok": true, "bye": true}));
                shutdown = true;
            }
            other => out.json(json!({"id": id, "ok": false, "error": format!("comando desconhecido: {other}")})),
        }
        if shutdown {
            break;
        }
    }
    st.stop_stream();
}
