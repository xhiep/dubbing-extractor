//! Lồng tiếng: tạo giọng từng câu, căn vào khung thời gian và cảnh, ghi dub_timeline.json (bản gốc: tts/audio_dubber.py).
use crate::export::{dub_track, par, write_srt, Seg};
use crate::{media::*, proc::*, voice, wave};
use dub_core::config::Config;
use dub_core::{round_i, round_n, write_atomic};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering::SeqCst};

const GAP: f64 = 0.12;
const MAX_TEMPO: f64 = 1.30;
const PARALLEL: usize = 3; // đo 17/12: 1 câu/lần 1,77 s, 3 câu cùng lúc 1,12 s
#[derive(Clone)]
struct Line { /** đầu câu đã khớp với tiếng nói gốc */ start: f64, sub: f64, end: f64, text: String }
fn squash(s: &str) -> String { s.split_whitespace().collect::<Vec<_>>().join(" ") }

fn lines(segs: &[Seg], onsets: &[f64]) -> Vec<Line> {
    let mut v: Vec<&Seg> = vec![]; // bỏ câu Whisper lặp chồng lên nhau, giữ câu cố ý nhắc lại ở cảnh sau
    for s in segs { let t = squash(&s.2).to_lowercase(); if v.last().is_some_and(|p| !t.is_empty() && t == squash(&p.2).to_lowercase() && s.0 <= p.1 + 0.15) { continue; } v.push(s); }
    if v.len() < segs.len() { log(format!("! Bỏ {} phụ đề trùng lặp chồng thời gian.", segs.len() - v.len())); }
    let mut prev = -1.0; let mut out: Vec<Line> = v.into_iter().map(|s| Line { start: s.0, sub: s.0, end: s.1.max(s.0 + 0.1), text: squash(&s.2) }).filter(|l| !l.text.is_empty()).collect();
    for l in &mut out {
        let k = onsets.partition_point(|o| *o < l.sub - 0.3); // onsets xếp tăng dần
        prev = onsets[k..].iter().take_while(|o| **o <= l.sub + 0.3).copied().filter(|o| (o - l.sub).abs() <= 0.25 && *o > prev && *o < l.end - 0.1).min_by(|a, b| (a - l.sub).abs().total_cmp(&(b - l.sub).abs())).unwrap_or(l.sub); l.start = prev;
    }
    out
}

fn usable(raw: &Path, key: &str) -> bool { raw.metadata().is_ok_and(|m| m.len() > 44) && std::fs::read_to_string(raw.with_extension("key")).is_ok_and(|k| k.trim() == key) }
/// Tạo mọi câu chưa có giọng, gọn trong một lượt giữ GPU. Dấu .key chỉ ghi sau khi đọc xong nên file dở không bao giờ được dùng lại.
fn speak(l: &[Line], dir: &Path, who: &str, base: &str, c: &Config) -> R<HashMap<String, PathBuf>> {
    let mut old: Vec<PathBuf> = std::fs::read_dir(dir).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| p.extension().is_some_and(|x| x == "key") && p.file_stem().is_some_and(|s| { let s = s.to_string_lossy(); s.starts_with("seg_") && s.contains("_raw") })).collect();
    old.sort_by_key(|p| p.metadata().and_then(|m| m.modified()).ok()); let old: HashMap<String, PathBuf> = old.into_iter().filter_map(|p| Some((std::fs::read_to_string(&p).ok()?.trim().to_string(), p.with_extension("wav")))).filter(|(k, w)| usable(w, k)).collect();
    let (mut seen, mut todo, mut files) = (HashSet::new(), vec![], HashMap::new());
    for x in l {
        let k = voice::key(&x.text, who, base); if !seen.insert(k.clone()) { continue; } let raw = dir.join(format!("tts_{}_raw.wav", &k[..20]));
        if !usable(&raw, &k) { if let Some(o) = old.get(&k) { let _ = std::fs::remove_file(raw.with_extension("key")); if std::fs::copy(o, &raw).is_ok() { let _ = std::fs::write(raw.with_extension("key"), &k); } } }
        if !usable(&raw, &k) { todo.push((x.text.clone(), k.clone(), raw.clone())); } files.insert(x.text.clone(), raw);
    }
    log(format!("->  Giọng: dùng lại {} câu, cần tạo {} câu", files.len() - todo.len(), todo.len())); if todo.is_empty() { return Ok(files); }
    let _turn = voice::gpu_turn(&format!("tạo giọng {} câu", todo.len()), (todo.len() / 50).max(1)); voice::ensure(base, c)?; let done = AtomicUsize::new(0);
    par(&todo, PARALLEL, |(t, k, raw)| {
        let _ = std::fs::remove_file(raw.with_extension("key")); let mut n = 0;
        // 429 = mọi luồng GPU của VoiceStudio đang bận, chưa chạy gì: gửi lại được. Lỗi khác thử thêm một lần.
        loop { match voice::synth(t, who, base, raw, c) { Ok(()) => break, Err(e) if e.contains("HTTP 429") && n < 400 => { n += 1; std::thread::sleep(std::time::Duration::from_millis(1500)); } Err(e) if n == 0 => { log(format!("! Tạo giọng lỗi ({e}); thử lại.")); n = 1; } Err(e) => return Err(e) } }
        let _ = std::fs::write(raw.with_extension("key"), k); let d = done.fetch_add(1, SeqCst) + 1; emit(json!({"ev": "partial", "done": d, "total": todo.len()})); if d % 25 == 0 || d == todo.len() { log(format!("->  Tạo giọng {d}/{} câu", todo.len())); } Ok(())
    })?;
    Ok(files)
}

