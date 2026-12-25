//! Bộ xử lý của app lồng tiếng. Dòng đầu stdin là một lệnh JSON, mỗi dòng stdout là một sự kiện JSON
//! ("log", "partial", rồi đúng một "done" hoặc "failed"). Đóng stdin là dừng êm.
mod check;
mod cli;
mod download;
mod dub;
mod export;
mod find;
mod flow;
mod hear;
mod inpaint;
mod listen;
mod logo;
mod media;
mod net;
mod ocr;
mod proc;
mod thumb;
mod topbox;
mod translate;
mod voice;
mod wave;
mod yt;
use proc::*;
use serde_json::{json, Value};
use std::path::Path;

/// VoiceStudio do app mở sống lâu hơn bộ xử lý; nó thừa kế đường ống của ta thì bên đọc không bao giờ thấy ta đã thoát.
fn keep_pipes_private() {
    use std::os::windows::io::AsRawHandle;
    extern "system" { fn SetHandleInformation(h: *mut std::ffi::c_void, mask: u32, flags: u32) -> i32; }
    // SAFETY: handle chuẩn của chính tiến trình này; hàm chỉ tắt cờ HANDLE_FLAG_INHERIT (1).
    for h in [std::io::stdin().as_raw_handle(), std::io::stdout().as_raw_handle(), std::io::stderr().as_raw_handle()] { unsafe { SetHandleInformation(h, 1, 0); } }
}
fn main() {
    keep_pipes_private();
    let a: Vec<String> = std::env::args().skip(1).collect(); if !a.is_empty() { std::process::exit(cli::main(&a)); }
    let mut l = String::new(); let _ = std::io::stdin().read_line(&mut l);
    let c: Value = match serde_json::from_str(&l) { Ok(c) => c, Err(e) => { emit(json!({"ev": "failed", "text": format!("Lệnh hỏng: {e}")})); std::process::exit(1) } };
    root(); watch_stdin();
    match dispatch(&c) { Ok(v) => emit(v), Err(e) => { emit(json!({"ev": "failed", "text": e})); std::process::exit(1) } }
}
fn dispatch(c: &Value) -> R<Value> {
    let cfg = flow::config(); let s = |k: &str| c[k].as_str().unwrap_or("");
    match s("cmd") {
        "process" => flow::process(s("source"), c["resume"] == true).map(|d| json!({"ev": "done", "dir": d})).map_err(|e| format!("{e} — bấm Bắt đầu để làm tiếp từ bước đang dở.")),
        "export" => export::export(Path::new(s("dir")), c["burn_sub"] == true, &flow::style(&cfg)).map(|f| json!({"ev": "done", "dir": c["dir"], "file": f})),
        "voices" => voice::voices(&voice::base(&cfg), &cfg).map(|v| json!({"ev": "done", "voices": v})),
        "say" => {
            let (b, p, who) = (voice::base(&cfg), Path::new(s("path")), cfg.s("dub_preset_voice")); { let _turn = voice::gpu_turn("tạo một câu giọng", 1); voice::ensure(&b, &cfg)?; voice::synth(s("text"), who, &b, p, &cfg)?; }
            if c["key"] == true { let _ = std::fs::write(p.with_extension("key"), voice::key(s("text"), who, &b)); }
            Ok(json!({"ev": "done", "path": p, "ms": dub_core::round_i(wave::Wav::open(p).map_or_else(|| media::duration(p), |w| w.secs()) * 1000.0).max(40)}))
        }
        "import_file" => flow::from_ai(s("source"), Path::new(s("path"))).map(|n| json!({"ev": "done", "count": n})),
        "export_file" => flow::to_ai(s("source")).map(|(a, b)| json!({"ev": "done", "path": a, "prompt": b})),
        o => Err(format!("Lệnh lạ: {o}")),
    }
}
