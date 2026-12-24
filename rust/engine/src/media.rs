//! Đo video và che sub gốc / logo / ô đen (bản gốc: ffmpeg_wrapper.py, cover_band.py, video_encoder.py, cover_at_export.py).
use crate::proc::*;
use dub_core::round_i;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::OnceLock;

pub fn probe(p: &Path, what: &[&str]) -> Value {
    let mut c = ffprobe(); c.args(what).args(["-of", "json"]).arg(p);
    run(c, "ffprobe lỗi").ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null)
}
pub fn dims(p: &Path) -> (i64, i64) { let v = probe(p, &["-select_streams", "v:0", "-show_entries", "stream=width,height"]); let s = &v["streams"][0]; (s["width"].as_i64().unwrap_or(1920), s["height"].as_i64().unwrap_or(1080)) }
fn num(v: &Value) -> f64 { v.as_str().and_then(|s| s.parse().ok()).or(v.as_f64()).unwrap_or(0.0) }
pub fn duration(p: &Path) -> f64 { num(&probe(p, &["-show_entries", "format=duration"])["format"]["duration"]) }
/// (độ dài luồng hình, luồng tiếng, có tiếng không).
pub fn av(p: &Path) -> (f64, f64, bool) {
    let v = probe(p, &["-show_entries", "stream=codec_type,duration"]); let s = v["streams"].as_array().cloned().unwrap_or_default();
    let d = |k: &str| s.iter().filter(|s| s["codec_type"] == k).map(|s| num(&s["duration"])).find(|d| *d > 0.0).unwrap_or(0.0);
    (d("video"), d("audio"), s.iter().any(|s| s["codec_type"] == "audio"))
}

