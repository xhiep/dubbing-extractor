//! Ảnh bìa: hai dòng chữ nghiêng viền đen, quầng màu, trắng trên vàng dưới; {chữ} là phần nhấn đỏ cam (bản gốc: tools/chu_thumb.py).
use crate::proc::*;
use ab_glyph::{Font, FontVec, PxScale, ScaleFont, VariableFont};
use std::path::Path;

const W: usize = 2560; // vẽ gấp đôi rồi thu về 1280x720
const H: usize = 1440;
const SIZE: f32 = 300.0;
const PAD: f32 = 130.0;
const SKEW: f32 = 0.16;
type Rgb = [f32; 3];
struct Img { w: usize, h: usize, px: Vec<[f32; 4]> } // màu đã nhân alpha

/// Khoảng cách tới nét chữ gần nhất, theo từng hàng rồi từng cột (Felzenszwalb).
fn distance(m: &[f32], w: usize, h: usize) -> Vec<f32> {
    let pass = |f: &[f32]| -> Vec<f32> {
        let n = f.len(); let (mut v, mut z, mut out) = (vec![0usize; n], vec![0f32; n + 1], vec![0f32; n]); let mut k = 0; z[0] = f32::MIN; z[1] = f32::MAX;
        for q in 1..n { loop { let p = v[k]; let s = ((f[q] + (q * q) as f32) - (f[p] + (p * p) as f32)) / (2 * (q - p)) as f32; if s <= z[k] && k > 0 { k -= 1; continue; } if s > z[k] { k += 1; } v[k] = q; z[k] = s; z[k + 1] = f32::MAX; break; } }
        k = 0; for (q, o) in out.iter_mut().enumerate() { while z[k + 1] < q as f32 { k += 1; } let d = q as f32 - v[k] as f32; *o = d * d + f[v[k]]; } out
    };
    let mut a: Vec<f32> = m.iter().map(|x| if *x > 0.5 { 0.0 } else { 1e8 }).collect(); for r in a.chunks_exact_mut(w) { let o = pass(r); r.copy_from_slice(&o); }
    for x in 0..w { let c: Vec<f32> = (0..h).map(|y| a[y * w + x]).collect(); for (y, d) in pass(&c).into_iter().enumerate() { a[y * w + x] = d.sqrt(); } } a
}
fn blur(m: &[f32], w: usize, h: usize, sigma: f32) -> Vec<f32> {
    let r = (sigma * 3.0) as i64; let k: Vec<f32> = (-r..=r).map(|i| (-(i * i) as f32 / (2.0 * sigma * sigma)).exp()).collect(); let sum: f32 = k.iter().sum();
    let go = |m: &[f32], step: i64, len: i64, pos: fn(usize, usize) -> i64| -> Vec<f32> { (0..m.len()).map(|i| { let p = pos(i, w); k.iter().zip(-r..).filter(|(_, d)| p + d >= 0 && p + d < len).map(|(k, d)| k * m[(i as i64 + d * step) as usize]).sum::<f32>() / sum }).collect() };
    go(&go(m, 1, w as i64, |i, w| (i % w) as i64), w as i64, h as i64, |i, w| (i / w) as i64)
}
fn mix(a: Rgb, b: Rgb, k: f32) -> Rgb { [0, 1, 2].map(|i| a[i] + (b[i] - a[i]) * k.clamp(0.0, 1.0)) }

/// Một dòng chữ đã nghiêng, cắt sát, rộng đúng `width` (hoặc thấp hơn để không quá `max_h`).
fn line(font: &FontVec, text: &str, top: Rgb, bottom: Rgb, glow: Rgb, width: f32, max_h: f32) -> R<Img> {
    let per_em = font.height_unscaled() / font.units_per_em().unwrap_or(1000.0); let sc = PxScale::from(SIZE * per_em); let f = font.as_scaled(sc); let mut x = PAD; let mut hot = false; let mut glyphs = vec![]; let mut last = None;
    for c in text.chars() { match c { '{' => hot = true, '}' => hot = false, c => { let id = f.glyph_id(c); if id.0 == 0 { return Err(format!("Phông Bahnschrift không có chữ '{c}'")); } if let Some(p) = last { x += f.kern(p, id); } glyphs.push((id.with_scale_and_position(sc, ab_glyph::point(x, PAD + f.ascent())), hot)); x += f.h_advance(id); last = Some(id); } } }
    if glyphs.is_empty() { return Err("Dòng chữ ảnh bìa đang trống.".into()); } let (w, h) = ((x + PAD) as usize, (SIZE * 1.5 + 2.0 * PAD) as usize); let (mut fill, mut red) = (vec![0f32; w * h], vec![false; w * h]);
    for (g, hot) in glyphs { if let Some(o) = font.outline_glyph(g) { let b = o.px_bounds().min; o.draw(|gx, gy, a| { let (x, y) = (b.x as i64 + gx as i64, b.y as i64 + gy as i64); if x >= 0 && y >= 0 && (x as usize) < w && (y as usize) < h { let i = y as usize * w + x as usize; fill[i] = (fill[i] + a).min(1.0); red[i] |= hot && a > 0.0; } }); } }
    let d = distance(&fill, w, h); let halo = blur(&d.iter().map(|d| (33.5 - d).clamp(0.0, 1.0)).collect::<Vec<_>>(), w, h, 16.0);
    let px: Vec<[f32; 4]> = (0..w * h).map(|i| {
        let k = ((i / w) as f32 - PAD - 40.0) / (SIZE * 0.95); let ink = if red[i] { mix([255.0, 190.0, 60.0], [255.0, 40.0, 20.0], k) } else { mix(top, bottom, k) }; let a = (halo[i] * 1.5).min(1.0); let mut p = [glow[0] * a, glow[1] * a, glow[2] * a, a];
        for (c, a) in [([8.0, 4.0, 10.0], (26.5 - d[i]).clamp(0.0, 1.0)), (ink, fill[i])] { for j in 0..3 { p[j] = c[j] * a + p[j] * (1.0 - a); } p[3] = a + p[3] * (1.0 - a); } p
    }).collect();
    // khung sát chữ sau khi nghiêng
    let (mut x0, mut x1, mut y0, mut y1) = (f32::MAX, f32::MIN, usize::MAX, 0); for (i, p) in px.iter().enumerate() { if p[3] > 0.004 { let y = i / w; let x = (i % w) as f32 + SKEW * (h - y) as f32; x0 = x0.min(x); x1 = x1.max(x + 1.0); y0 = y0.min(y); y1 = y1.max(y + 1); } }
    let k = (width / (x1 - x0)).min(max_h / (y1 - y0) as f32); let (nw, nh) = (((x1 - x0) * k) as usize, ((y1 - y0) as f32 * k) as usize); const N: usize = 3; let mut out = vec![[0f32; 4]; nw * nh];
    for (i, o) in out.iter_mut().enumerate() { for s in 0..N * N {
        let at = |v: usize, s: usize| (v as f32 + (s as f32 + 0.5) / N as f32) / k; let y = y0 as f32 + at(i / nw, s / N); let x = x0 + at(i % nw, s % N) - SKEW * (h as f32 - y) - 0.5; let y = y - 0.5; let (fx, fy) = (x.floor(), y.floor());
        for (dx, dy) in [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0)] { let (u, v) = (fx + dx, fy + dy); if u >= 0.0 && v >= 0.0 && u < w as f32 && v < h as f32 { let a = (1.0 - (x - u).abs()) * (1.0 - (y - v).abs()) / (N * N) as f32; for j in 0..4 { o[j] += px[v as usize * w + u as usize][j] * a; } } }
    } }
    Ok(Img { w: nw, h: nh, px: out })
}

