//! Kiểm tra trước khi đăng: khớp hình – sub – giọng, tiếng Trung lọt, mức trộn, câu đọc không kịp (bản gốc: tools/{qa_sync,fixup}.py, lang_scan.py).
use crate::{export::par, media::*, proc::*, wave::Wav};
use dub_core::model::{Clip, Project};
use dub_core::{round_n, write_atomic};
use std::path::Path;

const LATE: i64 = 400; // giọng vào trễ hơn sub gốc quá mức này là lệch
const SPILL: i64 = 150; // giọng tràn sang cửa sổ câu sau quá mức này là đè tiếng
pub const TIMELINE: &str = "dub_timeline.json";

fn ts(ms: i64) -> String { let s = ms / 1000; format!("{}:{:02}:{:02}.{:03}", s / 3600, s % 3600 / 60, s % 60, ms % 1000) }
fn rms(s: &[f32]) -> f64 { (s.iter().map(|x| *x as f64 * *x as f64).sum::<f64>() / s.len().max(1) as f64).sqrt() }

/// (mốc ms, nặng?, lời báo) của mọi lỗi thấy được trên timeline, chưa cần tệp nào.
fn faults(p: &Project, has: impl Fn(&str) -> bool) -> Vec<(i64, bool, String)> {
    let mut v = vec![]; let mut add = |bad: bool, ms: i64, m: String| v.push((ms, bad, m));
    let mut clips: Vec<&Clip> = p.tracks.iter().flat_map(|t| &t.clips).collect(); clips.sort_by_key(|c| c.start_ms); let mut subs: Vec<_> = p.subtitles.iter().collect(); subs.sort_by_key(|s| s.start_ms);
    for (i, c) in clips.iter().enumerate() {
        if c.mute { add(true, c.target_start_ms, format!("câu {} bị tắt tiếng: {}", c.id, c.text)); continue; }
        if !has(&c.raw_audio) { add(true, c.target_start_ms, format!("câu {} thiếu file giọng {}", c.id, c.raw_audio)); }
        if c.voice_stale() { add(true, c.target_start_ms, format!("câu {} chữ đã sửa nhưng giọng chưa đọc lại: '{}' -> '{}'", c.id, c.voice_text, c.text)); }
        let late = c.start_ms - c.target_start_ms;
        if late > LATE { add(late > 2 * LATE, c.start_ms, format!("câu {} giọng vào TRỄ {late}ms: {}", c.id, c.text)); } else if -late > 250 { add(false, c.start_ms, format!("câu {} giọng vào SỚM {}ms: {}", c.id, -late, c.text)); }
        if let Some(n) = clips.get(i + 1) {
            let (hit, over) = (c.end_ms() - n.start_ms, c.end_ms() - n.target_start_ms);
            if hit > 0 { add(true, n.start_ms, format!("câu {} ĐÈ TIẾNG lên câu {} {hit}ms", c.id, n.id)); } else if over > SPILL { add(false, n.target_start_ms, format!("câu {} kéo sang cửa sổ câu {} {over}ms", c.id, n.id)); }
        }
    }
    for (j, s) in subs.iter().enumerate() {
        if s.text.trim().is_empty() { add(true, s.start_ms, format!("sub {} rỗng", s.id)); }
        if let Some(c) = s.clip_id.and_then(|k| clips.iter().find(|c| c.id == k)) {
            let d = (s.start_ms - c.target_start_ms).abs(); if d > 300 { add(false, s.start_ms, format!("sub {} lệch {d}ms so với câu gốc", s.id)); }
            if !s.text.split_whitespace().eq(c.text.split_whitespace()) { add(false, s.start_ms, format!("sub {} khác chữ với giọng: '{}' / '{}'", s.id, s.text, c.text)); }
        }
        if let Some(n) = subs.get(j + 1) { if s.end_ms > n.start_ms + 40 { add(false, n.start_ms, format!("sub {} chồng sub {} {}ms", s.id, n.id, s.end_ms - n.start_ms)); } }
    }
    v
}
/// Kiểm tra cả phim, ghi qa_sync.txt. Trả (tóm tắt + lỗi nặng, số lỗi nặng).
pub fn sync(dir: &Path) -> R<(String, usize)> {
    let p = Project::load(&dir.join(TIMELINE))?; let mut v = faults(&p, |f| dir.join("dub_segments").join(f).is_file() || dir.join(f).is_file());
    let clips: Vec<&Clip> = p.tracks.iter().flat_map(|t| &t.clips).collect(); let mut head = vec![format!("{} câu giọng, {} sub | tốc độ >1.2x: {}", clips.len(), p.subtitles.len(), clips.iter().filter(|c| c.speed > 1.2).count())];
    match ["video_sub_viet_long_tieng_chinh_sua.mp4", "video_long_tieng_chinh_sua.mp4"].iter().map(|n| dir.join(n)).find(|p| p.is_file()) {
        Some(f) => { let (a, b, _) = av(&f); head.push(format!("Video xuất: {} | hình {a:.3}s | tiếng {b:.3}s", f.file_name().unwrap_or_default().to_string_lossy())); if a <= 0.0 || b <= 0.0 || (a - b).abs() > 0.1 { v.push(((a.min(b) * 1000.0) as i64, true, format!("độ dài hình/tiếng lệch {:.3}s", (a - b).abs()))); } }
        None => head.push("CHƯA CÓ video xuất để kiểm tra hình/tiếng".into()),
    }
    if let Some(w) = Wav::open(&dir.join("audio_long_tieng_chinh_sua.wav")).and_then(Wav::voice) {
        let mut mute = 0;
        for c in clips.iter().filter(|c| !c.mute) {
            let at = |ms: i64| (ms.max(0) as usize * 24).min(w.len()); let s: Vec<f32> = w[at(c.start_ms)..at(c.end_ms())].iter().map(|x| *x as f32 / 32768.0).collect();
            if rms(&s) < 0.01 { mute += 1; v.push((c.start_ms, true, format!("câu {} KHÔNG CÓ TIẾNG trong track lồng tiếng: {}", c.id, c.text))); }
        }
        head.push(format!("Kiểm tra tiếng từng câu: {}/{} có tiếng", clips.len() - mute, clips.len()));
    } else { head.push("CHƯA CÓ track lồng tiếng đã xuất để kiểm tra từng câu".into()); }
    v.sort(); let pick = |bad: bool| v.iter().filter(|x| x.1 == bad).map(|x| format!("{} {}", ts(x.0), x.2)).collect::<Vec<_>>(); let (bad, light) = (pick(true), pick(false));
    head.push(format!("LỖI NẶNG: {} | lưu ý nhẹ: {}", bad.len(), light.len())); let head = head.join("\n");
    write_atomic(&dir.join("qa_sync.txt"), &format!("{head}\n\n== NẶNG ==\n{}\n\n== NHẸ ==\n{}\n", bad.join("\n"), light.join("\n"))).map_err(|e| format!("Không ghi được qa_sync.txt: {e}"))?;
    let show = bad.iter().take(30).map(|m| format!("\n[NẶNG] {m}")).collect::<String>(); Ok((head + &show, bad.len()))
}

