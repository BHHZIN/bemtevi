//! Binary-safe stdio framing between the Python side and the native core.
//!
//! Requests (Python → Rust) are plain UTF-8 JSON lines on stdin.
//! Responses/events (Rust → Python) are frames on stdout:
//!   [u32 LE total][u32 LE header_len][header JSON][blob bytes]
//! `total = 4 + header_len + blob.len()` (everything after the first u32).

use std::io::{self, Write};
use std::sync::Mutex;

use serde_json::Value;

pub struct Out {
    lock: Mutex<()>,
}

impl Out {
    pub fn new() -> Self {
        Out { lock: Mutex::new(()) }
    }

    pub fn json(&self, value: Value) {
        self.frame(&value, &[]);
    }

    pub fn frame(&self, header: &Value, blob: &[u8]) {
        let hdr = match serde_json::to_vec(header) {
            Ok(v) => v,
            Err(_) => return,
        };
        let total = 4usize + hdr.len() + blob.len();
        let _g = self.lock.lock().unwrap_or_else(|e| e.into_inner());
        let stdout = io::stdout();
        let mut w = stdout.lock();
        let _ = w.write_all(&(total as u32).to_le_bytes());
        let _ = w.write_all(&(hdr.len() as u32).to_le_bytes());
        let _ = w.write_all(&hdr);
        if !blob.is_empty() {
            let _ = w.write_all(blob);
        }
        let _ = w.flush();
    }

    /// Response carrying a binary payload; header JSON gets `blob` = blob_len automatically.
    pub fn blob(&self, mut header: Value, blob: &[u8]) {
        if let Some(obj) = header.as_object_mut() {
            obj.insert("blob".into(), Value::from(blob.len()));
        }
        self.frame(&header, blob);
    }
}
