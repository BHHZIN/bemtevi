//! Synthetic mouse/keyboard input via SendInput, mirroring the Python input path:
//! absolute pointer moves, clicks, wheel and key combos / unicode text.

use std::time::Duration;

use windows::Win32::UI::Input::KeyboardAndMouse::{
    SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, INPUT_MOUSE, KEYBDINPUT, KEYBD_EVENT_FLAGS,
    KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOUSEEVENTF_HWHEEL, MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_RIGHTDOWN,
    MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_WHEEL, MOUSEINPUT, MOUSE_EVENT_FLAGS, VIRTUAL_KEY,
    VK_BACK, VK_CONTROL, VK_DELETE, VK_DOWN, VK_END, VK_ESCAPE, VK_HOME, VK_LEFT, VK_LWIN, VK_MENU,
    VK_NEXT, VK_PRIOR, VK_RETURN, VK_RIGHT, VK_SHIFT, VK_SPACE, VK_TAB, VK_UP,
};
use windows::Win32::UI::WindowsAndMessaging::SetCursorPos;

fn send(inputs: &[INPUT]) -> usize {
    unsafe { SendInput(inputs, std::mem::size_of::<INPUT>() as i32) as usize }
}

fn mouse(flags: MOUSE_EVENT_FLAGS, data: i32) -> INPUT {
    INPUT {
        r#type: INPUT_MOUSE,
        Anonymous: INPUT_0 {
            mi: MOUSEINPUT { dx: 0, dy: 0, mouseData: data as u32, dwFlags: flags, time: 0, dwExtraInfo: 0 },
        },
    }
}

fn key_input(vk: VIRTUAL_KEY, scan: u16, flags: KEYBD_EVENT_FLAGS) -> INPUT {
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT { wVk: vk, wScan: scan, dwFlags: flags, time: 0, dwExtraInfo: 0 },
        },
    }
}

pub fn move_to(x: i32, y: i32) -> bool {
    unsafe { SetCursorPos(x, y).is_ok() }
}

