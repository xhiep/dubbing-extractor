//! Tách nhạc nền (HDemucs qua onnxruntime) và nghe lời (whisper.cpp) (bản gốc: vocal_isolator.py, whisper_engine.py).
use crate::{ocr, proc::*};
use dub_core::{config::Config, round_n};
use ort::value::Tensor;
use serde_json::{json, Value};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::mpsc;

const N: usize = 441_000; // model nhận đúng 10 giây hai kênh 44,1 kHz
const LAP: usize = 44_100;

/// Nối các đoạn 10 giây chồng nhau 1 giây bằng chuyển dần. Trả phần đã chắc chắn, giữ phần chồng trong `tail`.
fn join(new: Vec<f32>, tail: &mut Vec<f32>, last: bool) -> Vec<f32> {
    let mut v = new; for (i, t) in tail.iter().enumerate() { let k = (i / 2) as f32 / (LAP - 1) as f32; if let Some(x) = v.get_mut(i) { *x = t * (1.0 - k) + *x * k; } }
    *tail = if last { vec![] } else { v.split_off(v.len() - LAP * 2) }; v
}
fn split(audio: &Path, out: [&Path; 2], gpu: bool) -> R<()> {
    log(format!("->  Tách nhạc nền & giọng gốc (HDemucs, {})...", if gpu { "GPU" } else { "CPU" })); let total = crate::media::duration(audio).max(0.1); let mut net = ocr::session("hdemucs.onnx", if gpu { ocr::On::Gpu(&[]) } else { ocr::On::Cpu })?;
    let part = out.map(|p| p.with_extension("part.wav")); let pcm = ["-f", "f32le", "-ar", "44100", "-ac", "2"]; let (tx, rx) = mpsc::sync_channel::<Vec<f32>>(2);
    let r = std::thread::scope(|s| -> R<()> {
        let (send, save): (Vec<_>, Vec<_>) = part.iter().map(|p| {
            let (tx, rx) = mpsc::sync_channel::<Vec<f32>>(4); let mut c = ffmpeg(); c.args(["-v", "error", "-y"]).args(pcm).args(["-i", "-", "-c:a", "pcm_s16le"]).arg(p);
            (tx, s.spawn(move || feed(c, |o| { for v in rx { o.write_all(&v.iter().flat_map(|x| x.to_le_bytes()).collect::<Vec<_>>())?; } Ok(()) })))
        }).unzip();
        let read = s.spawn(move || { let mut c = ffmpeg(); c.args(["-v", "error"]).arg("-i").arg(audio).arg("-vn").args(pcm).arg("-"); let mut b = vec![]; let r = chunks(c, LAP * 8, |d| { b.extend(d.chunks_exact(4).map(|x| f32::from_le_bytes([x[0], x[1], x[2], x[3]]))); while b.len() > N * 2 { let v = b[..N * 2].to_vec(); b.drain(..(N - LAP) * 2); if tx.send(v).is_err() { return false; } } true }); let _ = tx.send(b); r });
        let (mut tail, mut done, mut told): ([Vec<f32>; 2], usize, i64) = (Default::default(), 0, 0);
        for x in rx {
            // đoạn dài đúng N vẫn có thể là đoạn cuối: chỉ đoạn cuối mới không được cắt tiếp
            let last = x.len() < N * 2 || done as f64 / 44100.0 + 10.0 >= total + 1.0; let len = x.len(); let mut p: Vec<f32> = vec![0.0; N * 2]; for (i, v) in x.iter().enumerate() { p[i % 2 * N + i / 2] = *v; }
            let e = |e: ort::Error| format!("HDemucs lỗi: {e}"); let t = Tensor::from_array(([1usize, 2, N], p)).map_err(e)?; let o = net.run(ort::inputs![t]).map_err(e)?;
            for k in 0..2 { let (_, v) = o[k].try_extract_tensor::<f32>().map_err(e)?; let v = (0..len).map(|i| v[i % 2 * N + i / 2]).collect(); let _ = send[k].send(join(v, &mut tail[k], last)); }
            done += N - LAP; let p = (done as f64 / 44100.0 / total * 100.0).min(100.0) as i64; if p >= told + 10 { told = p; log(format!("  Tách nhạc nền: {p}%")); }
        }
        for (tx, t) in send.into_iter().zip(tail) { if !t.is_empty() { let _ = tx.send(t); } } read.join().map_err(|_| "Đọc tiếng lỗi")??; for w in save { w.join().map_err(|_| "Ghi tiếng lỗi")??; } Ok(())
    });
    if let Err(e) = r { for p in &part { let _ = std::fs::remove_file(p); } return Err(e); } for (p, o) in part.iter().zip(out) { std::fs::rename(p, o).map_err(|e| format!("Không ghi được {}: {e}", o.display()))?; } log("✓  Đã tách giọng và nhạc nền."); Ok(())
}
/// Tệp giọng đã tách nhạc; lỗi thì dùng tiếng gốc.
fn stems(audio: &Path) -> PathBuf {
    let (v, m) = (audio.with_file_name("audio_giong_noi.wav"), audio.with_file_name("audio_nhac_nen.wav")); let has = |p: &Path| p.metadata().is_ok_and(|m| m.len() > 44); if has(&v) && has(&m) { log("->  Dùng tệp giọng và nhạc đã tách sẵn."); return v; }
    let r = split(audio, [&v, &m], true).or_else(|e| { log(format!("! {e}; chuyển sang CPU...")); split(audio, [&v, &m], false) }); match r { Ok(()) => v, Err(e) => { log(format!("! Bỏ qua tách nhạc nền ({e}); dùng tiếng gốc.")); audio.into() } }
}

