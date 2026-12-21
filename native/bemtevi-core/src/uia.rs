//! UI Automation: FindAll(Subtree) once + lazy per-property reads with early filters.
//! (Measured on this machine: a cached tree walk is ~5-15x slower than FindAll + GetCurrentPropertyValue.)

use std::ffi::c_void;
use std::time::Instant;

use serde_json::{json, Value};
use windows::core::{BSTR, VARIANT};
use windows::Win32::Foundation::HWND;
use windows::Win32::System::Com::{CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED, SAFEARRAY};
use windows::Win32::System::Ole::{
    SafeArrayAccessData, SafeArrayDestroy, SafeArrayGetLBound, SafeArrayGetUBound, SafeArrayUnaccessData,
};
use windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, IUIAutomationCondition, TreeScope_Subtree,
    UIA_AutomationIdPropertyId, UIA_BoundingRectanglePropertyId, UIA_ControlTypePropertyId,
    UIA_IsEnabledPropertyId, UIA_IsOffscreenPropertyId, UIA_IsPasswordPropertyId, UIA_NamePropertyId,
    UIA_RuntimeIdPropertyId,
};

#[repr(C)]
struct RawVariant {
    vt: u16,
    r1: u16,
    r2: u16,
    r3: u16,
    data: [usize; 2],
}

unsafe fn safe_array_slice<T: Copy>(arr: *const SAFEARRAY) -> Option<Vec<T>> {
    if arr.is_null() {
        return None;
    }
    let lb = SafeArrayGetLBound(arr, 1).ok()?;
    let ub = SafeArrayGetUBound(arr, 1).ok()?;
    let n = (ub - lb + 1).max(0) as usize;
    if n == 0 {
        return Some(Vec::new());
    }
    let mut pdata: *mut c_void = std::ptr::null_mut();
    SafeArrayAccessData(arr, &mut pdata).ok()?;
    let slice = std::slice::from_raw_parts(pdata as *const T, n);
    let out = slice.to_vec();
    let _ = SafeArrayUnaccessData(arr);
    Some(out)
}

/// Extract a SAFEARRAY of fixed-size elements (f64 for rectangles, i32 for runtime ids).
unsafe fn variant_array<T: Copy>(v: &VARIANT) -> Option<Vec<T>> {
    let raw = &*(v as *const VARIANT as *const RawVariant);
    if raw.vt & 0x2000 == 0 {
        return None;
    }
    safe_array_slice::<T>(raw.data[0] as *const SAFEARRAY)
}

fn v_str(v: &VARIANT) -> String {
    match BSTR::try_from(v) {
        Ok(b) => b.to_string(),
        Err(_) => String::new(),
    }
}

fn v_bool(v: &VARIANT) -> Option<bool> {
    bool::try_from(v).ok()
}

fn v_i32(v: &VARIANT) -> Option<i32> {
    i32::try_from(v).ok()
}

fn v_rect(v: &VARIANT) -> Option<(i64, i64, i64, i64)> {
    // UIA's BoundingRectangle VARIANT array is [left, top, width, height] (doubles).
    let arr: Vec<f64> = unsafe { variant_array::<f64>(v) }?;
    if arr.len() < 4 {
        return None;
    }
    let l = arr[0].round() as i64;
    let t = arr[1].round() as i64;
    let w = arr[2].round() as i64;
    let h = arr[3].round() as i64;
    if w < 2 || h < 2 {
        return None;
    }
    Some((l, t, l + w, t + h))
}

fn v_rid(v: &VARIANT) -> Vec<i32> {
    unsafe { variant_array::<i32>(v) }.unwrap_or_default()
}

