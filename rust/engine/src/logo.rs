//! Dò logo đứng yên ở bốn góc và dòng chữ mờ trôi quanh khung (bản gốc: logo_detector.py, nửa đầu moving_logo.py).
use crate::{export::par, media, ocr::{self, matching, Engine, Img}, proc::*};
use dub_core::{config::Config, round_i, round_n};
use std::path::Path;

const W: usize = 480; // khung phân tích
const CELL: usize = 8;
const PAD: f64 = 0.012;
const GROW: usize = 8;
type Frac = [f64; 4]; // x, y, rộng, cao theo tỉ lệ khung

/// `n` khung xám rải đều cả phim, bỏ 5% đầu và cuối; khung không đọc được thì bỏ.
pub fn sample(v: &Path, n: usize, w: usize, h: usize, total: f64) -> R<Vec<Vec<u8>>> {
    let at: Vec<f64> = if total > 1.0 { (0..n).map(|i| total * (0.05 + 0.9 * i as f64 / (n - 1) as f64)).collect() } else { vec![0.0] };
    Ok(par(&at, 8, |t| -> R<Vec<u8>> { let mut c = ffmpeg(); c.args(["-v", "error", "-ss", &format!("{t:.2}")]).arg("-i").arg(v).args(["-frames:v", "1", "-vf", &format!("scale={w}:{h},format=gray"), "-f", "rawvideo", "-"]); Ok(run_with(c, |_| {})?.1) })?.into_iter().filter(|f| f.len() == w * h).collect())
}
/// Điểm ảnh là cạnh ở hầu hết khung mà gần như không đổi độ sáng.
fn still_edges(f: &[Vec<u8>], w: usize, h: usize) -> Vec<bool> {
    let n = f.len() as f64;
    (0..w * h).map(|i| {
        let (x, y) = (i % w, i / w); let (mut edge, mut s, mut q) = (0, 0.0, 0.0);
        for d in f { let p = |x: usize, y: usize| d[y * w + x] as f64; let g = |a: usize, m: usize, v: &dyn Fn(usize) -> f64| { let (l, r) = (a.saturating_sub(1), (a + 1).min(m - 1)); (v(r) - v(l)) / (r - l) as f64 }; edge += (g(x, w, &|x| p(x, y)).hypot(g(y, h, &|y| p(x, y))) > 20.0) as usize; let v = p(x, y); s += v; q += v * v; }
        edge as f64 / n >= 0.6 && (q / n - (s / n).powi(2)).max(0.0).sqrt() <= 40.0
    }).collect()
}
/// Gom ô lưới logo trong từng góc thành hộp; `skip` là các hàng bỏ qua (dải che sub gốc).
fn corner_boxes(m: &[bool], w: usize, h: usize, skip: Option<(f64, f64)>) -> Vec<Frac> {
    let skip = skip.map(|(a, b)| ((a.max(0.0) * h as f64) as usize, (b.min(1.0) * h as f64) as usize + 1)); let (rows, cols) = (h / CELL, w / CELL); if rows == 0 || cols == 0 { return vec![]; }
    let hot = |r: usize, c: usize| (0..CELL * CELL).filter(|i| { let y = r * CELL + i / CELL; m[y * w + c * CELL + i % CELL] && !skip.is_some_and(|(a, b)| (a..b).contains(&y)) }).count() as f64 / (CELL * CELL) as f64 >= 0.06; let hot: Vec<Vec<bool>> = (0..rows).map(|r| (0..cols).map(|c| hot(r, c)).collect()).collect();
    let mid: Vec<bool> = hot[rows / 4..rows - rows / 4].iter().flat_map(|r| r[cols / 4..cols - cols / 4].iter().copied()).collect(); if mid.iter().filter(|x| **x).count() as f64 / mid.len().max(1) as f64 > 0.15 { return vec![]; } // cả hình đứng yên: không phân biệt được logo
    let (cw, ch) = (((cols as f64 * 0.40) as usize).max(1), ((rows as f64 * 0.28) as usize).max(1)); let mut out = vec![];
    for (r0, c0) in [(0, 0), (0, cols - cw), (rows - ch, 0), (rows - ch, cols - cw)] {
        let on = |r: usize, c: usize| (r0..r0 + ch).contains(&r) && (c0..c0 + cw).contains(&c) && hot[r][c]; let near = |r: usize, c: usize| (r.saturating_sub(1)..r + 2).any(|y| (c.saturating_sub(1)..c + 2).any(|x| (y, x) != (r, c) && on(y, x))); // ô lẻ loi là nhiễu
        let v: Vec<(usize, usize)> = (r0..r0 + ch).flat_map(|r| (c0..c0 + cw).map(move |c| (r, c))).filter(|&(r, c)| on(r, c) && near(r, c)).collect(); if v.len() < 2 { continue; }
        let f = |x: usize, n: usize| (x * CELL) as f64 / n as f64; let (ys, xs) = (v.iter().map(|p| p.0), v.iter().map(|p| p.1)); let (y0, y1, x0, x1) = (f(ys.clone().min().unwrap_or(0), h), f(ys.max().unwrap_or(0) + 1, h), f(xs.clone().min().unwrap_or(0), w), f(xs.max().unwrap_or(0) + 1, w)); if x1 - x0 > 0.45 { continue; } // viền khung
        let (x0, y0, x1, y1) = ((x0 - PAD).max(0.0), (y0 - PAD).max(0.0), (x1 + PAD).min(1.0), (y1 + PAD).min(1.0)); out.push([x0, y0, x1 - x0, y1 - y0].map(|v| round_n(v, 4)));
    }
    out
}
/// Trung bình ô vuông `k`x`k` quanh mỗi điểm, mép ảnh lấy đối xứng.
pub fn blur(d: &[u8], w: usize, h: usize, k: usize) -> Vec<f32> {
    let r = (k / 2) as i64; let at = |i: i64, n: usize| { let n = n as i64; let i = if i < 0 { -i } else if i >= n { 2 * n - 2 - i } else { i }; i.clamp(0, n - 1) as usize };
    let line = |src: &dyn Fn(usize) -> f64, n: usize, put: &mut dyn FnMut(usize, f64)| { let mut s: f64 = (-r..=r).map(|i| src(at(i, n))).sum(); for i in 0..n { put(i, s); s += src(at(i as i64 + r + 1, n)) - src(at(i as i64 - r, n)); } };
    let (mut a, mut b) = (vec![0f64; w * h], vec![0f32; w * h]); for y in 0..h { line(&|x| d[y * w + x] as f64, w, &mut |x, s| a[y * w + x] = s); } for x in 0..w { line(&|y| a[y * w + x], h, &mut |y, s| b[y * w + x] = (s / (k * k) as f64) as f32); } b
}
/// Nới hộp sang hai bên cho đủ dòng chữ: chữ mảnh ở đầu/cuối logo hay lọt khỏi lưới dò.
fn grow(b: Vec<Frac>, f: &[Vec<u8>], w: usize, h: usize) -> Vec<Frac> {
    if b.is_empty() { return b; } let (mut up, mut dn) = (vec![0u32; w * h], vec![0u32; w * h]); for d in f { for (i, m) in blur(d, w, h, 21).into_iter().enumerate() { let v = d[i] as f32 - m; up[i] += (v > 10.0) as u32; dn[i] += (v < -10.0) as u32; } } let need = f.len() as f64 * 0.75;
    b.into_iter().map(|[x, y, bw, bh]| {
        let px = |v: f64, n: usize| round_i(v * n as f64).max(0) as usize; let (left, right) = ((x * w as f64) as usize, px(x + bw, w).min(w)); let rows = (y * h as f64) as usize..px(y + bh, h).min(h); let text: Vec<bool> = (0..w).map(|x| rows.clone().filter(|y| { let i = y * w + x; up[i] as f64 >= need || dn[i] as f64 >= need }).count() >= 2).collect();
        let (mut a, mut z) = (left, right); while let Some(i) = (a.saturating_sub(GROW)..a).find(|i| text[*i]) { a = i; } while let Some(i) = (z..(z + GROW).min(w)).rev().find(|i| text[*i]) { z = i + 1; }
        let x0 = if a < left { (a as f64 / w as f64 - PAD).max(0.0) } else { x }; let x1 = if z > right { (z as f64 / w as f64 + PAD).min(1.0) } else { x + bw }; [x0, y, x1 - x0, bh].map(|v| round_n(v, 4))
    }).collect()
}
/// Hộp logo của cả phim và của từng phần ba phim, gộp các hộp đè nhau: có phim đổi nhãn góc giữa chừng.
/// shortcut: nhãn hiện dưới khoảng 1/5 phim vẫn lọt, muốn bắt thì chia nhiều đoạn hơn
fn boxes(f: &[Vec<u8>], w: usize, h: usize, skip: Option<(f64, f64)>) -> Vec<Frac> {
    let mut out: Vec<Frac> = vec![];
    for g in std::iter::once(f).chain(f.chunks(f.len().div_ceil(3).max(1)).filter(|g| g.len() >= 8)) { for mut b in grow(corner_boxes(&still_edges(g, w, h), w, h, skip), g, w, h) {
        while let Some(i) = out.iter().position(|o| o[0] < b[0] + b[2] && b[0] < o[0] + o[2] && o[1] < b[1] + b[3] && b[1] < o[1] + o[3]) { let o = out.swap_remove(i); let (x, y) = (o[0].min(b[0]), o[1].min(b[1])); b = [x, y, (o[0] + o[2]).max(b[0] + b[2]) - x, (o[1] + o[3]).max(b[1] + b[3]) - y].map(|v| round_n(v, 4)); }
        out.push(b);
    } }
    out
}
/// Nhãn công bố nội dung AI/hư cấu là để báo cho người xem, không phải logo.
fn disclosure(t: &str) -> bool { regex::Regex::new(r"(?i)虚构|成年|请勿模仿|人工智能|AI\s*(?:生成|合成|制作|创作|辅助|演绎)").expect("INFALLIBLE: mẫu cố định").is_match(t) }