/// Mốc chuyển cảnh cả phim (4 khung/giây, ảnh xám 96x54), chia đoạn 2 phút cho GPU và CPU cùng giải mã; có lưu đệm.
fn scene_cuts(video: &Path, cache: &Path, total: f64) -> Vec<f64> {
    const N: usize = 96 * 54; let key = json!([video.metadata().map_or(0, |m| m.len()), 0.25, 32.0]);
    if let Some(v) = std::fs::read_to_string(cache).ok().and_then(|s| serde_json::from_str::<Value>(&s).ok()).filter(|v| v["key"] == key) { return v["cuts"].as_array().into_iter().flatten().filter_map(Value::as_f64).collect(); }
    let scan = |at: f64, gpu: bool| -> R<Vec<f64>> {
        let mut c = ffmpeg(); c.args(["-v", "error", "-nostdin"]); if gpu { c.args(["-hwaccel", "cuda"]); }
        c.args(["-threads", "2", "-ss", &format!("{at:.3}"), "-t", "120.000"]).arg("-i").arg(video).args(["-an", "-sn", "-vf", "fps=4.0,scale=96:54,format=gray", "-f", "rawvideo", "-"]); let d = run(c, "Dò cảnh lỗi")?; let f: Vec<&[u8]> = d.chunks_exact(N).collect();
        Ok(f.windows(2).enumerate().filter(|(_, w)| w[0].iter().zip(w[1]).map(|(a, b)| a.abs_diff(*b) as usize).sum::<usize>() >= 32 * N).map(|(i, _)| round_n(at + (i + 1) as f64 * 0.25, 3)).collect())
    };
    let parts: Vec<f64> = (0..(total / 120.0) as usize + 1).map(|k| k as f64 * 120.0).filter(|a| *a < total).collect(); let gpus = AtomicUsize::new(0); let cpu = std::thread::available_parallelism().map_or(4, |n| n.get()) / 2;
    let r = par(&parts, 2 + cpu.max(1), |at| { let gpu = gpus.try_update(SeqCst, SeqCst, |n| (n < 2).then_some(n + 1)).is_ok(); let r = scan(*at, gpu).or_else(|e| if gpu { scan(*at, false) } else { Err(e) }); if gpu { gpus.fetch_sub(1, SeqCst); } r });
    match r { Ok(v) => { let v: Vec<f64> = v.concat(); let _ = std::fs::write(cache, json!({"key": key, "cuts": v}).to_string()); v } Err(e) => { log(format!("⚠  Không dò được mốc chuyển cảnh ({}); căn giọng theo phụ đề.", tail(&e, 200))); vec![] } }
}

