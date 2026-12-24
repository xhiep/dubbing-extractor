//! Sóng âm cho dòng thời gian: mỗi giây 200 mức to nhỏ (0–255), nạp ở luồng phụ nên mở phim không phải chờ.
use crate::work::NO_WINDOW;
use eframe::egui;
use std::collections::HashMap;
use std::io::Read;
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex, atomic::{AtomicBool, Ordering::Relaxed}};

pub const RATE: usize = 200;
pub type Peaks = Arc<Vec<u8>>;
pub struct Waves { map: Arc<Mutex<HashMap<String, Peaks>>>, closed: Arc<AtomicBool>, dir: PathBuf }

/// Các dải tiếng của video gốc có trong thư mục phim: (tên hiện, tệp, có phải nhạc).
pub fn stems(dir: &Path) -> Vec<(&'static str, &'static str, bool)> {
    let v = vec![("Giọng gốc", "audio_giong_noi.wav", false), ("Nhạc nền", "audio_nhac_nen.wav", true)];
    if v.iter().all(|s| dir.join(s.1).is_file()) { v } else if dir.join("audio_goc.mp3").is_file() { vec![("Tiếng gốc", "audio_goc.mp3", false)] } else { vec![] }
}

impl Waves {
    pub fn load(ffmpeg: PathBuf, cache: &Path, dir: &Path, clips: Vec<String>, ctx: &egui::Context) -> Waves {
        let w = Waves { map: Default::default(), closed: Default::default(), dir: dir.into() };
        for (_, f, _) in stems(dir) {
            let (m, c, x, src, ff) = (w.map.clone(), w.closed.clone(), ctx.clone(), dir.join(f), ffmpeg.clone());
            // sóng đã tính thì cất lại, lần sau mở phim là có ngay; tệp tiếng đổi kích thước hoặc giờ sửa thì tính lại
            let stamp = src.metadata().ok().and_then(|d| Some((d.len(), d.modified().ok()?.duration_since(std::time::UNIX_EPOCH).ok()?.as_secs()))).unwrap_or_default();
            let keep = cache.join(format!("song_{}_{f}_{}_{}.bin", dir.file_name().unwrap_or_default().to_string_lossy(), stamp.0, stamp.1));
            std::thread::spawn(move || {
                if let Ok(v) = std::fs::read(&keep) { put(&m, f.into(), v); } else if let Some(v) = decode(&ff, &src, &c, |part| { put(&m, f.into(), part.to_vec()); x.request_repaint(); }) { let _ = keep.parent().map(std::fs::create_dir_all); let _ = std::fs::write(&keep, &v); put(&m, f.into(), v); }
                x.request_repaint();
            });
        }
        let (m, c, d, x) = (w.map.clone(), w.closed.clone(), dir.join("dub_segments"), ctx.clone());
        std::thread::spawn(move || { for (i, f) in clips.into_iter().enumerate() { if c.load(Relaxed) { return; } if let Some(p) = std::fs::read(d.join(&f)).ok().and_then(|b| wav_peaks(&b)) { put(&m, f, p); } if i % 50 == 0 { x.request_repaint(); } } x.request_repaint(); });
        w
    }
    /// Nạp thêm một câu vừa đọc lại.
    pub fn add(&self, file: &str) { if let Some(p) = std::fs::read(self.dir.join("dub_segments").join(file)).ok().and_then(|b| wav_peaks(&b)) { put(&self.map, file.into(), p); } }
    pub fn get(&self, file: &str) -> Option<Peaks> { self.map.lock().ok()?.get(file).cloned() }
}
impl Drop for Waves { fn drop(&mut self) { self.closed.store(true, Relaxed); } }
fn put(m: &Mutex<HashMap<String, Peaks>>, k: String, v: Vec<u8>) { if let Ok(mut m) = m.lock() { m.insert(k, Arc::new(v)); } }