/// Logo cần che, theo tỉ lệ khung.
pub fn corners(v: &Path, c: &Config) -> R<Vec<Frac>> {
    log("->  Dò logo/watermark ở góc video..."); let (sw, sh) = media::dims(v); let total = media::duration(v); let h = (round_i(sh as f64 * W as f64 / sw.max(1) as f64 / 2.0) * 2).max(2) as usize; let f = sample(v, 36, W, h, total)?; if f.len() < 5 { log("⚠  Không đọc đủ khung hình để dò logo; bỏ qua bước che logo."); return Ok(vec![]); }
    let skip = (c.s("cover_mode") != "none").then(|| { let (a, b) = media::band(sh, c.f("cover_band_bottom_pct"), c.f("cover_band_height_pct")); (a as f64 / sh as f64, b as f64 / sh as f64) }); let mut b = boxes(&f, W, h, skip);
    if !b.is_empty() && !c.b("logo_remove_ai_label") {
        let f = sample(v, 6, sw as usize, sh as usize, total)?; let mut e = Engine::new()?; let mut keep = vec![];
        for b in b { // hộp theo pixel, không chạm mép khung
            let (fw, fh) = (sw as f64, sh as f64); let p = [round_i(b[0] * fw).max(1), round_i(b[1] * fh).max(1), round_i((b[0] + b[2]) * fw).min(sw - 2), round_i((b[1] + b[3]) * fh).min(sh - 2)].map(|x| x as usize); let mut t = String::new();
            if p[2] > p[0] && p[3] > p[1] { for d in &f { for r in e.all(&Img::gray(sw as usize, sh as usize, d).crop(p[0], p[1], p[2], p[3]))? { t += &r.1; } } } if disclosure(&t) { log("->  Giữ nguyên nhãn công bố nội dung AI/hư cấu ở góc video (không phải logo)."); } else { keep.push(b); }
        }
        b = keep;
    }
    if b.is_empty() { log("->  Không thấy logo/watermark cố định ở các góc."); } else { let p = |x: f64| format!("{:.0}%", x * 100.0); log(format!("->  Phát hiện {} logo/watermark cần che: {}", b.len(), b.iter().map(|b| format!("x={} y={} rộng={} cao={}", p(b[0]), p(b[1]), p(b[2]), p(b[3]))).collect::<Vec<_>>().join(", "))); } Ok(b)
}