pub fn click(x: i32, y: i32, button: &str, count: u32) -> bool {
    if !move_to(x, y) {
        return false;
    }
    let (down, up) = match button {
        "right" => (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
        "middle" => (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
        _ => (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    };
    for _ in 0..count.max(1) {
        let a = send(&[mouse(down, 0)]);
        std::thread::sleep(Duration::from_millis(30));
        let b = send(&[mouse(up, 0)]);
        if a == 0 || b == 0 {
            return false;
        }
        std::thread::sleep(Duration::from_millis(40));
    }
    true
}

pub fn scroll(x: i32, y: i32, dx: i32, dy: i32) -> bool {
    if !move_to(x, y) {
        return false;
    }
    let mut ok = true;
    if dy != 0 {
        ok &= send(&[mouse(MOUSEEVENTF_WHEEL, -dy * 120)]) > 0;
    }
    if dx != 0 {
        ok &= send(&[mouse(MOUSEEVENTF_HWHEEL, dx * 120)]) > 0;
    }
    ok
}

fn named_key(name: &str) -> Option<VIRTUAL_KEY> {
    let vk = match name {
        "enter" | "return" => VK_RETURN,
        "esc" | "escape" => VK_ESCAPE,
        "tab" => VK_TAB,
        "space" => VK_SPACE,
        "backspace" => VK_BACK,
        "delete" | "del" => VK_DELETE,
        "up" => VK_UP,
        "down" => VK_DOWN,
        "left" => VK_LEFT,
        "right" => VK_RIGHT,
        "home" => VK_HOME,
        "end" => VK_END,
        "pageup" | "pgup" => VK_PRIOR,
        "pagedown" | "pgdn" => VK_NEXT,
        _ => return None,
    };
    Some(vk)
}

fn char_key(c: char) -> Option<(VIRTUAL_KEY, bool)> {
    if c.len_utf16() != 1 {
        return None;
    }
    let mut buf = [0u16; 2];
    let s = c.encode_utf16(&mut buf);
    let scan = unsafe { windows::Win32::UI::Input::KeyboardAndMouse::VkKeyScanW(s[0]) };
    // Only shift is supported here. Never silently discard layout-required Ctrl/Alt.
    if scan == -1 || (scan as u16) & 0xfe00 != 0 {
        return None;
    }
    let vk = VIRTUAL_KEY((scan as u16) & 0xff);
    let shift = (scan as u16) & 0x100 != 0;
    Some((vk, shift))
}

/// Press a combo like "ctrl+s", "alt+tab" or a single named key ("enter").
pub fn press(combo: &str) -> bool {
    let Some(inputs) = combo_inputs(combo) else {
        return false;
    };
    send(&inputs) == inputs.len()
}

fn combo_inputs(combo: &str) -> Option<Vec<INPUT>> {
    let parts: Vec<&str> = combo.split('+').map(str::trim).collect();
    if parts.len() > 5 || parts.iter().any(|p| p.is_empty()) {
        return None;
    }
    let mut mods: Vec<VIRTUAL_KEY> = Vec::new();
    for m in &parts[..parts.len() - 1] {
        let vk = match m.to_lowercase().as_str() {
            "ctrl" | "control" => VK_CONTROL,
            "alt" | "option" => VK_MENU,
            "shift" => VK_SHIFT,
            "win" | "super" => VK_LWIN,
            _ => return None,
        };
        if mods.contains(&vk) {
            return None;
        }
        mods.push(vk);
    }
    let last = parts[parts.len() - 1].to_lowercase();
    let (vk, extra_shift) = if let Some(k) = named_key(&last) {
        (k, false)
    } else {
        let mut chars = last.chars();
        match (chars.next(), chars.next()) {
            (Some(c), None) => char_key(c)?,
            _ => return None,
        }
    };
    let extra_shift = extra_shift && !mods.contains(&VK_SHIFT);
    let mut inputs = Vec::new();
    for m in &mods {
        inputs.push(key_input(*m, 0, KEYBD_EVENT_FLAGS(0)));
    }
    if extra_shift {
        inputs.push(key_input(VK_SHIFT, 0, KEYBD_EVENT_FLAGS(0)));
    }
    inputs.push(key_input(vk, 0, KEYBD_EVENT_FLAGS(0)));
    inputs.push(key_input(vk, 0, KEYEVENTF_KEYUP));
    if extra_shift {
        inputs.push(key_input(VK_SHIFT, 0, KEYEVENTF_KEYUP));
    }
    for m in mods.iter().rev() {
        inputs.push(key_input(*m, 0, KEYEVENTF_KEYUP));
    }
    Some(inputs)
}

/// Type unicode text (layout independent, like the Python KEYEVENTF_UNICODE path).
pub fn type_text(text: &str) -> bool {
    let units: Vec<u16> = text.encode_utf16().collect();
    let mut inputs = Vec::with_capacity(units.len() * 2);
    for u in units {
        inputs.push(key_input(VIRTUAL_KEY(0), u, KEYEVENTF_UNICODE));
        inputs.push(key_input(VIRTUAL_KEY(0), u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP));
    }
    !inputs.is_empty() && send(&inputs) == inputs.len()
}

#[cfg(test)]
mod tests {
    use super::combo_inputs;

    #[test]
    fn reject_invalid_modifiers_without_reporting_success() {
        for invalid in ["enter+tab", "ctrl++enter", "ctrl+control+end", "ctrl+", "", "🦜"] {
            assert!(combo_inputs(invalid).is_none(), "{invalid}");
        }
    }

    #[test]
    fn combinations_release_all_pressed_keys() {
        assert_eq!(combo_inputs("enter").unwrap().len(), 2);
        assert_eq!(combo_inputs("ctrl+shift+tab").unwrap().len(), 6);
    }
}
