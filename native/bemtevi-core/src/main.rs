//! bemtevi-core: native speed core for bemtevi (Windows).
//!
//! Subcommands:
//!   bemtevi-core [serve]                         JSON-lines server on stdio (used by the Python client)
//!   bemtevi-core bench [--n 20] [--width 1280] [--quality 72] [--uia]
//!   bemtevi-core capture [out.jpg] [--width 1280] [--quality 72] [--no-cursor]
//!   bemtevi-core uia [--hwnd N] [--max 120]
//!   bemtevi-core info
//!   bemtevi-core version

use bemtevi_core::{capture, server, uia, windows};

use std::io::Write;
use std::time::Instant;

use serde_json::json;

fn flag_value(args: &[String], name: &str) -> Option<String> {
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned()
}

fn has_flag(args: &[String], name: &str) -> bool {
    args.iter().any(|a| a == name)
}

fn primary_monitor() -> capture::RectI {
    let mons = windows::monitors();
    let m = &mons[0];
    capture::RectI {
        l: m["left"].as_i64().unwrap_or(0) as i32,
        t: m["top"].as_i64().unwrap_or(0) as i32,
        w: m["width"].as_i64().unwrap_or(1920) as i32,
        h: m["height"].as_i64().unwrap_or(1080) as i32,
    }
}

fn pct(sorted: &[f64], p: f64) -> f64 {
    if sorted.is_empty() {
        return 0.0;
    }
    let idx = (((sorted.len() - 1) as f64) * p).round() as usize;
    sorted[idx.min(sorted.len() - 1)]
}

fn main() {
    windows::enable_dpi_awareness();
    let args: Vec<String> = std::env::args().skip(1).collect();
    let cmd = args.first().map(|s| s.as_str()).unwrap_or("serve");
    match cmd {
        "serve" => server::serve(),
        "version" | "--version" | "-V" => println!("bemtevi-core {}", server::VERSION),
        "info" => {
            windows::enable_dpi_awareness();
            let (cx, cy) = windows::cursor_pos();
            let v = json!({
                "version": server::VERSION, "pid": std::process::id(),
                "self_elevated": windows::self_elevated(), "monitors": windows::monitors(),
                "foreground": windows::foreground_window(), "cursor": [cx, cy],
            });
            println!("{}", serde_json::to_string_pretty(&v).unwrap());
        }
        "capture" => {
            let out = args.get(1).filter(|a| !a.starts_with("--")).cloned().unwrap_or_else(|| "bemtevi-capture.jpg".into());
            let width: u32 = flag_value(&args, "--width").and_then(|v| v.parse().ok()).unwrap_or(1280);
            let quality: u8 = flag_value(&args, "--quality").and_then(|v| v.parse().ok()).unwrap_or(72);
            let cursor = !has_flag(&args, "--no-cursor");
            let mon = primary_monitor();
            match capture::capture(mon, None, width, cursor, quality) {
                Ok(c) => {
                    let _ = std::fs::write(&out, &c.jpeg);
                    let mut h = capture::capture_header(&c);
                    h["path"] = json!(out);
                    println!("{}", h);
                }
                Err(e) => {
                    eprintln!("erro: {e}");
                    std::process::exit(1);
                }
            }
        }
        "uia" => {
            let hwnd: i64 = flag_value(&args, "--hwnd")
                .and_then(|v| v.parse().ok())
                .or_else(|| windows::foreground_window().and_then(|w| w["hwnd"].as_i64()))
                .unwrap_or(0);
            let max: usize = flag_value(&args, "--max").and_then(|v| v.parse().ok()).unwrap_or(120);
            let t0 = Instant::now();
            match uia::Uia::new() {
                Ok(u) => {
                    let els = u.enumerate(hwnd, max, 1500, 8);
                    let elapsed = t0.elapsed().as_secs_f64() * 1000.0;
                    println!("{}", json!({"ok": true, "hwnd": hwnd, "count": els.len(), "ms": elapsed, "elements": els}));
                }
                Err(e) => {
                    eprintln!("erro UIA: {e}");
                    std::process::exit(1);
                }
            }
        }
        "bench" => {
            let n: usize = flag_value(&args, "--n").and_then(|v| v.parse().ok()).unwrap_or(20);
            let width: u32 = flag_value(&args, "--width").and_then(|v| v.parse().ok()).unwrap_or(1280);
            let quality: u8 = flag_value(&args, "--quality").and_then(|v| v.parse().ok()).unwrap_or(72);
            let mon = primary_monitor();
            let _ = capture::capture(mon, None, width, true, quality);
            let mut caps = Vec::new();
            let mut encs = Vec::new();
            let mut tots = Vec::new();
            let mut bytes = Vec::new();
            let mut last = None;
            for _ in 0..n {
                let t0 = Instant::now();
                match capture::capture(mon, None, width, true, quality) {
                    Ok(c) => {
                        caps.push(c.capture_ms);
                        encs.push(c.encode_ms);
                        tots.push(t0.elapsed().as_secs_f64() * 1000.0);
                        bytes.push(c.jpeg.len() as f64);
                        if last.is_none() {
                            last = Some((c.img_w, c.img_h));
                        }
                    }
                    Err(e) => {
                        eprintln!("erro: {e}");
                        std::process::exit(1);
                    }
                }
            }
            caps.sort_by(|a, b| a.partial_cmp(b).unwrap());
            encs.sort_by(|a, b| a.partial_cmp(b).unwrap());
            tots.sort_by(|a, b| a.partial_cmp(b).unwrap());
            let mut res = json!({
                "ok": true, "n": n, "image": format!("{}x{}", last.unwrap().0, last.unwrap().1),
                "capture_ms": {"p50": pct(&caps, 0.5), "p95": pct(&caps, 0.95)},
                "encode_ms": {"p50": pct(&encs, 0.5), "p95": pct(&encs, 0.95)},
                "total_ms": {"p50": pct(&tots, 0.5), "p95": pct(&tots, 0.95)},
                "jpeg_bytes_avg": (bytes.iter().sum::<f64>() / bytes.len().max(1) as f64).round() as i64,
            });
            if has_flag(&args, "--uia") {
                if let (Ok(u), Some(fg)) = (uia::Uia::new(), windows::foreground_window()) {
                    let hwnd = fg["hwnd"].as_i64().unwrap_or(0);
                    let mut uias = Vec::new();
                    let mut cnt = 0usize;
                    for _ in 0..n.min(8) {
                        let t0 = Instant::now();
                        let els = u.enumerate(hwnd, 120, 1100, 8);
                        uias.push(t0.elapsed().as_secs_f64() * 1000.0);
                        cnt = els.len();
                    }
                    uias.sort_by(|a, b| a.partial_cmp(b).unwrap());
                    res["uia_ms"] = json!({"p50": pct(&uias, 0.5), "p95": pct(&uias, 0.95)});
                    res["uia_elements"] = json!(cnt);
                    res["uia_window"] = json!(fg["title"]);
                }
            }
            println!("{}", serde_json::to_string_pretty(&res).unwrap());
        }
        other => {
            let _ = writeln!(std::io::stderr(), "comando desconhecido: {other}");
            eprintln!("uso: bemtevi-core [serve|bench|capture|uia|info|version]");
            std::process::exit(2);
        }
    }
}