pub fn nvenc() -> bool {
    static N: OnceLock<bool> = OnceLock::new();
    *N.get_or_init(|| { let mut c = ffmpeg(); c.args(["-hide_banner", "-encoders"]); run(c, "").is_ok_and(|b| String::from_utf8_lossy(&b).contains("h264_nvenc")) })
}
pub fn encoder(gpu: bool) -> (&'static [&'static str], &'static str) {
    if gpu { (&["-pix_fmt", "yuv420p", "-c:v", "h264_nvenc", "-preset", "p4", "-cq", "18", "-rc", "vbr", "-b:v", "0"], "NVENC GPU") } else { (&["-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "18", "-preset", "fast"], "libx264 CPU") }
}
pub const AAC: [&str; 6] = ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"];
pub fn mb(p: &Path) -> f64 { p.metadata().map_or(0.0, |m| m.len() as f64) / 1024.0 / 1024.0 }

pub type Rect = (i64, i64, i64, i64);
pub struct Cover { pub mode: String, pub blur: i64, bottom: f64, height: f64, top: Option<[f64; 3]>, pub top_text: String, logos: Vec<[f64; 4]>, pub ai: bool, pub moving: bool }
/// Số hữu hạn; bool và chuỗi hỏng bị loại.
fn finite(v: &Value) -> Option<f64> { match v { Value::Number(n) => n.as_f64(), Value::String(s) => s.trim().parse().ok(), _ => None }.filter(|f: &f64| f.is_finite()) }
impl Cover {
    pub fn from_meta(m: &Value) -> Cover {
        let pct = |k: &str, d: f64| finite(&m[k]).filter(|v| *v >= 0.0).unwrap_or(d);
        let nums = |v: &Value| v.as_array().map(|a| a.iter().map(finite).collect::<Option<Vec<f64>>>()).unwrap_or_default().unwrap_or_default();
        Cover {
            mode: m["cover_mode"].as_str().filter(|s| ["none", "blur", "blackbar"].contains(s)).unwrap_or("blur").into(), blur: round_i(finite(&m["blur_power"]).unwrap_or(4.0)),
            bottom: pct("band_bottom_pct", 5.0), height: pct("band_height_pct", 14.0), top: <[f64; 3]>::try_from(nums(&m["top_box_pct"])).ok(), top_text: m["top_box_text"].as_str().unwrap_or("").into(),
            logos: m["logo_boxes"].as_array().into_iter().flatten().filter_map(|b| <[f64; 4]>::try_from(nums(b)).ok()).filter(|b| b.iter().all(|v| (0.0..=1.0).contains(v)) && b[2] > 0.0 && b[3] > 0.0).collect(),
            ai: m["logo_ai"] == true, moving: m["moving_logo"] == true && m["logo_ai"] == true,
        }
    }
    pub fn band(&self, h: i64) -> Option<(i64, i64)> { if self.mode == "none" { None } else { Some(band(h, self.bottom, self.height)) } }
    pub fn top_box(&self, w: i64, h: i64) -> Option<Rect> { self.top.map(|t| top_box(w, h, t)) }
    pub fn logo_px(&self, w: i64, h: i64) -> Vec<Rect> {
        let (fw, fh) = (w as f64, h as f64);
        self.logos.iter().filter_map(|b| {
            let (x, y) = (round_i(b[0] * fw).max(1), round_i(b[1] * fh).max(1)); let (x2, y2) = (round_i((b[0] + b[2]) * fw).min(w - 2), round_i((b[1] + b[3]) * fh).min(h - 2));
            (x2 - x >= 4 && y2 - y >= 4).then_some((x, y, x2 - x, y2 - y))
        }).collect()
    }
}
/// (cách đáy %, cao %) → (trên, dưới) pixel, tính cả hai đầu; cao ít nhất 8 px.
pub fn band(h: i64, bottom: f64, height: f64) -> (i64, i64) {
    let b = round_i(h as f64 * height.max(0.0) / 100.0).max(8).min(h); let gap = round_i(h as f64 * bottom.max(0.0) / 100.0).max(0).min(h - b);
    (h - gap - b, h - 1 - gap)
}
pub fn top_box(w: i64, h: i64, t: [f64; 3]) -> Rect {
    let px = |n: i64, p: f64| round_i(n as f64 * p.clamp(0.0, 100.0) / 100.0); let x = px(w, t[0]).min(w - 2);
    (x, 0, px(w, t[1]).max(2).min(w - x), px(h, t[2]).max(2).min(h))
}

pub struct Patch { pub path: PathBuf, pub x: i64, pub y: i64, pub half: f64 }
/// Các đoạn filter xoá logo → che sub → ô đen; trả (đoạn, nhãn ra). Ảnh chữ là input 1, miếng vá đứng sau nó.
pub fn chains(mode: &str, band: Option<(i64, i64)>, blur: i64, top: Option<Rect>, text: bool, logos: &[Rect], patches: &[Patch]) -> (Vec<String>, String) {
    let (mut c, mut cur) = (vec![], "[0:v]".to_string());
    for (i, p) in patches.iter().enumerate() {
        c.push(format!("[{}:v]setpts=PTS-{:.6}/TB[vpatch{i}]", i + if text { 2 } else { 1 }, p.half));
        c.push(format!("{cur}[vpatch{i}]overlay={}:{}[vlogo{i}]", p.x, p.y)); cur = format!("[vlogo{i}]");
    }
    for (i, (x, y, w, h)) in logos.iter().enumerate() { let i = i + patches.len(); c.push(format!("{cur}delogo=x={x}:y={y}:w={w}:h={h}[vlogo{i}]")); cur = format!("[vlogo{i}]"); }
    if let (Some((t, b)), true) = (band, mode != "none") {
        let h = b - t + 1;
        if mode == "blackbar" { c.push(format!("{cur}drawbox=x=0:y={t}:w=iw:h={h}:color=black:t=fill[vcov]")); }
        else {
            // bán kính phải nhỏ hơn nửa mặt phẳng Y và UV, kể cả khi dải cao lẻ
            let (l, u, p) = ((h / 2 - 1).clamp(0, 25), (h / 2 / 2 - 1).clamp(0, 25), if blur == 0 { 4 } else { blur.clamp(1, 10) });
            c.push(format!("{cur}split=2[base][src];[src]crop=iw:{h}:0:{t},boxblur=luma_radius={l}:luma_power={p}:chroma_radius={u}:chroma_power={p}[blurred];[base][blurred]overlay=0:{t}[vcov]"));
        }
        cur = "[vcov]".into();
    }
    if let Some((x, y, w, h)) = top {
        c.push(format!("{cur}drawbox=x={x}:y={y}:w={w}:h={h}:color=black:t=fill[vtop]")); cur = "[vtop]".into();
        if text { c.push(format!("{cur}[1:v]overlay={x}:{y}[vtxt]")); cur = "[vtxt]".into(); }
    }
    (c, cur)
}

pub fn resolved(p: &Path) -> String { let s = p.canonicalize().unwrap_or_else(|_| p.into()).to_string_lossy().into_owned(); s.strip_prefix(r"\\?\").map_or(s.clone(), String::from) }
/// Video nền đã che sub/logo, dùng lại nếu thông số không đổi. Lỗi thì báo lỗi: không bao giờ xuất video chưa che.
pub fn covered(video: &Path, out: &Path, meta: &Value) -> R<PathBuf> {
    let c = Cover::from_meta(meta); let (w, h) = dims(video); let (band, top, logos) = (c.band(h), c.top_box(w, h), c.logo_px(w, h));
    if band.is_none() && top.is_none() && logos.is_empty() && !c.moving { return Ok(video.into()); }
    let (dst, lock, part) = (out.join("video_nen_da_che.mp4"), out.join("video_nen_da_che.json"), out.join("video_nen_da_che.part.mp4"));
    let st = video.metadata().map_err(|e| format!("Không đọc được {}: {e}", video.display()))?;
    let ns = st.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or(0, |d| d.as_nanos() as u64);
    let mut key = json!({"version": 2, "src": resolved(video), "size": st.len(), "mtime_ns": ns, "width": w, "height": h, "mode": c.mode, "blur_power": c.blur,
        "band": band.map(|b| [b.0, b.1]), "top_box": top.map(|t| [t.0, t.1, t.2, t.3]), "top_box_text": c.top_text, "logo_boxes": logos.iter().map(|b| [b.0, b.1, b.2, b.3]).collect::<Vec<_>>()});
    if c.ai && (!logos.is_empty() || c.moving) { key["logo_ai"] = json!(true); }
    if c.moving { key["moving_logo"] = json!(true); }
    if mb(&dst) > 0.0 && std::fs::read_to_string(&lock).ok().and_then(|s| serde_json::from_str::<Value>(&s).ok()).as_ref() == Some(&key) { log("Dùng lại video nền đã che (thông số không đổi)."); return Ok(dst); }
    let _ = std::fs::remove_file(&lock); let _ = std::fs::remove_file(&part);
    log("Che sub gốc lúc xuất (video nền chưa che)…");
    let r = clean(video, &part, &c, band, top, logos, 1.0).and_then(|ai| { if mb(&part) == 0.0 { return Err("Che sub gốc lúc xuất không tạo ra video.".into()); } std::fs::rename(&part, &dst).map_err(|e| format!("Không ghi được {}: {e}", dst.display()))?; Ok(ai) });
    match r {
        // AI lỗi nên phải dùng delogo: không ghi khoá, lần xuất sau thử lại AI
        Ok(ai) => { if ai || key.get("logo_ai").is_none() { let _ = std::fs::write(&lock, key.to_string()); } Ok(dst) }
        Err(e) => { let _ = std::fs::remove_file(&part); let _ = std::fs::remove_file(&dst); Err(e) }
    }
}
/// Dựng video đã che. Trả true nếu logo xoá được bằng AI.
pub fn clean(src: &Path, dst: &Path, c: &Cover, band: Option<(i64, i64)>, top: Option<Rect>, mut logos: Vec<Rect>, speed: f64) -> R<bool> {
    let (w, h) = dims(src); let mode = if band.is_none() { "none" } else { c.mode.as_str() }; let dir = dst.parent().unwrap_or(Path::new("."));
    let band = band.map(|(t, b)| { let t = t.clamp(0, h - 2); (t, b.min(h - 1).max(t + 1)) }); let speed = speed.clamp(0.25, 4.0); let sped = (speed - 1.0).abs() > 0.001;
    if let Some(t) = top { log(format!("->  Ô đen mép trên (che logo): x={} rộng={} cao={}", t.0, t.2, t.3)); }
    let (mut patches, mut ai) = (vec![], false);
    if !logos.is_empty() { log(format!("->  Che {} logo/watermark: {}", logos.len(), logos.iter().map(|b| format!("x={} y={} {}x{}", b.0, b.1, b.2, b.3)).collect::<Vec<_>>().join(", "))); }
    if c.ai && (!logos.is_empty() || c.moving) {
        let (p, fixed, ok) = crate::inpaint::patches(src, dir, &logos, c.moving); patches = p; ai = ok; if fixed { logos.clear(); }
    }
    if mode == "none" && top.is_none() && logos.is_empty() && patches.is_empty() && !sped {
        log("->  Không có gì để che, chép nguyên video."); let mut k = ffmpeg(); k.arg("-y").arg("-i").arg(src).args(["-c", "copy", "-movflags", "+faststart"]).arg(dst); return run(k, "Chép video lỗi").map(|_| ai);
    }
    let img = dir.join("_top_box_text.pam");
    let text = match top { Some(t) if !c.top_text.trim().is_empty() => { let ok = crate::topbox::draw(&c.top_text, t.2, t.3, &img)?; if !ok { log("⚠  Ô đen quá nhỏ, không vẽ được chữ. Tăng độ cao/rộng của ô đen."); } ok } _ => false };
    log(format!("->  {w}x{h} | che theo mode {}", mode.to_uppercase())); if sped { log(format!("->  Tốc độ video xuất = {speed:.2}x")); }
    let (mut f, mut cur) = chains(mode, band, c.blur, top, text, &logos, &patches);
    if sped { f.push(format!("{cur}setpts=PTS/{speed:.6}[vout];[0:a]{}[aout]", atempo(speed))); cur = "[vout]".into(); }
    let make = |gpu: bool| -> Command {
        let mut k = ffmpeg(); k.arg("-y").arg("-i").arg(src); if text { k.arg("-i").arg(&img); } for p in &patches { k.arg("-i").arg(&p.path); }
        k.args(["-filter_complex", &f.join(";"), "-map", &cur, "-map", if sped { "[aout]" } else { "0:a?" }]).args(encoder(gpu).0).args(AAC).arg(dst); k
    };
    log("->  Đang dựng video đã che...");
    let mut r = Err(String::new());
    for gpu in if nvenc() { &[true, false][..] } else { &[false] } {
        log(format!("->  Bộ mã hoá: {}", encoder(*gpu).1)); r = render(make(*gpu));
        match &r { Ok(()) => { log(format!("✓  Video đã che: {:.1} MB", mb(dst))); break; } Err(e) if *gpu => { log(format!("⚠  NVENC thất bại, chuyển sang CPU... {}", tail(e, 220))); let _ = std::fs::remove_file(dst); } _ => {} }
    }
    let _ = std::fs::remove_file(&img); r.map(|_| ai)
}
pub fn atempo(s: f64) -> String {
    let (mut s, mut v) = (s.clamp(0.5, 100.0), vec![]); while s > 2.0 { v.push("atempo=2.0".to_string()); s /= 2.0; } v.push(format!("atempo={s:.5}")); v.join(",")
}