struct Plan { full: f64, cut: (i64, i64), speed: f64, len: f64, scene: Option<f64>, over: f64 }
/// Căn một câu bắt đầu ở `start`: cắt phần thở, tua nhanh nhẹ khi tràn khung, không bao giờ cắt lời. Ghi ra `dst`.
fn plan(l: &Line, next: f64, start: f64, raw: &Path, dst: &Path, cuts: &[f64], total: f64) -> R<Plan> {
    let secs = |p: &Path| wave::Wav::open(p).map(|w| w.secs()).filter(|s| *s > 0.0).unwrap_or_else(|| duration(p)).max(0.05);
    let full = secs(raw); let cut = wave::trim_ms(raw); let len = (full - (cut.0 + cut.1) as f64 / 1000.0).max(0.05); let end = l.end.max(l.start + 0.1);
    let want = total.min(start + 5f64.max(len).max(end - start)); let scene = cuts.get(cuts.partition_point(|c| *c <= start)).filter(|c| **c < want).map_or(want, |c| (start + 0.1).max(c - GAP));
    let slot = (end - start).max(scene.min(end.max(next - GAP)) - start);
    let speed = if len <= slot + 0.03 { 1.0 } else { round_n((len / slot.max(0.1)).clamp(1.0, MAX_TEMPO), 4) }; let speed = if speed < 1.02 { 1.0 } else { speed };
    let a = cut.0 as f64 / 1000.0; let trimmed = cut != (0, 0); let io = |e: std::io::Error| format!("Không ghi được {}: {e}", dst.display());
    if speed == 1.0 && !trimmed { std::fs::copy(raw, dst).map_err(io)?; }
    else if let (true, Some(v)) = (speed == 1.0, wave::Wav::open(raw).and_then(wave::Wav::voice)) { let k = |s: f64| (round_i(s * 24000.0).max(0) as usize).min(v.len()); wave::write(dst, v[k(a)..k(a + len).max(k(a))].iter().copied()).map_err(io)?; }
    else {
        let mut f = vec![]; if trimmed { f.push(format!("atrim=start={a:.3}:end={:.3},asetpts=PTS-STARTPTS", a + len)); } if speed > 1.0 { f.push(atempo(speed)); }
        let mut c = ffmpeg(); c.arg("-y").arg("-i").arg(raw).args(["-filter:a", &f.join(","), "-ar", "24000", "-ac", "1"]).arg(dst); run(c, "FFmpeg lỗi khi căn giọng")?;
    }
    let out = secs(dst);
    Ok(Plan { full, cut, speed, len: out, scene: (scene < want - 0.05).then_some(scene), over: out - (scene - start).max(0.1) })
}