/// UIA control-type id → Python uiautomation's ControlTypeName ("ButtonControl", "EditControl"...).
pub fn control_type_name(ct: i32) -> &'static str {
    match ct {
        50000 => "ButtonControl",
        50001 => "CalendarControl",
        50002 => "CheckBoxControl",
        50003 => "ComboBoxControl",
        50004 => "EditControl",
        50005 => "HyperlinkControl",
        50006 => "ImageControl",
        50007 => "ListItemControl",
        50008 => "ListControl",
        50009 => "MenuControl",
        50010 => "MenuBarControl",
        50011 => "MenuItemControl",
        50012 => "ProgressBarControl",
        50013 => "RadioButtonControl",
        50014 => "ScrollBarControl",
        50015 => "SliderControl",
        50016 => "SpinnerControl",
        50017 => "StatusBarControl",
        50018 => "TabControl",
        50019 => "TabItemControl",
        50020 => "TextControl",
        50021 => "ToolBarControl",
        50022 => "ToolTipControl",
        50023 => "TreeControl",
        50024 => "TreeItemControl",
        50025 => "CustomControl",
        50026 => "GroupControl",
        50027 => "ThumbControl",
        50028 => "DataGridControl",
        50029 => "DataItemControl",
        50030 => "DocumentControl",
        50031 => "SplitButtonControl",
        50032 => "WindowControl",
        50033 => "PaneControl",
        50034 => "HeaderControl",
        50035 => "HeaderItemControl",
        50036 => "TableControl",
        50037 => "TitleBarControl",
        50038 => "SeparatorControl",
        50039 => "SemanticZoomControl",
        50040 => "AppBarControl",
        _ => "CustomControl",
    }
}

fn name_ok_without_name(role: &str) -> bool {
    matches!(
        role,
        "EditControl"
            | "ButtonControl"
            | "CheckBoxControl"
            | "ComboBoxControl"
            | "RadioButtonControl"
            | "ListItemControl"
            | "MenuItemControl"
            | "TabItemControl"
            | "HyperlinkControl"
            | "DocumentControl"
            | "TextControl"
            | "SpinnerControl"
            | "SliderControl"
            | "TreeItemControl"
            | "DataItemControl"
            | "SplitButtonControl"
            | "ImageControl"
    )
}

pub struct Uia {
    automation: IUIAutomation,
    true_cond: IUIAutomationCondition,
    com_initialized: bool,
}