/// Câu vào trễ hoặc tràn sang câu sau: (chữ, khoảng trống tới câu sau theo ms).
pub fn late(p: &Project) -> Vec<(String, i64)> {
    let mut c: Vec<&Clip> = p.dub().clips.iter().collect(); c.sort_by_key(|c| c.target_start_ms);
    c.iter().enumerate().filter_map(|(i, x)| { let n = c.get(i + 1).map(|n| n.target_start_ms); let over = n.map_or(0, |n| x.end_ms() - n); (x.start_ms - x.target_start_ms > LATE || over > SPILL).then(|| (x.text.clone(), n.map(|n| n - x.target_start_ms).filter(|w| *w != 0).unwrap_or(x.target_end_ms - x.target_start_ms))) }).collect()
}
/// Đoạn thoại nhanh: tăng tốc riêng câu đang đẩy câu sau trễ dần rồi xếp lại. Trả số câu trễ > 0,8 s (trước, sau).
pub fn tighten(p: &mut Project, max: f64, slack: i64) -> (usize, usize) {
    let c = &mut p.dub_mut().clips; c.sort_by_key(|c| c.target_start_ms); let n = |c: &[Clip]| c.iter().filter(|c| c.start_ms - c.target_start_ms > 800).count(); let before = n(c);
    for _ in 0..3 { let mut end = 0; for i in 0..c.len() {
        let next = c.get(i + 1).map(|n| n.target_start_ms); let x = &mut c[i]; x.start_ms = x.target_start_ms.max(end + 20);
        if let Some(n) = next { if x.end_ms() > n + slack { let room = (n + slack - x.start_ms).max(1); x.speed = round_n(x.speed.max(max.min(x.trimmed_raw_ms() as f64 / room as f64)), 3); } } end = x.end_ms();
    } }
    (before, n(c))
}

/// Độ to trung bình của những đoạn 0,4 s có tiếng (trên −45 dBFS).
fn active(p: &Path) -> Option<f64> {
    let mut w = Wav::open(p)?; let n = w.rate * 2 / 5; let (mut sum, mut k) = (0.0, 0);
    loop { let s = w.mono(n * 100); for c in s.chunks_exact(n) { let e = rms(c).powi(2); if e > 10f64.powf(-4.5) { sum += e; k += 1; } } if s.len() < n * 100 { break; } }
    (k > 0).then(|| (sum / k as f64).sqrt())
}
/// Mức trộn của kênh: nhạc phim to ngang giọng lồng, giọng gốc nhỏ hơn 24 dB.
pub fn levels(dir: &Path, p: &mut Project) {
    let Some(dub) = active(&dir.join("audio_long_tieng.wav")).map(|d| d * p.dub_volume) else { return log("⚠  Không đo được giọng lồng; giữ mức trộn cũ.") };
    if let Some(m) = active(&dir.join("audio_nhac_nen.wav")) { p.music_volume = (dub / m).clamp(0.0, 4.0); }
    if let Some(s) = active(&dir.join("audio_giong_noi.wav")) { p.source_volume = (dub / s * 10f64.powf(-1.2)).clamp(0.0, 1.0); }
    log(format!("->  Mức trộn: nhạc {:.2}, giọng gốc {:.3}, giọng lồng {:.2}", p.music_volume, p.source_volume, p.dub_volume));
}