pub fn dub(video: &Path, segs: &[Seg], dir: &Path, c: &Config) -> R<()> {
    if segs.is_empty() { return Err("Không có câu dịch để lồng tiếng.".into()); } let (seg, who) = (dir.join("dub_segments"), c.s("dub_preset_voice")); std::fs::create_dir_all(&seg).map_err(|e| format!("Không tạo được {}: {e}", seg.display()))?;
    let base = voice::base(c); let base = voice::dub_base(&base); let l = lines(segs, &wave::onsets(&dir.join("audio_giong_noi.wav")));
    log(format!("->  {} câu, khớp đầu câu theo giọng gốc: {}", l.len(), l.iter().filter(|x| x.start != x.sub).count())); if l.is_empty() { return Err("Không có câu dịch để lồng tiếng.".into()); }
    let files = speak(&l, &seg, who, base, c)?; let total = duration(video); let cuts = scene_cuts(video, &seg.join("scene_cuts.json"), total); log(format!("->  {} mốc chuyển cảnh", cuts.len()));
    let one = |i: usize, at: f64| plan(&l[i], l.get(i + 1).map_or(total, |n| n.start), at, &files[&l[i].text], &seg.join(format!("seg_{:04}.wav", i + 1)), &cuts, total);
    // tính trước song song với giả định câu vào đúng giờ; câu nào bị câu trước đẩy trễ thì tính lại lần lượt
    let first = par(&(0..l.len()).collect::<Vec<_>>(), std::thread::available_parallelism().map_or(4, |n| n.get()), |i| one(*i, l[*i].start))?;
    let (mut cur, mut placed, mut clips, mut subs, mut srt, mut scene, mut late) = (0f64, vec![], vec![], vec![], vec![], vec![], vec![]); let ms = |s: f64| round_i(s * 1000.0).max(0);
    for (i, (x, p)) in l.iter().zip(first).enumerate() {
        let at = x.start.max(cur); let p = if (at - x.start).abs() > 1e-6 { one(i, at)? } else { p }; let (n, end) = (i as i64 + 1, x.end.max(x.start + 0.1)); if at - x.start > 2.0 { late.push((at - x.start, n)); }
        if p.over > 0.0 { log(format!("! Câu {n} vượt cảnh {:.2}s; giữ trọn lời, chỉnh thêm trong Biên tập.", p.over)); }
        if let Some(s) = p.scene { scene.push(round_i(s * 1000.0)); } cur = at + p.len + GAP; placed.push((seg.join(format!("seg_{n:04}.wav")), at));
        let t0 = ms(x.start); let mut k = json!({"id": n, "raw_audio": files[&x.text].file_name().unwrap_or_default().to_string_lossy(), "start_ms": ms(at), "raw_duration_ms": ms(p.full).max(40), "speed": p.speed, "volume": 1.0, "mute": false,
            "target": {"start_ms": t0, "end_ms": ms(end).max(t0 + 40)}, "text": x.text, "voice_text": x.text}); if p.cut.0 > 0 { k["trim_in_ms"] = json!(p.cut.0); } if p.cut.1 > 0 { k["trim_out_ms"] = json!(p.cut.1); } clips.push(k);
        let s0 = ms(x.sub); let s1 = ms(x.end.max(x.sub + 0.1)).max(s0 + 100); subs.push(json!({"id": n, "start_ms": s0, "end_ms": s1, "text": x.text, "clip_id": n})); srt.push((s0 as f64 / 1000.0, s1 as f64 / 1000.0, x.text.clone()));
    }
    if let Some(w) = late.iter().max_by(|a, b| a.0.total_cmp(&b.0)) { log(format!("! {}/{} câu giọng trễ hơn 2s so với phụ đề; trễ nhất {:.1}s ở câu {}. Kéo câu hoặc rút ngắn bản dịch trong Biên tập.", late.len(), l.len(), w.0, w.1)); }
    log("->  Đang ghép track lồng tiếng..."); let len = placed.iter().map(|(p, at)| at + wave::Wav::open(p).map_or(0.0, |w| w.secs())).fold(total, f64::max); dub_track(&placed, len, &dir.join("audio_long_tieng.wav"))?; write_srt(&srt, &dir.join("file_sub_viet_long_tieng.srt"), 45)?;
    scene.sort_unstable(); scene.dedup(); let music = dir.join("audio_nhac_nen.wav").exists();
    let v = json!({"version": 2, "video": video.file_name().unwrap_or_default().to_string_lossy(), "fps": 30.0, "audio_track": "audio_long_tieng.wav", "source_volume": 0.0, "music_volume": if music { 0.5 } else { 0.0 }, "dub_volume": 1.35, "ducking": false,
        "tracks": [{"id": "A2", "type": "dub", "mute": false, "solo": false, "clips": clips}], "subtitles": subs, "markers": [], "scene_cuts": scene});
    write_atomic(&dir.join("dub_timeline.json"), &serde_json::to_string_pretty(&v).map_err(|e| e.to_string())?).map_err(|e| format!("Không ghi được timeline: {e}"))?; let _ = std::fs::remove_file(dir.join("dub_timeline.partial.json")); log("✓  Đã ghi timeline lồng tiếng"); Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn khop_dau_cau() {
        let s = |a: f64, b: f64, t: &str| (a, b, t.to_string()); let l = lines(&[s(1.0, 2.0, "A."), s(2.1, 3.0, " a. "), s(5.0, 6.0, "B\nC"), s(9.0, 10.0, " ")], &[0.5, 1.2, 4.9, 5.2]);
        assert_eq!(l.iter().map(|x| (x.start, x.sub, x.text.as_str())).collect::<Vec<_>>(), [(1.2, 1.0, "A."), (4.9, 5.0, "B C")]);
    }
}
