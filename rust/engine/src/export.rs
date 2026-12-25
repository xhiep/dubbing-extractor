//! Xuất phim từ dub_timeline.json: ghép giọng, trộn nhạc, ghi sub, ảnh kiểm tra (bản gốc: timeline/export.py, audio_dubber.py).
use crate::{media::*, proc::*, wave};
use dub_core::model::{Clip, Project};
use dub_core::{round_i, write_atomic};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};

const RATE: usize = 24000;
/// Chạy `f` trên mọi phần tử bằng hết luồng CPU, giữ thứ tự; lỗi đầu tiên được trả về.
pub fn par<T: Sync, U: Send>(v: &[T], threads: usize, f: impl Fn(&T) -> R<U> + Sync) -> R<Vec<U>> {
    let (next, out) = (AtomicUsize::new(0), std::sync::Mutex::new((0..v.len()).map(|_| None).collect::<Vec<Option<R<U>>>>()));
    std::thread::scope(|s| for _ in 0..threads.min(v.len()) { s.spawn(|| loop { let i = next.fetch_add(1, Ordering::Relaxed); let Some(x) = v.get(i) else { break }; let r = f(x); out.lock().unwrap()[i] = Some(r); }); });
    out.into_inner().unwrap().into_iter().map(|x| x.unwrap_or_else(|| Err("Việc bị bỏ dở".into()))).collect()
}

pub fn srt_time(s: f64) -> String { let t = s as i64; format!("{:02}:{:02}:{:02},{:03}", t / 3600, t % 3600 / 60, t % 60, ((s - t as f64) * 1000.0) as i64) }
/// Ngắt dòng khi ghi SRT, bản xem trước dùng chung.
pub fn wrap(text: &str, max: usize) -> String {
    let t = text.trim(); if t.chars().count() <= max { return t.into(); }
    let (mut lines, mut cur, mut n) = (vec![], vec![], 0);
    for w in t.split_whitespace() { let l = w.chars().count(); if n + l < max { cur.push(w); n += l + 1; } else { if !cur.is_empty() { lines.push(cur.join(" ")); } cur = vec![w]; n = l; } }
    if !cur.is_empty() { lines.push(cur.join(" ")); } lines.join("\n")
}
pub type Seg = (f64, f64, String);
pub fn write_srt(v: &[Seg], p: &Path, max: usize) -> R<()> {
    let s: String = v.iter().enumerate().map(|(i, (a, b, t))| format!("{}\n{} --> {}\n{}\n\n", i + 1, srt_time(*a), srt_time(*b), wrap(t, max))).collect();
    write_atomic(p, &s).map_err(|e| format!("Không ghi được {}: {e}", p.display()))
}

/// Cộng các câu giọng vào một track dài đúng bằng hình.
/// shortcut: giữ cả track trong RAM (4 byte/mẫu, ~3,4 GB cho 10 giờ); phim dài hơn ~20 giờ thì vượt giới hạn 4 GB của WAV, lúc đó phải đổi sang W64
pub fn dub_track(v: &[(PathBuf, f64)], total: f64, out: &Path) -> R<()> {
    let n = round_i(total.max(0.1) * RATE as f64).max(1) as usize; let mut acc = vec![0i32; n];
    for (p, start) in v {
        let s = match wave::Wav::open(p).and_then(wave::Wav::voice) { Some(s) => s, None => {
            let mut c = ffmpeg(); c.args(["-v", "error"]).arg("-i").arg(p).args(["-vn", "-ar", "24000", "-ac", "1", "-f", "s16le", "-"]);
            run(c, &format!("Không đọc được giọng {}", p.display()))?.chunks_exact(2).map(|c| i16::from_le_bytes([c[0], c[1]])).collect()
        } };
        let at = round_i(start * 1000.0).max(0) as usize * RATE / 1000; if at < n { for (a, x) in acc[at..].iter_mut().zip(&s) { *a += *x as i32; } }
    }
    wave::write(out, acc.iter().map(|x| (*x).clamp(-32768, 32767) as i16)).map_err(|e| format!("Không ghi được {}: {e}", out.display()))
}