pub fn make(src: &Path, dst: &Path, a: &str, b: &str, glow: &str) -> R<()> {
    let g = u32::from_str_radix(glow.trim_start_matches('#'), 16).ok().filter(|_| glow.trim_start_matches('#').len() == 6).ok_or(format!("Màu quầng phải dạng #e01020, không phải {glow}"))?; let glow = [(g >> 16) as f32, (g >> 8 & 255) as f32, (g & 255) as f32];
    let p = Path::new(&std::env::var("WINDIR").unwrap_or_else(|_| "C:\\Windows".into())).join("Fonts/bahnschrift.ttf"); let mut font = FontVec::try_from_vec(std::fs::read(&p).map_err(|e| format!("Không đọc được {}: {e}", p.display()))?).map_err(|e| e.to_string())?; font.set_variation(b"wght", 700.0); font.set_variation(b"wdth", 75.0);
    let mut c = ffmpeg(); c.args(["-v", "error"]).arg("-i").arg(src).args(["-vf", &format!("scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}:(iw-ow)/2:(ih-oh)*0.25,format=rgb24"), "-frames:v", "1", "-f", "rawvideo", "-"]); let bg = run(c, "Không đọc được ảnh nền")?; if bg.len() != W * H * 3 { return Err("Ảnh nền hỏng.".into()); }
    let max = 284.0; let (one, two) = std::thread::scope(|s| { let x = s.spawn(|| line(&font, a, [255.0; 3], [205.0, 212.0, 225.0], glow, 2260.0, max)); let y = line(&font, b, [255.0, 246.0, 90.0], [255.0, 190.0, 0.0], glow, 2500.0, max); (x.join().unwrap_or_else(|_| Err("Vẽ chữ hỏng".into())), y) }); let (one, two) = (one?, two?);
    let mut px: Vec<f32> = bg.iter().enumerate().map(|(i, v)| { let y = (i / 3 / W) as f32 / H as f32; let k = 190.0 / 255.0 * ((y - 0.58) / 0.42).max(0.0); *v as f32 * (1.0 - k) + [4.0, 2.0, 10.0][i % 3] * k }).collect();
    let y2 = H - two.h - 40; let y1 = y2 + 72 - one.h; for (m, y) in [(&one, y1), (&two, y2)] { let x = (W - m.w) / 2; for (i, p) in m.px.iter().enumerate() { let o = ((y + i / m.w) * W + x + i % m.w) * 3; for j in 0..3 { px[o + j] = p[j] + px[o + j] * (1.0 - p[3]); } } }
    let raw: Vec<u8> = px.iter().map(|v| v.round().clamp(0.0, 255.0) as u8).collect(); let mut c = ffmpeg(); c.args(["-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", &format!("{W}x{H}"), "-i", "-", "-vf", "scale=1280:720:flags=lanczos", "-frames:v", "1", "-q:v", "2"]).arg(dst); feed(c, |w| std::io::Write::write_all(w, &raw))
}

#[cfg(test)]
mod tests { use super::*; #[test] fn khoang_cach() { let mut m = vec![0f32; 7 * 5]; m[2 * 7 + 1] = 1.0; let d = distance(&m, 7, 5); assert_eq!((d[2 * 7 + 1], d[2 * 7 + 5]), (0.0, 4.0)); assert!((d[4 * 7 + 3] - 8f32.sqrt()).abs() < 1e-4); assert!(distance(&[0.0; 6], 3, 2).iter().all(|d| *d > 100.0)); } }
