//! `config.json` dùng chung với bản Python: giữ mọi khoá lạ, không ghi đè khi tệp cũ đọc không được.
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};

pub fn defaults() -> Map<String, Value> {
    let v = json!({
        "source_input": "", "cover_mode": "blur", "whisper_model": "base", "isolate_vocals": true, "subtitle_source": "both", "burn_sub": false, "subtitle_offset_sec": 0.0, "subtitle_timing_scale": 1.0,
        "video_speed": 1.0, "subtitle_font_scale": 1.0, "subtitle_font_size": 0, "subtitle_margin_px": 0, "subtitle_layout_version": 2, "srt_max_chars_per_line": 45, "cover_band_bottom_pct": 5.0,
        "cover_band_height_pct": 14.0, "auto_logo_cover": true, "logo_ai_inpaint": true, "logo_remove_ai_label": false, "top_box_enabled": false, "top_box_left_pct": 0.0, "top_box_width_pct": 100.0,
        "top_box_height_pct": 8.0, "top_box_text": "LIKE AND SUBSCRIBE", "blur_power": 4, "subtitle_preset": "Custom", "preview_text": "Xem trước phụ đề dòng 1\nDòng 2 sau khi xuống dòng theo cài đặt hiện tại",
        "last_render_dir": "", "enable_dub": false, "review_before_dub": true, "timeline_snap": true, "timeline_ripple": false, "timeline_show_sub": true, "dub_mode": "preset", "dub_backend_mode": "voicestudio",
        "dub_remote_api_base": "http://127.0.0.1:3900", "voicestudio_autostart": true, "voicestudio_path": "", "dub_preset_voice": "", "dub_ref_audio": "", "dub_ref_text": "Day la mau giong de clone.",
        "dub_voice_volume": 1.35, "dub_source_volume": 0.18, "dub_mix_mode": "nen_nho", "tts_preview_text": "Xin chao, day la mau thu giong tieng Viet de kiem tra long tieng.", "ai_translation_enabled": false,
        "translation_allow_google": false, "ai_translation_base_url": "http://localhost:20128/v1", "ai_translation_api_key": "", "ai_translation_model": "", "ui_theme": 0, "ui_mode": 0, "ui_clear": 50
    });
    match v { Value::Object(m) => m, _ => Map::new() }
}

pub struct Config { path: PathBuf, pub v: Map<String, Value> }
impl Config {
    pub fn load(path: &Path) -> Config {
        let mut v = defaults();
        if let Ok(old) = read(path) {
            for (k, d) in v.iter_mut() { if let Some(x) = old.get(k) { *d = x.clone(); } }
            // bản cũ bù lệch bằng subtitle_margin_px; nay sub tự nằm giữa dải nên độ bù về 0
            let ver = match old.get("subtitle_layout_version") { Some(Value::Number(n)) => n.as_f64().map_or(1, |f| f as i64), Some(Value::String(s)) => s.trim().parse().unwrap_or(1), _ => 1 };
            if ver < 2 { v.insert("subtitle_margin_px".into(), json!(0)); v.insert("subtitle_layout_version".into(), json!(2)); }
        }
        Config { path: path.into(), v }
    }
    pub fn save(&self) -> Result<(), String> {
        let mut m = read(&self.path).map_err(|e| format!("Không đọc được config.json nên không ghi đè, tránh mất thiết lập: {e}"))?;
        for (k, x) in &self.v { m.insert(k.clone(), x.clone()); }
        crate::write_atomic(&self.path, &serde_json::to_string_pretty(&Value::Object(m)).map_err(|e| e.to_string())?).map_err(|e| format!("Không lưu được config.json: {e}"))
    }
    pub fn s(&self, k: &str) -> &str { self.v.get(k).and_then(Value::as_str).unwrap_or("") }
    pub fn b(&self, k: &str) -> bool { match self.v.get(k) { Some(Value::Bool(b)) => *b, Some(Value::Number(n)) => n.as_f64() != Some(0.0), _ => false } }
    pub fn f(&self, k: &str) -> f64 { self.v.get(k).and_then(Value::as_f64).unwrap_or(0.0) }
    pub fn set(&mut self, k: &str, x: impl Into<Value>) { self.v.insert(k.into(), x.into()); }
}
/// Tệp chưa có → rỗng; có mà hỏng → lỗi.
fn read(p: &Path) -> Result<Map<String, Value>, String> {
    match std::fs::read_to_string(p) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Map::new()),
        Err(e) => Err(e.to_string()),
        Ok(s) => match serde_json::from_str(&s) { Ok(Value::Object(m)) => Ok(m), Ok(_) => Ok(Map::new()), Err(e) => Err(e.to_string()) },
    }
}