fn fit(c: &Clip, dir: &Path) -> R<(PathBuf, f64)> {
    let (raw, dst) = (dir.join(&c.raw_audio), dir.join(format!("seg_{:04}_edit.wav", c.id)));
    if !raw.is_file() { return Err(format!("Không tìm thấy giọng của câu {}: {}", c.id, c.raw_audio)); }
    log(format!("Render clip #{} ({:.2}x)…", c.id, c.speed)); let mut f = vec![];
    if c.trim_in_ms > 0 || c.trim_out_ms > 0 { let a = c.trim_in_ms as f64 / 1000.0; f.push(format!("atrim=start={a:.4}:end={:.4},asetpts=PTS-STARTPTS", a + c.trimmed_raw_ms() as f64 / 1000.0)); }
    if (c.speed - 1.0).abs() >= 0.01 { f.push(atempo(c.speed)); }
    if (c.volume - 1.0).abs() >= 0.01 { f.push(format!("volume={:.3}", c.volume)); }
    if f.is_empty() { std::fs::copy(&raw, &dst).map_err(|e| format!("Không chép được {}: {e}", raw.display()))?; }
    else { let mut k = ffmpeg(); k.arg("-y").arg("-i").arg(&raw).args(["-filter:a", &f.join(","), "-ar", "24000", "-ac", "1"]).arg(&dst); run(k, &format!("FFmpeg lỗi khi dựng câu {}", c.id))?; }
    Ok((dst, c.start_ms as f64 / 1000.0))
}

pub struct Mix { pub source: f64, pub music: f64, pub dub: f64, pub duck: bool }
/// Ghép giọng lồng với giọng gốc + nhạc đã tách (hoặc tiếng gốc của video khi chưa tách).
pub fn mux(video: &Path, track: &Path, out: &Path, vocals: Option<&Path>, music: Option<&Path>, m: &Mix, total: f64) -> R<()> {
    let (src, mus, dub) = (m.source.clamp(0.0, 1.0), m.music.clamp(0.0, 4.0), m.dub.max(0.0)); let wide = "[1:a]pan=stereo|c0=c0|c1=c0,aresample=48000[dub48];"; let end = format!("apad,atrim=0:{:.6}[aout]", total.max(0.1));
    // giọng lồng là 24 kHz một kênh; amix lấy theo đầu vào thứ nhất nên phải nâng trước, nếu không nhạc bị hạ theo
    let mut c = ffmpeg(); c.arg("-y").arg("-i").arg(video).arg("-i").arg(track); let f;
    if vocals.is_none() && music.is_none() && av(video).2 {
        let vol = |v: f64| if (v - 1.0).abs() < 0.001 { "anull".to_string() } else { format!("volume={v:.3}") };
        f = if m.duck && src > 0.0 { format!("[0:a]volume={src:.3}[orig];[dub48]volume={dub:.3},asplit=2[dub_sc][dub_mix];[orig][dub_sc]sidechaincompress=threshold=0.02:ratio=6:attack=40:release=250[ducked];[ducked][dub_mix]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,{end}") }
            else { format!("[0:a]{}[orig];[dub48]{}[dub];[orig][dub]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]", vol(src), vol(dub)) };
    } else {
        // (tệp, âm lượng, ngưỡng nén khi có giọng lồng)
        let stems: Vec<_> = [(vocals, src, "threshold=0.02:ratio=6:attack=40:release=250"), (music, mus, "threshold=0.03:ratio=2.2:attack=60:release=300")].into_iter().filter_map(|(p, v, s)| p.filter(|_| v > 0.0).map(|p| (p, v, s))).collect();
        if stems.is_empty() { f = format!("[dub48]volume={dub:.3},{end}"); }
        else {
            let mut v = vec![if m.duck { format!("[dub48]volume={dub:.3},asplit={}[dub_mix]{}", stems.len() + 1, (0..stems.len()).map(|i| format!("[sc{i}]")).collect::<String>()) } else { format!("[dub48]volume={dub:.3}[dub_mix]") }]; let mut labels = "[dub_mix]".to_string();
            for (i, (p, vol, comp)) in stems.iter().enumerate() { c.arg("-i").arg(p); v.push(if m.duck { format!("[{}:a]volume={vol:.3}[r{i}];[r{i}][sc{i}]sidechaincompress={comp}[o{i}]", i + 2) } else { format!("[{}:a]volume={vol:.3}[o{i}]", i + 2) }); labels += &format!("[o{i}]"); }
            // chặn rè khi nhạc và giọng cộng lại vượt 0 dBFS
            v.push(format!("{labels}amix=inputs={}:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95:attack=5:release=50:level=disabled,{end}", stems.len() + 1)); f = v.join(";");
        }
    }
    c.args(["-filter_complex", &format!("{wide}{f}"), "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy"]).args(AAC).arg(out); run(c, "FFmpeg lỗi khi trộn tiếng").map(|_| ())
}

