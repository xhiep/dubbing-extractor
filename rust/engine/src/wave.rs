//! Đọc/ghi WAV PCM, tìm đầu và cuối lời nói (bản gốc: timeline/speech_bounds.py).
use std::fs::File;
use std::io::{BufReader, Read, Seek, SeekFrom, Write};
use std::path::Path;

pub struct Wav { r: BufReader<File>, pub rate: usize, pub ch: usize, bits: usize, pub frames: usize }
impl Wav {
    /// None: không phải WAV PCM số nguyên.
    pub fn open(p: &Path) -> Option<Wav> {
        let f = File::open(p).ok()?; let size = f.metadata().ok()?.len(); let mut r = BufReader::with_capacity(1 << 20, f); let mut h = [0u8; 12]; r.read_exact(&mut h).ok()?;
        if &h[..4] != b"RIFF" || &h[8..] != b"WAVE" { return None; } let (mut rate, mut ch, mut bits) = (0, 0, 0);
        loop {
            let mut h = [0u8; 8]; r.read_exact(&mut h).ok()?; let n = u32::from_le_bytes([h[4], h[5], h[6], h[7]]) as u64;
            match &h[..4] {
                b"fmt " => { let mut b = vec![0; (n + n % 2).min(256) as usize]; r.read_exact(&mut b).ok()?; let u = |i: usize| b.get(i..i + 2).map_or(0, |x| u16::from_le_bytes([x[0], x[1]]) as usize); if !matches!(u(0), 1 | 0xFFFE) { return None; } ch = u(2); rate = u(4) | u(6) << 16; bits = u(14); }
                b"data" => { if rate == 0 || ch == 0 || !matches!(bits, 16 | 32) { return None; } let left = size.saturating_sub(r.stream_position().ok()?); return Some(Wav { frames: n.min(left) as usize / (ch * bits / 8), r, rate, ch, bits }); }
                _ => { r.seek(SeekFrom::Current((n + n % 2) as i64)).ok()?; }
            }
        }
    }
    pub fn secs(&self) -> f64 { self.frames as f64 / self.rate as f64 }
    /// Đọc tối đa `n` khung tiếp theo, trộn về một kênh.
    pub fn mono(&mut self, n: usize) -> Vec<f32> {
        let w = self.bits / 8 * self.ch; let n = n.min(self.frames); self.frames -= n; let mut b = vec![0; n * w]; if self.r.read_exact(&mut b).is_err() { return vec![]; }
        let one = |c: &[u8]| if c.len() == 2 { i16::from_le_bytes([c[0], c[1]]) as f32 / 32768.0 } else { i32::from_le_bytes([c[0], c[1], c[2], c[3]]) as f32 / 2147483648.0 };
        b.chunks_exact(w).map(|f| f.chunks_exact(self.bits / 8).map(one).sum::<f32>() / self.ch as f32).collect()
    }
    /// Mẫu nguyên bản nếu đúng 24 kHz một kênh 16-bit.
    pub fn voice(mut self) -> Option<Vec<i16>> {
        if (self.rate, self.ch, self.bits) != (24000, 1, 16) { return None; } let mut b = vec![0; self.frames * 2]; self.r.read_exact(&mut b).ok()?;
        Some(b.chunks_exact(2).map(|c| i16::from_le_bytes([c[0], c[1]])).collect())
    }
}
pub fn write(p: &Path, v: impl ExactSizeIterator<Item = i16>) -> std::io::Result<()> {
    let n = (v.len() * 2) as u32; let mut f = std::io::BufWriter::with_capacity(1 << 20, File::create(p)?);
    f.write_all(b"RIFF")?; f.write_all(&(36 + n).to_le_bytes())?; f.write_all(b"WAVEfmt \x10\0\0\0\x01\0\x01\0")?; f.write_all(&24000u32.to_le_bytes())?; f.write_all(&48000u32.to_le_bytes())?; f.write_all(&[2, 0, 16, 0])?; f.write_all(b"data")?; f.write_all(&n.to_le_bytes())?;
    for x in v { f.write_all(&x.to_le_bytes())?; } f.flush()
}