fn decode(ffmpeg: &Path, src: &Path, closed: &AtomicBool, part: impl Fn(&[u8])) -> Option<Vec<u8>> {
    const N: usize = 8000 / RATE * 2;
    let mut k = Command::new(ffmpeg).args(["-v", "error", "-nostdin", "-i"]).arg(src).args(["-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]).creation_flags(NO_WINDOW).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().ok()?;
    let mut o = std::io::BufReader::with_capacity(1 << 18, k.stdout.take()?); let (mut b, mut v) = ([0u8; N], vec![]);
    while !closed.load(Relaxed) && o.read_exact(&mut b).is_ok() { v.push(b.chunks_exact(2).map(|s| i16::from_le_bytes([s[0], s[1]]).unsigned_abs()).max().map_or(0, |m| (m.min(32767) >> 7) as u8)); if v.len() % (RATE * 300) == 0 { part(&v); } } // hiện dần mỗi 5 phút phim
    let whole = !closed.load(Relaxed); let _ = k.kill(); let _ = k.wait(); (whole && !v.is_empty()).then_some(v)
}
/// Đọc thẳng WAV PCM 16 bit hoặc số thực 32 bit (hai kiểu bộ tạo giọng ghi ra).
fn wav_peaks(b: &[u8]) -> Option<Vec<u8>> {
    if b.get(..4)? != b"RIFF" { return None; }
    let u16_ = |i: usize| Some(u16::from_le_bytes(b.get(i..i + 2)?.try_into().ok()?) as usize); let u32_ = |i: usize| Some(u32::from_le_bytes(b.get(i..i + 4)?.try_into().ok()?) as usize);
    let (mut at, mut fmt) = (12, None);
    loop {
        let (id, len) = (b.get(at..at + 4)?, u32_(at + 4)?); let body = at + 8;
        if id == b"fmt " { let tag = u16_(body)?; fmt = Some((if tag == 0xFFFE { u16_(body + 24)? } else { tag }, u16_(body + 2)?, u32_(body + 4)?, u16_(body + 14)?)); }
        if id == b"data" {
            let (tag, ch, rate, bits) = fmt?; let d = &b[body.min(b.len())..body.saturating_add(len).min(b.len())]; let step = (rate / RATE).max(1) * ch.max(1) * bits / 8; if step == 0 { return None; }
            let one: fn(&[u8]) -> f32 = match (tag, bits) { (1, 16) => |s| i16::from_le_bytes([s[0], s[1]]) as f32 / 32768.0, (3, 32) => |s| f32::from_le_bytes([s[0], s[1], s[2], s[3]]), _ => return None };
            return Some(d.chunks(step).map(|c| (c.chunks_exact(bits / 8).map(|s| one(s).abs()).fold(0.0, f32::max) * 255.0).min(255.0) as u8).collect());
        }
        at = body.checked_add(len)?.checked_add(len & 1)?;
    }
}

/// Vẽ sóng đối xứng qua trục giữa của `r`, chỉ phần trong `see`. `at(x)` đổi toạ độ ngang ra mili giây trong tệp tiếng.
pub fn paint(p: &egui::Painter, r: egui::Rect, see: egui::Rect, peaks: &[u8], gain: f32, col: egui::Color32, at: impl Fn(f32) -> f64) {
    let (a, b) = (r.left().max(see.left()).floor(), r.right().min(see.right())); let half = r.height() / 2.0 - 1.0; let mut m = egui::Mesh::default(); let mut x = a;
    while x < b {
        let i = |x: f32| (at(x).max(0.0) * RATE as f64 / 1000.0) as usize; let (s, e) = (i(x), i(x + 1.0)); if s >= peaks.len() { break; }
        let v = peaks[s..e.max(s + 1).min(peaks.len())].iter().copied().max().unwrap_or(0) as f32 / 255.0; let h = ((v * gain).min(1.0).powf(0.7) * half).max(0.5);
        m.add_colored_rect(egui::Rect::from_min_max(egui::pos2(x.max(r.left()), r.center().y - h), egui::pos2((x + 1.0).min(b), r.center().y + h)), col); x += 1.0;
    }
    p.add(m);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn doc_wav() {
        let mut b = b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0\x01\0\x01\0".to_vec(); b.extend(24000u32.to_le_bytes()); b.extend(48000u32.to_le_bytes()); b.extend([2, 0, 16, 0]); b.extend(b"LIST\x03\0\0\0abc\0data"); b.extend(u32::MAX.to_le_bytes());
        for i in 0..240 { b.extend((if i < 120 { 0i16 } else { -16384 }).to_le_bytes()); }
        assert_eq!(wav_peaks(&b), Some(vec![0, 127])); assert_eq!(wav_peaks(b"RIFF"), None); assert_eq!(wav_peaks(&b[..30]), None);
    }
}