pub struct SubStyle { pub scale: f64, pub size: i64, pub margin: i64 }
/// (cỡ chữ, MarginV) theo đơn vị libass 384x288; biết dải che thì dòng sub nằm giữa dải.
pub fn layout(h: i64, top: Option<i64>, bottom: Option<i64>, s: &SubStyle) -> (i64, i64) {
    let hf = h as f64; let size = if s.size > 0 { s.size.max(10) } else { ((hf * 0.030 * s.scale.max(0.5)) as i64).max(14) }; let cap = (hf * 0.22) as i64;
    let m = match (top, bottom) {
        (Some(t), Some(b)) if h > 0 => round_i((hf - (t + b) as f64 / 2.0) / (hf / 288.0) - size as f64 / 2.0),
        (_, Some(b)) => (h - b + 18).max(28).min(cap), (Some(t), _) => (h - t + 14).max(28).min(cap), _ => 28.max((hf * 0.035) as i64),
    };
    (size, (m + s.margin).min((hf * 0.45) as i64).max(8))
}
pub fn burn(src: &Path, srt: &Path, dst: &Path, top: Option<i64>, bottom: Option<i64>, s: &SubStyle) -> R<()> {
    let (size, margin) = layout(dims(src).1, top, bottom, s); log(format!("->  Ghi sub | MarginV={margin} | FontSize={size}"));
    let esc = srt.to_string_lossy().replace('\\', "\\\\").replace(':', "\\:");
    let vf = format!("subtitles='{esc}':force_style='FontName=Arial,FontSize={size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H60000000,Bold=1,Outline=2,Shadow=1,Alignment=2,MarginV={margin}'");
    log("->  Đang ghi sub vào video..."); let mut r = Err(String::new());
    // NVENC + giải mã CUDA → NVENC → CPU
    for (enc, dec) in if nvenc() { &[(true, true), (true, false), (false, false)][..] } else { &[(false, false)] } {
        let mut c = ffmpeg(); c.arg("-y"); if *dec { c.args(["-hwaccel", "cuda"]); }
        c.arg("-i").arg(src).args(["-vf", &vf, "-map", "0:v:0", "-map", "0:a?"]).args(encoder(*enc).0).args(AAC).arg(dst); r = render(c);
        match &r { Ok(()) => { log(format!("✓  Video có sub: {:.1} MB", mb(dst))); break; } Err(e) => log(format!("⚠  Ghi sub lỗi ({}), thử cách khác... {}", encoder(*enc).1, tail(e, 200))) }
    }
    r
}

/// Mốc giữa của `n` câu rải đều cả phim.
pub fn check_times(v: &[Seg], n: usize) -> Vec<f64> {
    let t: Vec<f64> = v.iter().filter(|s| s.1 > s.0).map(|s| (s.0 + s.1) / 2.0).collect();
    if t.len() <= n { t } else { (0..n).map(|i| t[round_i(i as f64 * (t.len() - 1) as f64 / (n - 1) as f64) as usize]).collect() }
}
/// Ảnh lưới 2 cột để soi dải mờ / sub / logo trước khi đăng. Không làm được cũng không chặn xuất.
fn check_sheet(video: &Path, mut t: Vec<f64>, out: &Path) {
    if t.len() > 1 { t.truncate(t.len() / 2 * 2); } if t.is_empty() { return; } let _ = std::fs::remove_file(out);
    let mut c = ffmpeg(); c.args(["-v", "error", "-y"]); for x in &t { c.args(["-ss", &format!("{x:.2}")]).arg("-i").arg(video); }
    let mut f: Vec<String> = (0..t.len()).map(|i| format!("[{i}:v]trim=end_frame=1,scale=640:-2,setsar=1[t{i}]")).collect();
    if t.len() == 1 { f.push("[t0]null[out]".into()); } else {
        let at = |a: &str, n: usize| if n == 0 { "0".to_string() } else { vec![format!("{a}0"); n].join("+") };
        f.push(format!("{}xstack=inputs={}:layout={}[out]", (0..t.len()).map(|i| format!("[t{i}]")).collect::<String>(), t.len(), (0..t.len()).map(|i| format!("{}_{}", at("w", i % 2), at("h", i / 2))).collect::<Vec<_>>().join("|")));
    }
    c.args(["-filter_complex", &f.join(";"), "-map", "[out]", "-frames:v", "1", "-q:v", "3"]).arg(out);
    match run(c, "") { Ok(_) if out.exists() => log("Ảnh kiểm tra trước khi đăng: kiem_tra_khung.jpg (soi dải mờ che sub gốc, sub Việt giữa dải, logo đã che)"), r => log(format!("⚠  Không dựng được ảnh kiểm tra. {}", r.err().unwrap_or_default())) }
}