/// Độ to từng khung 10 ms (dBFS).
fn levels(s: &[f32], frame: usize) -> Vec<f32> { s.chunks_exact(frame).map(|c| 10.0 * (c.iter().map(|x| (*x as f64) * (*x as f64)).sum::<f64>() / frame as f64 + 1e-12).log10()).map(|x| x as f32).collect() }
fn top(l: &[f32]) -> f32 { l.iter().copied().fold(f32::MIN, f32::max) }
/// VoiceStudio hay mở đầu bằng một tiếng "ư" ngắn rồi im mới vào lời: trả khung bắt đầu lời thật.
fn after_blip(l: &[f32], peak: f32) -> Option<usize> {
    let begin = l.iter().position(|x| *x > peak - 28.0)?; if begin > 10 { return None; } let limit = begin + 20;
    let seg = &l[begin..limit.min(l.len())]; let blip = top(seg); let t = begin + seg.iter().position(|x| *x == blip)?;
    let quiet = l[t..(limit + 1).min(l.len())].iter().position(|x| *x < blip - 10.0)?; if blip > peak - 4.0 { return None; }
    let end = t + quiet; let strong = end + l[end..].iter().position(|x| *x > peak - 15.0)?;
    // kéo ngược từ nguyên âm to đầu tiên để giữ phụ âm đầu, dừng ở khoảng im
    let edge = (peak - 28.0).max(l[end..=strong].iter().copied().fold(f32::MAX, f32::min) + 6.0); let mut first = strong; while first > end && l[first - 1] > edge { first -= 1; }
    (first - end >= 6).then_some(first)
}
/// (ms cắt đầu, ms cắt cuối) phần thở/ồn nhỏ của một câu giọng; (0, 0) khi không đáng cắt.
pub fn trim_ms(p: &Path) -> (i64, i64) {
    let Some(mut w) = Wav::open(p) else { return (0, 0) }; let rate = w.rate; let s = w.mono(usize::MAX); let l = levels(&s, (rate / 100).max(1)); if l.len() < 3 { return (0, 0); }
    let total = dub_core::round_i(s.len() as f64 * 1000.0 / rate as f64); let peak = top(&l); let core = (peak - 18.0).max(-45.0);
    let (Some(mut a), Some(mut b)) = (l.iter().position(|x| *x > core), l.iter().rposition(|x| *x > core)) else { return (0, 0) };
    let edge = (peak - 28.0).max(-45.0); while a > 0 && l[a - 1] > edge { a -= 1; } if let Some(f) = after_blip(&l, peak) { a = a.max(f); } while b < l.len() - 1 && l[b + 1] > edge { b += 1; }
    let cut = |x: i64| if x >= 10 { x } else { 0 }; let (i, o) = (cut(a as i64 * 10 - 30), cut(total - total.min((b as i64 + 1) * 10) - 50));
    if total - i - o < 200 { (0, 0) } else { (i, o) }
}
/// Đầu các đoạn tiếng nói (giây) trong giọng gốc đã tách nhạc.
pub fn onsets(p: &Path) -> Vec<f64> {
    let Some(mut w) = Wav::open(p) else { return vec![] }; let f = (w.rate / 100).max(1); let mut l = vec![];
    loop { let s = w.mono(f * 6000); if s.is_empty() { break; } l.append(&mut levels(&s, f)); } if l.is_empty() { return vec![]; }
    let mut o = l.clone(); o.sort_by(f32::total_cmp); let x = 0.95 * (o.len() - 1) as f64; let (i, t) = (x as usize, x.fract()); let p95 = o[i] as f64 + (o[(i + 1).min(o.len() - 1)] - o[i]) as f64 * t;
    let lim = (p95 - 20.0).max(-45.0) as f32; let v: Vec<bool> = l.iter().map(|x| *x > lim).collect();
    (0..v.len()).filter(|&i| v[i] && !v[i.saturating_sub(8)..i].contains(&true) && v[i..(i + 10).min(v.len())].iter().filter(|x| **x).count() >= 7).map(|i| (i as i64 * 10) as f64 / 1000.0).collect()
}