/// Whisper ghi mốc theo cửa sổ 30 giây nên hay gộp cả khoảng im: siết câu lại theo mốc từng chữ.
fn rows(v: &Value) -> Vec<Value> {
    let ms = |v: &Value| v.as_f64().unwrap_or(0.0) / 1000.0;
    v["transcription"].as_array().into_iter().flatten().filter_map(|s| {
        let t = s["text"].as_str()?.trim(); if t.is_empty() { return None; } let (a, b) = (ms(&s["offsets"]["from"]), ms(&s["offsets"]["to"]));
        let w: Vec<(f64, f64)> = s["tokens"].as_array().into_iter().flatten().filter(|t| !t["text"].as_str().unwrap_or("[_").trim().is_empty() && !t["text"].as_str().unwrap_or("").starts_with("[_")).map(|t| (t["t_dtw"].as_f64().filter(|x| *x >= 0.0).map_or(ms(&t["offsets"]["from"]), |x| x / 100.0), ms(&t["offsets"]["to"]))).collect();
        let (mut x, mut y) = (a, b); if let (Some(f), Some(l)) = (w.first(), w.last()) { let (p, q) = (a.max(f.0 - 0.04), b.min(l.0.max(l.1) + 0.08)); if q > p + 0.08 { (x, y) = (p, q); } } Some(json!({"start": round_n(x, 3), "end": round_n(y, 3), "text": t}))
    }).collect()
}
/// Nghe lời thoại, đã tách nhạc nếu bật.
pub fn transcribe(c: &Config, audio: &Path) -> R<Vec<Value>> {
    let _turn = crate::voice::gpu_turn("nghe lời thoại", 5); let src = if c.b("isolate_vocals") { stems(audio) } else { audio.into() };
    let dir = ocr::models().join("whisper"); let (name, dtw) = match c.s("whisper_model") { "large" | "large-v3" => ("large-v3", "large.v3"), m => (m, m) }; let model = dir.join(format!("ggml-{name}.bin")); if !model.is_file() { return Err(format!("Thiếu model nghe lời {}. Chọn mức khác trong \"Độ kỹ khi nghe\".", model.display())); }
    let (wav, out) = (audio.with_file_name("_nghe.wav"), audio.with_file_name("_nghe")); let mut k = ffmpeg(); k.args(["-v", "error", "-y"]).arg("-i").arg(&src).args(["-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le"]).arg(&wav); run(k, "Không đọc được tiếng của video")?;
    let lang = c.s("source_language"); let mut r = Err(String::new());
    for gpu in [true, false] {
        log(format!("->  Whisper [{name}] đang nghe ({})...", if gpu { "GPU" } else { "CPU" })); let mut told = 0;
        // -mc 0: câu trước nghe sai không kéo theo câu sau; -nfa: cần cho mốc từng chữ
        let mut k = cmd(dir.join("whisper-cli.exe")); k.current_dir(&dir).arg("-m").arg(&model).arg("-f").arg(&wav).arg("-of").arg(&out).args(["-l", if lang.is_empty() { "auto" } else { lang }, "-ojf", "-pp", "-mc", "0", "-nfa", "-dtw", dtw, "-t", "8"]); if !gpu { k.arg("-ng"); }
        r = run_with(k, |l| if let Some(p) = l.split("progress =").nth(1).and_then(|p| p.trim().trim_end_matches('%').parse::<i64>().ok()) { if p >= told + 10 { told = p; log(format!("  Nghe lời thoại: {p}%")); } }).and_then(|(ok, _, e)| if ok { Ok(()) } else { Err(format!("Whisper lỗi: {}", tail(&e, 400))) });
        match &r { Ok(()) => break, Err(e) if gpu => log(format!("! {e}; thử lại bằng CPU...")), _ => {} }
    }
    let _ = std::fs::remove_file(&wav); r?; let j = out.with_extension("json"); let t = std::fs::read(&j).map_err(|e| format!("Whisper không trả kết quả: {e}"))?; let _ = std::fs::remove_file(&j);
    // chữ Hán bị cắt giữa hai mẩu cho ra byte lẻ trong JSON
    let v: Value = serde_json::from_str(&String::from_utf8_lossy(&t)).map_err(|e| format!("Kết quả Whisper hỏng: {e}"))?; let v = rows(&v); log(format!("✓  Whisper nghe được {} câu.", v.len())); Ok(v)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn noi_doan() { let mut t = vec![]; let a = join(vec![1.0; N * 2], &mut t, false); assert_eq!((a.len(), t.len()), ((N - LAP) * 2, LAP * 2)); let b = join(vec![3.0; LAP * 4], &mut t, true); assert_eq!((b[0], b[LAP * 2 - 1], b[LAP * 2], b.len(), t.len()), (1.0, 3.0, 3.0, LAP * 4, 0)); }
    #[test] fn siet_moc() {
        let v = json!({"transcription": [{"offsets": {"from": 0, "to": 5000}, "text": " 你好", "tokens": [{"text": "[_BEG_]", "offsets": {"from": 0, "to": 0}, "t_dtw": -1}, {"text": "你好", "offsets": {"from": 900, "to": 2000}, "t_dtw": 120}]}, {"offsets": {"from": 1, "to": 2}, "text": " "}]});
        assert_eq!(rows(&v), [json!({"start": 1.16, "end": 2.08, "text": "你好"})]);
    }
    /// Đo tay: NGHE_TIENG=<tệp tiếng> cargo test --release -- --ignored nghe_that --nocapture
    #[test] #[ignore] fn nghe_that() {
        std::env::set_current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")).unwrap(); let t = std::time::Instant::now(); let mut c = Config::load(Path::new("config.json")); if let Ok(m) = std::env::var("NGHE_MODEL") { c.set("whisper_model", m); }
        let v = transcribe(&c, Path::new(&std::env::var("NGHE_TIENG").unwrap())).unwrap(); println!("KQ {}", json!(v)); println!("{:.1}s", t.elapsed().as_secs_f64());
    }
    /// Đo tay: TACH_TIENG=<tệp tiếng> TACH_RA=<thư mục> TACH_GPU=1 cargo test --release -- --ignored tach_that --nocapture
    #[test] #[ignore] fn tach_that() {
        std::env::set_current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")).unwrap(); let e = |k: &str| std::env::var(k).unwrap(); let t = std::time::Instant::now(); let d = PathBuf::from(e("TACH_RA")); let _g = std::env::var("TACH_GPU").is_ok().then(|| crate::voice::gpu_turn("tách nhạc", 2)); split(Path::new(&e("TACH_TIENG")), [&d.join("giong.wav"), &d.join("nhac.wav")], _g.is_some()).unwrap(); println!("{:.1}s", t.elapsed().as_secs_f64());
    }
}