pub fn meta(dir: &Path) -> Value { std::fs::read_to_string(dir.join("render_meta.json")).ok().and_then(|s| serde_json::from_str(&s).ok()).filter(Value::is_object).unwrap_or(json!({})) }
pub fn export(dir: &Path, burn_sub: bool, st: &SubStyle) -> R<PathBuf> {
    let p = Project::load(&dir.join("dub_timeline.json"))?; let (meta, seg) = (meta(dir), dir.join("dub_segments"));
    let solo = p.tracks.iter().any(|t| t.kind == "dub" && t.solo);
    let mut clips: Vec<Clip> = vec![];
    for t in p.tracks.iter().filter(|t| t.kind == "dub" && !t.mute && (!solo || t.solo)) { let mut c: Vec<Clip> = t.clips.iter().filter(|c| !c.mute && c.volume > 0.0).cloned().collect(); c.sort_by_key(|c| (c.start_ms, c.id)); clips.append(&mut c); }
    if clips.is_empty() { return Err("Phim không có câu giọng nào đang bật.".into()); }
    let mut video = dir.join(&p.video); if meta["cover_at_export"] == true { video = covered(&video, dir, &meta)?; }
    let placed = par(&clips, std::thread::available_parallelism().map_or(4, |n| n.get()), |c| fit(c, &seg))?;
    let subs: Vec<Seg> = if p.subtitles.is_empty() { clips.iter().map(|c| (c.start_ms, c.end_ms(), c.text.clone())).collect() } else { let mut s = p.subtitles.clone(); s.sort_by_key(|s| (s.start_ms, s.id)); s.into_iter().map(|s| (s.start_ms, s.end_ms, s.text)).collect::<Vec<_>>() }
        .into_iter().filter(|s| !s.2.trim().is_empty()).map(|(a, b, t)| (a as f64 / 1000.0, b as f64 / 1000.0, t)).collect();
    // độ dài luồng hình chứ không phải cả tệp: tiếng cắt đúng bằng hình
    let total = match av(&video).0 { d if d > 0.0 => d, _ => duration(&video) };
    let (track, out, srt) = (dir.join("audio_long_tieng_chinh_sua.wav"), dir.join("video_long_tieng_chinh_sua.mp4"), dir.join("file_sub_viet_long_tieng_chinh_sua.srt"));
    dub_track(&placed, total, &track)?;
    let stem = |n: &str| Some(dir.join(n)).filter(|p| p.metadata().is_ok_and(|m| m.len() > 44)); let (voc, mus) = (stem("audio_giong_noi.wav"), stem("audio_nhac_nen.wav"));
    mux(&video, &track, &out, voc.as_deref(), mus.as_deref(), &Mix { source: p.source_volume, music: p.music_volume, dub: p.dub_volume, duck: p.ducking }, total)?;
    write_srt(&subs, &srt, 45)?;
    let (v, a, _) = av(&out);
    if v > 0.0 && a > 0.0 && (v - a).abs() > 1.0 / p.fps {
        log(format!("Cảnh báo: tiếng {a:.3}s lệch hình {v:.3}s, đang căn lại…")); let tmp = dir.join("video_long_tieng_chinh_sua.fix.mp4");
        let mut c = ffmpeg(); c.arg("-y").arg("-i").arg(&out).args(["-filter:a", &format!("apad,atrim=0:{v:.6}"), "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy"]).args(AAC).arg(&tmp);
        if run(c, "").is_err() || std::fs::rename(&tmp, &out).is_err() { let _ = std::fs::remove_file(&tmp); }
    }
    let mut last = out.clone();
    if burn_sub && !subs.is_empty() { last = dir.join("video_sub_viet_long_tieng_chinh_sua.mp4"); burn(&out, &srt, &last, meta["subtitle_top_y"].as_i64(), meta["subtitle_bottom_y"].as_i64(), st)?; }
    check_sheet(&last, check_times(&subs, 6), &dir.join("kiem_tra_khung.jpg"));
    match crate::check::sync(dir) { Ok((s, _)) => log(format!("Kiểm tra khớp tiếng (qa_sync.txt):\n{s}")), Err(e) => log(format!("⚠  Không kiểm tra khớp tiếng được: {e}")) } Ok(last)
}