/// Một lần thấy chữ: (số khung, chữ, [trái, trên, phải, dưới]).
pub type Seen = (usize, String, [usize; 4]);
/// (các lần thấy dòng chữ trôi, các chữ đứng yên): chữ trôi lặp lại ở nhiều khung và nhiều chỗ khác nhau.
fn moving_text(s: &[Seen], w: usize, h: usize) -> (Vec<Seen>, Vec<Seen>) {
    let spot = |s: &Seen| (s.2[0] as f64 / w as f64, (s.2[1] + s.2[3]) as f64 / 2.0 / h as f64); let (s, fixed): (Vec<&Seen>, Vec<&Seen>) = s.iter().partition(|a| { let p = spot(a); s.iter().filter(|b| { let q = spot(b); (p.0 - q.0).abs() < 0.02 && (p.1 - q.1).abs() < 0.02 }).count() < 3 }); let mut best: Vec<&Seen> = vec![];
    for a in &s {
        let ca: Vec<char> = a.1.chars().collect(); let mut g: Vec<&Seen> = vec![]; for b in &s { let cb: Vec<char> = b.1.chars().collect(); if 2.0 * matching(&ca, &cb) as f64 / (ca.len() + cb.len()) as f64 >= 0.7 && !g.iter().any(|x| x.0 == b.0) { g.push(b); } }
        let places: std::collections::HashSet<(usize, usize)> = g.iter().map(|s| ((s.2[0] + s.2[2]) * 4 / w, (s.2[1] + s.2[3]) * 4 / h)).collect(); if g.len() >= 4 && places.len() >= 3 && g.len() > best.len() { best = g; }
    }
    let own = |v: Vec<&Seen>| v.into_iter().cloned().collect(); (own(best), own(fixed))
}
/// (khung xám đã lấy mẫu, các lần thấy dòng chữ trôi, các chữ đứng yên).
pub fn find_moving(v: &Path) -> R<(Vec<Vec<u8>>, Vec<Seen>, Vec<Seen>)> {
    let (w, h) = media::dims(v); let (w, h) = (w as usize, h as usize); let f: Vec<(usize, Vec<u8>)> = sample(v, 24, w, h, media::duration(v))?.into_iter().enumerate().collect(); let n = ocr::workers().min(f.len().max(1)); let e = par(&vec![(); n], n, |_| Engine::new().map(std::sync::Mutex::new))?;
    let s = par(&f, n, |(i, d)| -> R<Vec<Seen>> { let e = e.iter().find_map(|e| e.try_lock().ok()); let mut e = e.ok_or("Bộ đọc chữ đang bận")?; Ok(e.all(&Img::gray(w, h, d))?.into_iter().map(|(b, t, _)| (*i, t.split_whitespace().collect::<String>(), b)).filter(|s| s.1.chars().count() >= 4).collect()) })?.concat();
    let (t, fixed) = moving_text(&s, w, h); if let Some(t) = t.first() { log(format!("->  Phát hiện chữ mờ trôi quanh khung hình: {}", t.1)); } Ok((f.into_iter().map(|f| f.1).collect(), t, fixed))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn logo_goc_phai() {
        let (w, h) = (480, 272); let f: Vec<Vec<u8>> = (0..10).map(|k| (0..w * h).map(|i| { let (x, y) = (i % w, i / w); if (400..440).contains(&x) && (20..36).contains(&y) { if x / 4 % 2 == 0 { 250 } else { 120 } } else { (100 + k * 3) as u8 } }).collect()).collect();
        let m = still_edges(&f, w, h); let b = corner_boxes(&m, w, h, None); assert_eq!(b.len(), 1, "{b:?}"); let b = b[0]; assert!(b[0] < 400.0 / 480.0 && b[0] + b[2] > 440.0 / 480.0 && b[1] < 20.0 / 272.0 && b[1] + b[3] > 36.0 / 272.0, "{b:?}"); assert!(corner_boxes(&m, w, h, Some((0.0, 0.2))).is_empty());
    }
    #[test] fn nhan_doi_giua_phim() {
        // nửa đầu nhãn dài 330..460, nửa sau nhãn ngắn 390..460: hộp phải trùm cả hai
        let (w, h) = (480, 272); let f: Vec<Vec<u8>> = (0..36).map(|k| (0..w * h).map(|i| { let (x, y) = (i % w, i / w); if (if k < 16 { 330 } else { 390 }..460).contains(&x) && (8..24).contains(&y) { if x / 4 % 2 == 0 { 250 } else { 120 } } else { (100 + k * 3 % 40) as u8 } }).collect()).collect();
        let b = boxes(&f, w, h, None); assert_eq!(b.len(), 1, "{b:?}"); assert!(b[0][0] < 330.0 / 480.0 && b[0][0] + b[0][2] > 460.0 / 480.0, "{b:?}");
    }
    #[test] fn mep_anh_doi_xung() { assert_eq!(blur(&[0, 3, 6, 9], 4, 1, 3), [2.0, 3.0, 6.0, 7.0]); }
    #[test] fn nhan_ai_va_chu_troi() {
        assert!(disclosure("本片由AI 生成") && disclosure("AI演绎仅供娱乐") && !disclosure("小明动画")); let s = |i: usize, x: usize, y: usize, t: &str| (i, t.to_string(), [x, y, x + 100, y + 20]);
        let go = [s(0, 100, 100, "某某频道"), s(1, 500, 300, "某某频道"), s(2, 900, 600, "某某颊道"), s(3, 1200, 200, "某某频道")]; assert_eq!(moving_text(&go, 1920, 1080).0.len(), 4); let stay: Vec<Seen> = (0..6).map(|i| s(i, 100, 100, "某某频道")).collect(); { let (a, b) = moving_text(&stay, 1920, 1080); assert_eq!((a.len(), b.len()), (0, 6)); };
    }
    /// Đo tay (LOGO_NHAN=1: tính cả nhãn AI): LOGO_VIDEO=<phim> cargo test --release -- --ignored logo_that --nocapture
    #[test] #[ignore] fn logo_that() {
        std::env::set_current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")).unwrap(); let v = std::env::var("LOGO_VIDEO").unwrap(); let t = std::time::Instant::now(); let mut c = Config::load(Path::new("config.json")); if std::env::var("LOGO_NHAN").is_ok() { c.set("logo_remove_ai_label", true); }
        println!("KQ {:?}", corners(Path::new(&v), &c).unwrap()); println!("KQ trôi {} {:.1}s", !find_moving(Path::new(&v)).unwrap().1.is_empty(), t.elapsed().as_secs_f64());
    }
}