/// Dò tiếng Trung lọt: whisper đoán tiếng từng đoạn 30 giây. Trả (số đoạn đã nghe, đoạn không chắc là tiếng Việt).
pub fn foreign(media: &Path) -> R<(usize, Vec<String>)> {
    let dir = crate::ocr::models().join("whisper"); let model = dir.join("ggml-base.bin"); if !model.is_file() { return Err(format!("Thiếu {}", model.display())); }
    let tmp = std::env::temp_dir().join(format!("do_tieng_{}", std::process::id())); std::fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
    let r = (|| {
        let mut c = ffmpeg(); c.args(["-v", "error", "-y"]).arg("-i").arg(media).args(["-map", "0:a:0", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", "-f", "segment", "-segment_time", "30"]).arg(tmp.join("%04d.wav")); run(c, "Không đọc được tiếng")?;
        let mut f: Vec<usize> = vec![]; for i in 0.. { let p = tmp.join(format!("{i:04}.wav")); if !p.is_file() { break; } if Wav::open(&p).is_some_and(|mut w| { let s = w.mono(usize::MAX); s.iter().map(|x| x.abs()).sum::<f32>() / s.len().max(1) as f32 >= 1e-3 }) { f.push(i); } }
        let parts: Vec<Vec<usize>> = (0..3).map(|k| f.iter().skip(k).step_by(3).copied().collect::<Vec<_>>()).filter(|v| !v.is_empty()).collect();
        let got = par(&parts, 3, |v| {
            // 3 × 6 = 18 luồng, chừa 2 cho Windows
            let mut c = cmd(dir.join("whisper-cli.exe")); c.current_dir(&tmp).arg("-m").arg(&model).args(["-ng", "-t", "6", "-dl"]); for i in v { c.args(["-f", &format!("{i:04}.wav")]); }
            let mut l = vec![]; let (ok, _, e) = run_with(c, |s| if let Some(x) = s.split("auto-detected language: ").nth(1) { let mut w = x.split_whitespace(); let lang = w.next().unwrap_or("").to_string(); l.push((lang, w.last().and_then(|p| p.trim_end_matches(')').parse::<f64>().ok()).unwrap_or(0.0))); })?;
            if !ok || l.len() != v.len() { return Err(format!("Whisper chỉ nghe được {}/{} đoạn: {}", l.len(), v.len(), tail(&e, 300))); } Ok(v.iter().copied().zip(l).collect::<Vec<_>>())
        })?;
        // bản cũ báo khi zh > 0,2; tiếng Việt từ 0,8 trở lên thì zh không thể quá 0,2
        let mut all = got.concat(); all.sort_by_key(|x| x.0); Ok((all.len(), all.into_iter().filter(|(_, (l, p))| l != "vi" || *p < 0.8).map(|(i, (l, p))| format!("{} {l} {p:.2}", &ts(i as i64 * 30_000)[..7])).collect()))
    })();
    let _ = std::fs::remove_dir_all(&tmp); r
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    fn film() -> Project {
        let c = |id: i64, at: i64, len: i64, t: i64| json!({"id": id, "raw_audio": format!("{id}.wav"), "start_ms": at, "raw_duration_ms": len, "speed": 1.0, "volume": 1.0, "mute": false, "target": {"start_ms": t, "end_ms": t + 900}, "text": format!("Câu {id}."), "voice_text": format!("Câu {id}.")});
        Project::from_json(&json!({"version": 2, "video": "v.mp4", "tracks": [{"id": "A2", "type": "dub", "clips": [c(1, 0, 3000, 0), c(2, 3100, 500, 1000), c(3, 5000, 500, 5000)]}], "subtitles": [{"id": 1, "start_ms": 0, "end_ms": 900, "text": "Câu 1.", "clip_id": 1}]})).unwrap()
    }
    #[test] fn thay_loi_va_sua_tre() {
        let mut p = film(); let f = faults(&p, |n| n != "3.wav"); let bad: Vec<&str> = f.iter().filter(|x| x.1).map(|x| x.2.as_str()).collect();
        assert_eq!(bad, ["câu 2 giọng vào TRỄ 2100ms: Câu 2.", "câu 3 thiếu file giọng 3.wav"]); assert_eq!(f.iter().filter(|x| !x.1).count(), 1);
        assert_eq!(late(&p), [("Câu 1.".to_string(), 1000), ("Câu 2.".to_string(), 4000)]);
        assert_eq!(tighten(&mut p, 1.5, 300), (1, 1)); assert_eq!((p.dub().clips[0].speed, p.dub().clips[1].start_ms), (1.5, 2040));
    }
}