impl Uia {
    pub fn new() -> Result<Uia, String> {
        unsafe {
            let hr = CoInitializeEx(None, COINIT_MULTITHREADED);
            let com_initialized = hr.is_ok();
            let automation: IUIAutomation = CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)
                .map_err(|e| format!("CoCreateInstance(CUIAutomation): {e}"))?;
            let true_cond = automation.CreateTrueCondition().map_err(|e| format!("true condition: {e}"))?;
            Ok(Uia { automation, true_cond, com_initialized })
        }
    }

    fn focus_rid(&self) -> Vec<i32> {
        unsafe {
            match self.automation.GetFocusedElement() {
                Ok(fe) => match fe.GetRuntimeId() {
                    Ok(ptr) => {
                        let out = safe_array_slice::<i32>(ptr).unwrap_or_default();
                        let _ = SafeArrayDestroy(ptr);
                        out
                    }
                    Err(_) => Vec::new(),
                },
                Err(_) => Vec::new(),
            }
        }
    }

    /// Mirror of uia.enumerate_window_elements: visible, non-degenerate elements; unnamed structural
    /// containers skipped; unnamed inputs/buttons kept; ids assigned in tree order starting at 1.
    pub fn enumerate(&self, hwnd: i64, max_elements: usize, budget_ms: u64, _max_depth: usize) -> Vec<Value> {
        let t0 = Instant::now();
        let deadline = std::time::Duration::from_millis(budget_ms.max(50));
        let mut out: Vec<Value> = Vec::new();
        if hwnd == 0 {
            return out;
        }
        let root = match unsafe { self.automation.ElementFromHandle(HWND(hwnd as usize as *mut c_void)) } {
            Ok(r) => r,
            Err(_) => return out,
        };
        let arr = match unsafe { root.FindAll(TreeScope_Subtree, &self.true_cond) } {
            Ok(a) => a,
            Err(_) => return out,
        };
        let n = unsafe { arr.Length() }.unwrap_or(0);
        let focus_rid = self.focus_rid();
        let mut next_id: i64 = 1;
        for i in 0..n {
            if out.len() >= max_elements || t0.elapsed() >= deadline {
                break;
            }
            let el = match unsafe { arr.GetElement(i) } {
                Ok(e) => e,
                Err(_) => continue,
            };
            // 1) offscreen first (cheapest skip)
            if let Ok(v) = unsafe { el.GetCurrentPropertyValue(UIA_IsOffscreenPropertyId) } {
                if v_bool(&v).unwrap_or(false) {
                    continue;
                }
            }
            // 2) bounding rectangle
            let rect = match unsafe { el.GetCurrentPropertyValue(UIA_BoundingRectanglePropertyId) } {
                Ok(v) => match v_rect(&v) {
                    Some(r) => r,
                    None => continue,
                },
                Err(_) => continue,
            };
            // 3) control type + name
            let ct = match unsafe { el.GetCurrentPropertyValue(UIA_ControlTypePropertyId) } {
                Ok(v) => v_i32(&v).unwrap_or(0),
                Err(_) => 0,
            };
            let role = control_type_name(ct);
            let name = match unsafe { el.GetCurrentPropertyValue(UIA_NamePropertyId) } {
                Ok(v) => v_str(&v)
                    .trim()
                    .replace('\r', " ")
                    .replace('\n', " ")
                    .chars()
                    .take(120)
                    .collect::<String>(),
                Err(_) => String::new(),
            };
            // FindAll pre-order: index 0 is the root (depth 0); others are approximated at depth 1, which
            // matches the Python filter (unnamed containers are skipped at any depth > 0).
            if i > 0 && name.is_empty() && !role.is_empty() && !name_ok_without_name(role) {
                continue;
            }
            // 4) remaining properties only for kept elements
            let password = match unsafe { el.GetCurrentPropertyValue(UIA_IsPasswordPropertyId) } {
                Ok(v) => v_bool(&v).unwrap_or(false),
                Err(_) => false,
            };
            let enabled = match unsafe { el.GetCurrentPropertyValue(UIA_IsEnabledPropertyId) } {
                Ok(v) => v_bool(&v).unwrap_or(true),
                Err(_) => true,
            };
            let aid = match unsafe { el.GetCurrentPropertyValue(UIA_AutomationIdPropertyId) } {
                Ok(v) => v_str(&v).chars().take(60).collect::<String>(),
                Err(_) => String::new(),
            };
            let rid = match unsafe { el.GetCurrentPropertyValue(UIA_RuntimeIdPropertyId) } {
                Ok(v) => v_rid(&v),
                Err(_) => Vec::new(),
            };
            let rid_str = rid.iter().map(|v| v.to_string()).collect::<Vec<_>>().join(".");
            let focused = !focus_rid.is_empty() && rid == focus_rid;
            let depth: usize = if i == 0 { 0 } else { 1 };
            out.push(json!({
                "id": next_id,
                "role": role,
                "name": name,
                "rect": [rect.0, rect.1, rect.2, rect.3],
                "focused": focused,
                "password": password,
                "enabled": enabled,
                "automation_id": aid,
                "runtime_id": rid_str,
                "depth": depth,
            }));
            next_id += 1;
        }
        out
    }

    /// Same heuristic as uia.validate_element: runtime id match or same role/name with center near.
    pub fn validate(&self, hwnd: i64, role: &str, name: &str, runtime_id: &str, rect: [i64; 4], budget_ms: u64) -> bool {
        let current = self.enumerate(hwnd, 220, budget_ms.max(200), 8);
        let rw = (rect[2] - rect[0]).max(1) as f64;
        let rh = (rect[3] - rect[1]).max(1) as f64;
        let cx = (rect[0] + rect[2]) as f64 / 2.0;
        let cy = (rect[1] + rect[3]) as f64 / 2.0;
        for cur in current {
            let crid = cur.get("runtime_id").and_then(|v| v.as_str()).unwrap_or("");
            if !runtime_id.is_empty() && !crid.is_empty() && crid == runtime_id {
                return true;
            }
            if cur.get("role").and_then(|v| v.as_str()).unwrap_or("") == role
                && cur.get("name").and_then(|v| v.as_str()).unwrap_or("") == name
            {
                if let Some(a) = cur.get("rect").and_then(|v| v.as_array()) {
                    if a.len() == 4 {
                        let l = a[0].as_f64().unwrap_or(0.0);
                        let t = a[1].as_f64().unwrap_or(0.0);
                        let rr = a[2].as_f64().unwrap_or(0.0);
                        let b = a[3].as_f64().unwrap_or(0.0);
                        if ((l + rr) / 2.0 - cx).abs() <= rw * 0.35 && ((t + b) / 2.0 - cy).abs() <= rh * 0.35 {
                            return true;
                        }
                    }
                }
            }
        }
        false
    }
}

impl Drop for Uia {
    fn drop(&mut self) {
        if self.com_initialized {
            unsafe { CoUninitialize() };
        }
    }
}
