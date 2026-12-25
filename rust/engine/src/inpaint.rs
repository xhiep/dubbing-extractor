//! Xoá logo đứng yên và dòng chữ trôi bằng LaMa, chạy trên GPU (bản gốc: logo_inpaint.py, moving_logo.py).
//! Mỗi logo được vẽ lại trong một ô nhỏ rồi ghi thành miếng vá cạnh file xuất, nên đổi dải che sub không phải chạy lại AI.
use crate::{logo::{self, blur, Seen}, media::{self, Patch, Rect}, ocr::{self, On}, proc::*, voice::gpu_turn};
use ort::{session::Session, value::Tensor};
use std::collections::VecDeque;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{mpsc, Mutex};
use std::time::Instant;

const BATCH: usize = 16;
const TRACK_W: usize = 960; // cỡ khung khi bám theo chữ
const SURE: f32 = 0.65; // điểm khớp chắc chắn là dòng chữ
const WEAK: f32 = 0.3; // chấp nhận khi nằm đúng trên đường đi giữa hai điểm chắc chắn
type Buf = Vec<u8>;

/// Tốc độ khung dạng (tử, mẫu).
fn rate(v: &Path) -> R<(u64, u64)> { let j = media::probe(v, &["-select_streams", "v:0", "-show_entries", "stream=r_frame_rate"]); let (a, b) = j["streams"][0]["r_frame_rate"].as_str().and_then(|s| s.split_once('/')).ok_or("Không đọc được tốc độ khung")?; match (a.parse(), b.parse()) { (Ok(a), Ok(b)) if a > 0 && b > 0 => Ok((a, b)), _ => Err("Không đọc được tốc độ khung".into()) } }
fn stamp(v: &Path) -> R<String> { let m = v.metadata().map_err(|e| e.to_string())?; Ok(format!("{}, {}", m.len(), m.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or(0, |d| d.as_nanos()))) }
fn sha(s: String) -> String { sha1_smol::Sha1::from(s).digest().to_string()[..12].into() }
fn median(v: &mut [f32]) -> f32 { let n = v.len(); v.sort_by(f32::total_cmp); if n % 2 == 1 { v[n / 2] } else { (v[n / 2 - 1] + v[n / 2]) / 2.0 } }
fn even(x: f64) -> i64 { x.round_ties_even() as i64 }
/// Trung bình độ lệch giữa hai khung, chỉ tính nền ngoài mặt nạ.
fn drift(a: &[u8], b: &[u8], m: &[u8]) -> f64 { let (mut s, mut n) = (0u64, 0u64); for ((a, b), m) in a.chunks_exact(3).zip(b.chunks_exact(3)).zip(m) { if *m == 0 { s += (0..3).map(|c| a[c].abs_diff(b[c]) as u64).sum::<u64>(); n += 3; } } s as f64 / n.max(1) as f64 }
/// Nở mặt nạ 0/1 bằng hình elip `k`x`k` (k lẻ).
fn dilate(m: &[u8], w: usize, h: usize, k: usize) -> Buf {
    let r = (k / 2) as i64; let span: Vec<i64> = (-r..=r).map(|d| if r == 0 { 0 } else { even(r as f64 * (((r * r - d * d) as f64) / (r * r) as f64).sqrt()) }).collect(); let mut o = vec![0; w * h];
    for y in 0..h as i64 { for x in 0..w as i64 { if m[y as usize * w + x as usize] == 0 { continue; } for (d, s) in (-r..=r).zip(&span) { let v = y + d; if v < 0 || v >= h as i64 { continue; } o[v as usize * w + (x - s).max(0) as usize..=v as usize * w + (x + s).min(w as i64 - 1) as usize].fill(1); } } } o
}

/// LaMa cho một cỡ ô cố định; ảnh RGB 8-bit, mặt nạ 0/1.
struct Net { s: Session, w: usize, h: usize, n: usize }
impl Net {
    fn new(w: usize, h: usize) -> R<Net> { Ok(Net { s: ocr::session("lama.onnx", On::Gpu(&[("n", BATCH), ("h", h), ("w", w)]))?, w, h, n: BATCH }) }
    fn paint(&mut self, img: &[&[u8]], mask: &[&[u8]]) -> R<Vec<Buf>> {
        let (w, h, n) = (self.w, self.h, self.n); let a = w * h; let mut out = vec![];
        for (img, mask) in img.chunks(n).zip(mask.chunks(n)) {
            // lượt cuối thiếu ảnh thì để trống phần dư: cỡ không đổi nên GPU khỏi dựng lại model
            let (mut x, mut m) = (vec![0f32; n * a * 3], vec![0f32; n * a]);
            for (i, (p, q)) in img.iter().zip(mask).enumerate() { for j in 0..a { for c in 0..3 { x[(i * 3 + c) * a + j] = p[j * 3 + c] as f32 / 255.0; } m[i * a + j] = q[j] as f32; } }
            let e = |e: ort::Error| format!("LaMa lỗi: {e}"); let o = self.s.run(ort::inputs!["image" => Tensor::from_array(([n, 3, h, w], x)).map_err(e)?, "mask" => Tensor::from_array(([n, 1, h, w], m)).map_err(e)?]).map_err(e)?; let (_, v) = o[0].try_extract_tensor::<f32>().map_err(e)?;
            out.extend((0..img.len()).map(|i| (0..a * 3).map(|k| (v[(i * 3 + k % 3) * a + k / 3].clamp(0.0, 1.0) * 255.0).round_ties_even() as u8).collect()));
        }
        Ok(out)
    }
    /// Vẽ lại vùng logo. Nền gần như không đổi so với khung vừa vẽ thì dùng lại: vừa nhanh vừa đỡ nhấp nháy.
    fn repaint(&mut self, f: &[Buf], mask: &[u8], last: &mut Option<(Buf, Buf)>) -> R<Vec<Buf>> {
        let (mut todo, mut src): (Vec<usize>, Vec<Option<usize>>) = (vec![], vec![]);
        for (i, x) in f.iter().enumerate() { let near = todo.last().map(|t| &f[*t]).or(last.as_ref().map(|l| &l.0)); if !near.is_some_and(|n| drift(x, n, mask) < 0.5) { todo.push(i); } src.push(todo.len().checked_sub(1)); }
        let new = self.paint(&todo.iter().map(|i| f[*i].as_slice()).collect::<Vec<_>>(), &vec![mask; todo.len()])?;
        let r = f.iter().zip(&src).map(|(x, s)| { let mut x = x.clone(); if let Some(p) = s.map(|s| &new[s]).or(last.as_ref().map(|l| &l.1)) { for (i, m) in mask.iter().enumerate() { if *m > 0 { x[i * 3..i * 3 + 3].copy_from_slice(&p[i * 3..i * 3 + 3]); } } } x }).collect();
        if let (Some(i), Some(p)) = (todo.last(), new.into_iter().last()) { *last = Some((f[*i].clone(), p)); } Ok(r)
    }
}

struct Pace { what: &'static str, total: usize, done: usize, told: usize, t: Instant }
impl Pace {
    fn new(what: &'static str, total: usize) -> Pace { Pace { what, total: total.max(1), done: 0, told: 0, t: Instant::now() } }
    fn add(&mut self, n: usize) { self.done += n; let p = (self.done * 100 / self.total).min(99); if p >= self.told + 5 { self.told = p; let left = self.t.elapsed().as_secs_f64() * self.total.saturating_sub(self.done) as f64 / self.done.max(1) as f64; log(format!("  {}: {p}% (còn khoảng {} phút)", self.what, (left / 60.0).round().max(1.0))); } }
    fn end(&self) -> R<()> { if self.done * 100 < self.total * 95 { Err(format!("miếng vá không đủ khung ({}/{})", self.done, self.total)) } else { Ok(()) } }
}
/// Dồn khung thành nhóm `n` cho bên nhận; bên nhận nghỉ thì ngừng đọc.
fn send(c: Command, size: usize, n: usize, tx: mpsc::SyncSender<Vec<Buf>>) -> R<()> { let mut b = vec![]; frames(c, size, |f| { b.push(f); b.len() < n || tx.send(std::mem::take(&mut b)).is_ok() })?; if !b.is_empty() { let _ = tx.send(b); } Ok(()) }

/// Ô (x, y, rộng, cao) quanh logo: nằm trong khung, vị trí chẵn, cạnh chia hết cho 8 (LaMa cần).
fn crop_around(b: Rect, w: i64, h: i64) -> [usize; 4] {
    let axis = |s: i64, n: i64, lim: i64| { let lo = (s - 64).max(0); let len = (lim / 8 * 8).min(((s + n + 64).min(lim) - lo + 7) / 8 * 8); (lo.min(lim - len) / 2 * 2, len) }; let ((x, w), (y, h)) = (axis(b.0, b.2, w), axis(b.1, b.3, h)); [x, y, w, h].map(|v| v as usize)
}
/// Mặt nạ 0/1 các nét chữ của logo, theo ô `crop`, từ nhiều khung xám rải đều cả phim.
fn logo_mask(g: &[Buf], w: usize, h: usize, b: Rect, [cx, cy, cw, ch]: [usize; 4]) -> Buf {
    let k = (w as f64 / 1080.0).max(0.5); let size = (30.0 * k) as usize * 2 + 1; let (bx, by, bw, bh) = (b.0 as usize, b.1 as usize, b.2 as usize, b.3 as usize); let inside = |i: usize| { let (x, y) = (i % cw + cx, i / cw + cy); x >= bx && x < bx + bw && y >= by && y < by + bh };
    let diff: Vec<Vec<f32>> = std::thread::scope(|s| g.iter().map(|f| s.spawn(move || { let m = blur(f, w, h, size); (0..cw * ch).map(|i| { let j = (i / cw + cy) * w + i % cw + cx; f[j] as f32 - m[j] }).collect() })).collect::<Vec<_>>().into_iter().filter_map(|t| t.join().ok()).collect());
    // xét cả phim và từng phần ba: nhãn đổi giữa phim thì mỗi nhãn chỉ rõ trong đoạn của nó
    let strong = |d: &[Vec<f32>], i: usize| median(&mut d.iter().map(|d| d[i]).collect::<Vec<_>>()).abs() > 14.0; let hot: Buf = (0..cw * ch).map(|i| (inside(i) && (strong(&diff, i) || diff.chunks(diff.len().div_ceil(3)).filter(|d| d.len() >= 8).any(|d| strong(d, i)))) as u8).collect(); let m = dilate(&hot, cw, ch, (6.0 * k) as usize * 2 + 1);
    // không tách được nét chữ (logo quá mờ): vẽ lại cả hộp
    let on = (0..cw * ch).filter(|i| inside(*i) && m[*i] > 0).count(); if on as f64 >= 0.05 * (bw * bh) as f64 { m } else { (0..cw * ch).map(|i| inside(i) as u8).collect() }
}
/// Ghi khung đã vẽ; cảnh ít chuyển động thì vùng vẽ lại lấy trung vị 5 khung liền nhau cho hết nhấp nháy.
fn write_smooth(rx: mpsc::Receiver<(Vec<Buf>, Vec<Buf>)>, mask: &[u8], o: &mut impl Write) -> std::io::Result<()> {
    let on: Vec<usize> = mask.iter().enumerate().filter(|m| *m.1 > 0).flat_map(|(i, _)| i * 3..i * 3 + 3).collect(); let mut q: VecDeque<(Buf, Buf, f64)> = VecDeque::new(); let (mut n, mut out) = (0, 0);
    for (a, b) in rx { for (raw, new) in a.into_iter().zip(b) {
        let d = q.back().map_or(0.0, |p| drift(&raw, &p.0, mask)); q.push_back((raw, new, d)); n += 1;
        if n <= 2 { o.write_all(&q[n - 1].1)?; out += 1; }
        if q.len() == 5 { let mut f = q[2].1.clone(); if q.iter().skip(1).all(|x| x.2 < 4.0) { for i in &on { let mut v = [0, 1, 2, 3, 4].map(|k| q[k].1[*i]); v.sort_unstable(); f[*i] = v[2]; } } o.write_all(&f)?; out += 1; q.pop_front(); }
    } }
    let skip = q.len() - (n - out); for x in q.iter().skip(skip) { o.write_all(&x.1)?; } Ok(())
}
fn still(net: &mut Net, v: &Path, [x, y, w, h]: [usize; 4], mask: &[u8], (a, b): (u64, u64), dst: &Path, total: f64) -> R<()> {
    // cùng một ma trận màu cho cả hai chiều, nếu không miếng vá sẽ lệch màu so với hình
    let mut r = ffmpeg(); r.args(["-v", "error"]).arg("-i").arg(v).args(["-an", "-vf", &format!("fps={a}/{b}:start_time=0,crop={w}:{h}:{x}:{y},scale=in_color_matrix=bt709:in_range=tv,format=rgb24"), "-f", "rawvideo", "-"]);
    let mut o = ffmpeg(); o.args(["-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", &format!("{w}x{h}"), "-r", &format!("{a}/{b}"), "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "10"]).arg(dst);
    let mut p = Pace::new("Xoá logo AI", (total * a as f64 / b as f64) as usize); let mut last = None;
    std::thread::scope(|s| {
        let ((tx, rx), (to, ro)) = (mpsc::sync_channel(1), mpsc::sync_channel(1)); let read = s.spawn(move || send(r, w * h * 3, 128, tx)); let save = s.spawn(move || feed(o, |o| write_smooth(ro, mask, o)));
        let go = || -> R<()> { for f in rx { let n = f.len(); let c = net.repaint(&f, mask, &mut last)?; if to.send((f, c)).is_err() { break; } p.add(n); } Ok(()) }; let g = go(); drop(to);
        let (a, b) = (read.join(), save.join()); g?; a.map_err(|_| "Đọc hình lỗi")??; b.map_err(|_| "Ghi miếng vá lỗi")??; p.end()
    })
}
fn keep(part: PathBuf, dst: &Path, r: R<()>) -> R<()> { let r = r.and_then(|_| std::fs::rename(&part, dst).map_err(|e| format!("Không ghi được {}: {e}", dst.display()))); let _ = std::fs::remove_file(&part); r }
/// Miếng vá đã xoá logo cho từng hộp pixel; dùng lại bản cũ nếu video và hộp không đổi.
fn logos(v: &Path, boxes: &[Rect], dir: &Path) -> R<Vec<Patch>> {
    let ((w, h), fps, st) = (media::dims(v), rate(v)?, stamp(v)?); let (mut out, mut todo) = (vec![], vec![]);
    for b in boxes { let c = crop_around(*b, w, h); let p = dir.join(format!("logo_ai_{}.mp4", sha(format!("[2, {st}, [{}, {}, {}, {}]]", b.0, b.1, b.2, b.3)))); if !p.exists() { todo.push((*b, c, p.clone())); } out.push(Patch { path: p, x: c[0] as i64, y: c[1] as i64, half: 0.5 * fps.1 as f64 / fps.0 as f64 }); }
    if todo.is_empty() { log("->  Dùng lại phần xoá logo AI đã làm (video và logo không đổi)."); return Ok(out); }
    let total = media::duration(v); log(format!("->  Xoá {} logo bằng AI (LaMa, phim dài mất khá lâu)...", todo.len())); let g = logo::sample(v, 40, w as usize, h as usize, total)?; if g.len() < 5 { return Err("không đọc đủ khung hình để tách nét logo".into()); }
    let masks: Vec<Buf> = todo.iter().map(|t| logo_mask(&g, w as usize, h as usize, t.0, t.1)).collect(); drop(g); let _turn = gpu_turn("xoá logo", ((total / 80.0) as usize).max(1));
    for ((_, c, p), m) in todo.iter().zip(&masks) { let part = p.with_extension("part.mp4"); let r = Net::new(c[2], c[3]).and_then(|mut n| still(&mut n, v, *c, m, fps, &part, total)); keep(part, p, r)?; } log("✓  Đã xoá logo bằng AI."); Ok(out)
}

// ---- dòng chữ trôi quanh khung ----
/// Chữ nổi khỏi nền: khung trừ bản làm mờ, chặn trong [-8, 40].
fn detail(f: &[u8], w: usize, h: usize) -> Vec<f32> { blur(f, w, h, 15).iter().zip(f).map(|(m, v)| (*v as f32 - m).clamp(-8.0, 40.0)).collect() }
/// Thu nhỏ bằng trung bình theo diện tích.
fn shrink(f: &[u8], w: usize, h: usize, ow: usize, oh: usize) -> Buf {
    let axis = |n: usize, m: usize| (0..n).map(|i| { let (a, b) = (i as f64 * m as f64 / n as f64, (i + 1) as f64 * m as f64 / n as f64); (a as usize..(b.ceil() as usize).min(m)).map(|k| (k, ((k + 1) as f64).min(b) - (k as f64).max(a))).filter(|x| x.1 > 1e-6).collect::<Vec<_>>() }).collect::<Vec<_>>(); let (xs, ys) = (axis(ow, w), axis(oh, h));
    ys.iter().flat_map(|r| xs.iter().map(move |c| { let (mut s, mut n) = (0.0, 0.0); for (y, p) in r { for (x, q) in c { s += f[y * w + x] as f64 * p * q; n += p * q; } } (s / n + 0.5) as u8 })).collect()
}
struct Tpl { d: Vec<f32>, w: usize, h: usize }
impl Tpl {
    /// Mẫu trừ trung bình và tổng bình phương của nó.
    fn flat(&self) -> (Vec<f32>, f64) { let m = (self.d.iter().map(|x| *x as f64).sum::<f64>() / self.d.len() as f64) as f32; let z: Vec<f32> = self.d.iter().map(|x| x - m).collect(); let t = z.iter().map(|x| (*x as f64).powi(2)).sum(); (z, t) }
    /// Chuẩn hoá tích chập `o` theo độ tương phản của khung ở từng vị trí.
    fn norm(&self, f: &[f32], w: usize, h: usize, tt: f64, o: &mut [f32]) {
        let mut sums = vec![[0f64; 2]; (w + 1) * (h + 1)]; for y in 0..h { let mut r = [0f64; 2]; for x in 0..w { let v = f[y * w + x] as f64; r[0] += v; r[1] += v * v; let up = sums[y * (w + 1) + x + 1]; sums[(y + 1) * (w + 1) + x + 1] = [up[0] + r[0], up[1] + r[1]]; } } let n = self.d.len() as f64;
        for (i, a) in o.iter_mut().enumerate() { let (y, x) = (i / (w - self.w + 1), i % (w - self.w + 1)); let at = |c: usize| { let s = |y: usize, x: usize| sums[y * (w + 1) + x][c]; s(y + self.h, x + self.w) - s(y, x + self.w) - s(y + self.h, x) + s(y, x) }; let den = ((at(1) - at(0).powi(2) / n).max(0.0) * tt).sqrt(); let v = *a as f64; *a = if v.abs() < den { (v / den) as f32 } else if v.abs() < den * 1.125 { v.signum() as f32 } else { 0.0 }; }
    }
}
/// Tương quan chuẩn hoá (-1..1) của mẫu ở mọi vị trí; cỡ kết quả (w - tw + 1) x (h - th + 1). Tính thẳng, cho vùng nhỏ.
fn correlate(f: &[f32], w: usize, h: usize, t: &Tpl) -> Vec<f32> {
    let (z, tt) = t.flat(); let (ow, oh) = (w - t.w + 1, h - t.h + 1); let mut o = vec![0f32; ow * oh];
    for y in 0..oh { let row = &mut o[y * ow..(y + 1) * ow]; for v in 0..t.h { for u in 0..t.w { let k = z[v * t.w + u]; for (a, b) in row.iter_mut().zip(&f[(y + v) * w + u..]) { *a += k * b; } } } } t.norm(f, w, h, tt, &mut o); o
}
type Cx = rustfft::num_complex::Complex<f32>;
/// Như `correlate` cho cả khung, qua FFT: nhanh hơn hàng chục lần với mẫu rộng.
struct Fast<'a> { t: &'a Tpl, w: usize, h: usize, tt: f64, spec: Vec<Cx>, plan: [std::sync::Arc<dyn rustfft::Fft<f32>>; 4] }
impl Fast<'_> {
    fn new(t: &Tpl, w: usize, h: usize) -> Fast<'_> {
        let mut p = rustfft::FftPlanner::new(); let (z, tt) = t.flat(); let mut s = vec![Cx::default(); w * h]; for (i, v) in z.iter().enumerate() { s[i / t.w * w + i % t.w].re = *v; }
        let mut me = Fast { t, w, h, tt, spec: vec![], plan: [p.plan_fft_forward(w), p.plan_fft_forward(h), p.plan_fft_inverse(h), p.plan_fft_inverse(w)] }; me.spec = me.go(s, 0, w, h); for v in &mut me.spec { *v = v.conj() / (w * h) as f32; } me
    }
    /// Biến đổi theo hàng, xoay, rồi theo cột: vào w x h, ra h x w.
    fn go(&self, mut d: Vec<Cx>, k: usize, w: usize, h: usize) -> Vec<Cx> { self.plan[k].process(&mut d); let mut o = vec![Cx::default(); w * h]; for y in 0..h { for x in 0..w { o[x * h + y] = d[y * w + x]; } } self.plan[k + 1].process(&mut o); o }
    fn correlate(&self, f: &[f32]) -> Vec<f32> {
        let mut s = self.go(f.iter().map(|v| Cx::new(*v, 0.0)).collect(), 0, self.w, self.h); for (a, b) in s.iter_mut().zip(&self.spec) { *a *= b; } let s = self.go(s, 2, self.h, self.w);
        let ow = self.w - self.t.w + 1; let mut o: Vec<f32> = (0..self.h - self.t.h + 1).flat_map(|y| s[y * self.w..y * self.w + ow].iter().map(|c| c.re)).collect(); self.t.norm(f, self.w, self.h, self.tt, &mut o); o
    }
}
/// (điểm, x, y) cao nhất.
fn peak(r: &[f32], w: usize) -> (f32, usize, usize) { let i = (0..r.len()).fold(0, |b, i| if r[i] > r[b] { i } else { b }); (r[i], i % w, i / w) }
fn cut(f: &[f32], w: usize, x: usize, y: usize, cw: usize, ch: usize) -> Vec<f32> { (y..y + ch).flat_map(|y| f[y * w + x..y * w + x + cw].iter().copied()).collect() }
/// Khớp mẫu trong vùng lệch tối đa `pad` điểm quanh (x, y).
fn around(f: &[f32], w: usize, h: usize, t: &Tpl, x: usize, y: usize, pad: usize) -> Option<(f32, usize, usize)> { let (x0, y0) = (x.saturating_sub(pad), y.saturating_sub(pad)); let (cw, ch) = ((x + t.w + pad).min(w).checked_sub(x0)?, (y + t.h + pad).min(h).checked_sub(y0)?); if cw < t.w || ch < t.h { return None; } let (s, a, b) = peak(&correlate(&cut(f, w, x0, y0, cw, ch), cw, ch, t), cw - t.w + 1); Some((s, x0 + a, y0 + b)) }
/// Hình dòng chữ đã tách nền ở cỡ khung bám: trung vị các lần thấy sau khi căn thẳng hàng.
fn template(frames: &[Buf], s: &[Seen], w: usize, h: usize) -> R<Tpl> {
    let k = TRACK_W as f64 / w as f64; let (sw, sh) = (TRACK_W, even(h as f64 * k) as usize); let mid = |i: usize| median(&mut s.iter().map(|s| (s.2[i + 2] - s.2[i]) as f32).collect::<Vec<_>>()) as f64; let (tw, th) = ((mid(0) * k) as usize + 4, (mid(1) * k) as usize + 4); if tw >= sw || th >= sh { return Err("dòng chữ trôi lớn bất thường".into()); }
    let small: Vec<Vec<f32>> = s.iter().map(|s| detail(&shrink(&frames[s.0], w, h, sw, sh), sw, sh)).collect(); let mut at: Vec<(usize, usize)> = s.iter().map(|s| (((s.2[0] as f64 * k) as usize).saturating_sub(2).min(sw - tw), ((s.2[1] as f64 * k) as usize).saturating_sub(2).min(sh - th))).collect();
    let m = s.len() / 2; let mut t = Tpl { d: cut(&small[m], sw, at[m].0, at[m].1, tw, th), w: tw, h: th };
    // khung OCR lệch vài pixel mỗi lần: căn theo mẫu rồi lấy lại trung vị
    for _ in 0..3 { for (f, p) in small.iter().zip(&mut at) { if let Some((_, x, y)) = around(f, sw, sh, &t, p.0, p.1, 10) { *p = (x, y); } } let v: Vec<Vec<f32>> = small.iter().zip(&at).map(|(f, p)| cut(f, sw, p.0, p.1, tw, th)).collect(); t.d = (0..tw * th).map(|i| median(&mut v.iter().map(|v| v[i]).collect::<Vec<_>>())).collect(); } Ok(t)
}
type Spot = Option<(f64, f64)>;
fn apart(a: (f64, f64), b: (f64, f64)) -> f64 { (a.0 - b.0).abs().max((a.1 - b.1).abs()) }
/// Chuỗi điểm chắc chắn liền mạch dài nhất. Chữ trôi chậm nên một cụm khớp nhầm ở chỗ khác không đủ dài để bù hai lần nhảy;
/// chữ thật sự đổi chỗ thì ở lại lâu nên vẫn được nhận.
fn sure(best: &[(f32, usize, usize)], step: f64) -> Vec<Spot> {
    let jump = 2.0 / step; let s: Vec<(usize, (f64, f64))> = best.iter().enumerate().filter(|b| b.1.0 >= SURE).map(|(i, b)| (i, (b.1 as f64, b.2 as f64))).collect();
    // tốc độ của chính dòng chữ (điểm/giây), nới 8 lần
    let mut v: Vec<f32> = s.windows(2).map(|w| (apart(w[0].1, w[1].1) / ((w[1].0 - w[0].0) as f64 * step)) as f32).collect(); let fast = if v.is_empty() { 200.0 } else { (median(&mut v) as f64 * 8.0).clamp(20.0, 200.0) };
    let (mut sum, mut from, mut top) = (vec![1.0; s.len()], vec![None; s.len()], 0);
    for i in 0..s.len() {
        for j in (i.saturating_sub(60)..i).chain((i > 60).then_some(top)) { let v = sum[j] + 1.0 - if apart(s[i].1, s[j].1) > fast * (s[i].0 - s[j].0) as f64 * step + 6.0 { jump } else { 0.0 }; if v > sum[i] { sum[i] = v; from[i] = Some(j); } }
        if sum[i] > sum[top] { top = i; }
    }
    let mut p = vec![None; best.len()]; let mut at = (!s.is_empty()).then_some(top); while let Some(i) = at { p[s[i].0] = Some(s[i].1); at = from[i]; } p
}
/// Chỗ đoán cho các mốc nằm giữa hai điểm chắc chắn cách nhau không quá 12 giây, hoặc 90 giây nếu chữ gần như đứng yên.
fn guesses(p: &[Spot], step: f64) -> Vec<Spot> {
    let mut g = vec![None; p.len()]; let s: Vec<(usize, (f64, f64))> = p.iter().enumerate().filter_map(|(i, x)| Some((i, (*x)?))).collect();
    for w in s.windows(2) { let ((a, p), (b, q)) = (w[0], w[1]); let gap = (b - a) as f64 * step; if gap > 12.0 && (gap > 90.0 || (p.0 - q.0).hypot(p.1 - q.1) > 60.0) { continue; } for (i, g) in g.iter_mut().enumerate().take(b).skip(a + 1) { let k = (i - a) as f64 / (b - a) as f64; *g = Some((p.0 + (q.0 - p.0) * k, p.1 + (q.1 - p.1) * k)); } } g
}
/// Mất dấu hẳn thì vẫn đi tiếp theo hướng cũ 4 giây (chữ lẫn vào logo hay nền sáng).
fn coast(p: &mut [Spot], step: f64) {
    let s: Vec<(usize, (f64, f64))> = p.iter().enumerate().filter_map(|(i, x)| Some((i, (*x)?))).collect(); if s.len() < 2 { return; } let (b, q) = s[s.len() - 1]; let (a, o) = s[(s.len() - 1).saturating_sub(even(2.0 / step) as usize)]; if a == b { return; } let n = (b - a) as f64; let v = ((q.0 - o.0) / n, (q.1 - o.1) / n);
    let end = p.len().min(b + 1 + even(4.0 / step) as usize); for (i, x) in p.iter_mut().enumerate().take(end).skip(b + 1) { let k = (i - b) as f64; *x = Some((q.0 + v.0 * k, q.1 + v.1 * k)); }
}
/// Đường đi của dòng chữ ở cỡ khung bám; `fixed`: góc các chữ đứng yên (logo cùng tên) không được nhận nhầm.
fn track(v: &Path, t: &Tpl, h: usize, fixed: &[(usize, usize)], (a, b): (u64, u64), every: usize) -> R<Vec<Spot>> {
    let w = TRACK_W; let step = every as f64 * b as f64 / a as f64;
    // cùng dãy khung với lúc vẽ rồi mới bỏ bớt: lấy thẳng 4 khung/giây thì mặt nạ chạy trước chữ
    let scan = |f: &(dyn Fn(usize, &[u8]) -> Option<(f32, usize, usize)> + Sync)| -> R<Vec<Option<(f32, usize, usize)>>> {
        let mut c = ffmpeg(); c.args(["-v", "error"]).arg("-i").arg(v).args(["-an", "-vf", &format!("fps={a}/{b}:start_time=0,select='not(mod(n,{every}))',scale={w}:{h},format=gray"), "-fps_mode", "passthrough", "-f", "rawvideo", "-"]);
        let n = ocr::workers(); let (tx, rx) = mpsc::sync_channel::<(usize, Buf)>(n * 2); let (rx, got) = (Mutex::new(rx), Mutex::new(vec![])); let mut i = 0;
        std::thread::scope(|s| { for _ in 0..n { s.spawn(|| loop { let Ok((i, d)) = ({ let r = rx.lock().unwrap(); r.recv() }) else { return }; let r = f(i, &d); got.lock().unwrap().push((i, r)); }); } let r = frames(c, w * h, |d| { i += 1; tx.send((i - 1, d)).is_ok() }); drop(tx); r })?;
        let mut g = got.into_inner().unwrap(); g.sort_by_key(|x| x.0); Ok(g.into_iter().map(|x| x.1).collect())
    };
    let ow = w - t.w + 1; let fast = Fast::new(t, w, h);
    let best: Vec<(f32, usize, usize)> = scan(&|_, d| { let mut r = fast.correlate(&detail(d, w, h)); for (x, y) in fixed { for y in y.saturating_sub(10)..(y + 11).min(h - t.h + 1) { for x in x.saturating_sub(30)..(x + 31).min(ow) { r[y * ow + x] = 0.0; } } } Some(peak(&r, ow)) })?.into_iter().map(|x| x.unwrap_or_default()).collect();
    let mut p = sure(&best, step); let g = guesses(&p, step); let weak = |i: usize| best.get(i).is_some_and(|b| b.0 < SURE); let look = |i: usize| g.get(i).copied().flatten().filter(|_| weak(i));
    let near = if (0..g.len()).any(|i| look(i).is_some()) { scan(&|i, d| { let q = look(i)?; around(&detail(d, w, h), w, h, t, q.0.max(0.0) as usize, q.1.max(0.0) as usize, 8) })? } else { vec![] };
    for (i, q) in g.iter().enumerate() { if q.is_some() { p[i] = near.get(i).copied().flatten().filter(|n| n.0 >= WEAK).map(|n| (n.1 as f64, n.2 as f64)).or(*q); } }
    coast(&mut p, step); Ok(p.into_iter().map(|x| x.map(|(x, y)| (x.clamp(0.0, (w - t.w) as f64), y.clamp(0.0, (h - t.h) as f64)))).collect())
}
/// Mặt nạ nét chữ ở cỡ khung thật, nới rộng để bù sai số vài pixel khi bám. Trả (mặt nạ, rộng, cao, viền thêm mỗi bên).
fn strokes(t: &Tpl, k: f64) -> (Buf, usize, usize, usize) {
    let lim = (t.d.iter().copied().fold(f32::MIN, f32::max) * 0.2).max(2.0); let (w, h, g) = (even(t.w as f64 / k) as usize, even(t.h as f64 / k) as usize, even(5.0 / k / 2.0) as usize * 2 + 1); let (ow, oh) = (w + 2 * g, h + 2 * g); let mut m = vec![0; ow * oh];
    for y in 0..h { for x in 0..w { m[(y + g) * ow + x + g] = (t.d[(y * t.h / h) * t.w + x * t.w / w] > lim) as u8; } } (dilate(&m, ow, oh, g), ow, oh, g)
}

// Đổi màu I420 <-> RGB (BT.601, số nguyên). Cùng một công thức cho hai chiều nên chỗ dán không lệch màu.
fn rgb(y: &[u8], u: &[u8], v: &[u8], w: usize) -> Buf {
    let s = |x: i32| ((x + (1 << 19)) >> 20).clamp(0, 255) as u8; (0..y.len()).flat_map(|i| { let j = i / w / 2 * (w / 2) + i % w / 2; let (l, u, v) = ((y[i] as i32 - 16).max(0) * 1220542, u[j] as i32 - 128, v[j] as i32 - 128); [s(l + 1673527 * v), s(l - 852492 * v - 409993 * u), s(l + 2116026 * u)] }).collect()
}
/// (Y, U, V) của một điểm.
fn yuv(p: &[u8]) -> [u8; 3] { let (r, g, b) = (p[0] as i32, p[1] as i32, p[2] as i32); let f = |a: i32, b: i32| ((a + b + (1 << 19)) >> 20).clamp(0, 255) as u8; [f(269484 * r + 528482 * g + 102760 * b, 16 << 20), f(-155188 * r - 305135 * g + 460324 * b, 128 << 20), f(460324 * r - 385875 * g - 74448 * b, 128 << 20)] }

struct Job { at: Option<(usize, usize)>, img: Buf, mask: Buf }
/// Lớp phủ cả khung, trong suốt ngoài nét chữ: vị trí nằm sẵn trong từng khung nên không thể dán lệch.
fn overlay(v: &Path, path: &[Spot], (mask, mw, mh, g): &(Buf, usize, usize, usize), k: f64, (w, h): (usize, usize), (a, b): (u64, u64), every: usize, dst: &Path, total: f64, under: &[Patch]) -> R<()> {
    let (mw, mh) = (*mw, *mh); let win = |m: usize, lim: usize| (lim / 8 * 8).min((m + 96 + 7) / 8 * 8); let (ww, wh) = (win(mw, w), win(mh, h)); let mut net = Net::new(ww, wh)?; let size = w * h * 3 / 2;
    let seen: Vec<(f64, (f64, f64))> = path.iter().enumerate().filter_map(|(i, p)| Some(((i * every) as f64, (*p)?))).collect();
    let locate = |i: usize| -> Spot { path[(even(i as f64 / every as f64) as usize).min(path.len() - 1)]?; let x = i as f64; let j = seen.partition_point(|s| s.0 <= x); let (p, q) = (seen[j.saturating_sub(1)], seen[j.min(seen.len() - 1)]); let t = if q.0 > p.0 { ((x - p.0) / (q.0 - p.0)).clamp(0.0, 1.0) } else { 0.0 }; Some(((p.1.0 + (q.1.0 - p.1.0) * t) / k, (p.1.1 + (q.1.1 - p.1.1) * t) / k)) };
    // vẽ trên hình đã xoá logo đứng yên: chữ trôi ngang qua logo thì AI không vẽ lại nét logo
    // shortcut: lúc hai dòng chữ đè nhau vẫn còn vệt mờ vài giây, gộp hai mặt nạ vẽ một lần nếu thấy khó chịu
    let (mut f, mut cur) = (String::new(), "[0:v]".to_string()); for (i, p) in under.iter().enumerate() { let n = i + 1; f += &format!("[{n}:v]setpts=PTS-{:.6}/TB[p{n}];{cur}[p{n}]overlay={}:{}[c{n}];", p.half, p.x, p.y); cur = format!("[c{n}]"); }
    let mut r = ffmpeg(); r.args(["-v", "error"]).arg("-i").arg(v); for p in under { r.arg("-i").arg(&p.path); } r.args(["-filter_complex", &format!("{f}{cur}fps={a}/{b}:start_time=0,format=yuv420p[out]"), "-map", "[out]", "-f", "rawvideo", "-"]);
    let mut o = ffmpeg(); o.args(["-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuva420p", "-s", &format!("{w}x{h}"), "-r", &format!("{a}/{b}"), "-i", "-", "-c:v", "ffv1", "-level", "3", "-slices", "16", "-threads", "0"]).arg(dst);
    let crop = |d: &[u8], i: usize| -> Job {
        let Some((lx, ly)) = locate(i) else { return Job { at: None, img: vec![], mask: vec![] } }; let mid = |l: f64, m: usize, n: usize, lim: usize| { let c = l + (m - 2 * g) as f64 / 2.0; ((even(c - n as f64 / 2.0).max(0) as usize).min(lim - n) / 2 * 2, even(c - m as f64 / 2.0)) }; let ((x, mx), (y, my)) = (mid(lx, mw, ww, w), mid(ly, mh, wh, h));
        let part = |o: usize, w: usize, x: usize, y: usize, n: usize, m: usize| (y..y + m).flat_map(|y| d[o + y * w + x..][..n].iter().copied()).collect::<Buf>(); let q = w * h / 4; let c = |k: usize| part(w * h + k * q, w / 2, x / 2, y / 2, ww / 2, wh / 2); let img = rgb(&part(0, w, x, y, ww, wh), &c(0), &c(1), ww);
        let mask = (0..ww * wh).map(|j| { let (u, v) = ((j % ww + x) as i64 - mx, (j / ww + y) as i64 - my); if u >= 0 && v >= 0 && (u as usize) < mw && (v as usize) < mh { mask[v as usize * mw + u as usize] } else { 0 } }).collect(); Job { at: Some((x, y)), img, mask }
    };
    let lay = |j: &Job, new: Option<&Buf>, c: &mut Buf| { c.fill(0); c[w * h..size].fill(128); let (Some((x, y)), Some(p)) = (j.at, new) else { return }; for i in 0..ww * wh { let (u, v) = (i % ww, i / ww); let q = yuv(&p[i * 3..]); let to = (y + v) * w + x + u; if j.mask[i] > 0 { c[to] = q[0]; c[size + to] = 255; } if u % 2 == 0 && v % 2 == 0 { let t = w * h + (y + v) / 2 * (w / 2) + (x + u) / 2; c[t] = q[1]; c[t + w * h / 4] = q[2]; } } };
    let mut p = Pace::new("Xoá chữ trôi bằng AI", (total * a as f64 / b as f64) as usize);
    std::thread::scope(|s| {
        let ((tx, rx), (to, ro)) = (mpsc::sync_channel::<Vec<Job>>(1), mpsc::sync_channel::<(Vec<Job>, Vec<Buf>)>(1)); let (crop, lay) = (&crop, &lay);
        let read = s.spawn(move || { let (mut b, mut n) = (vec![], 0); frames(r, size, |d| { b.push(crop(&d, n)); n += 1; b.len() < BATCH * 2 || tx.send(std::mem::take(&mut b)).is_ok() })?; if !b.is_empty() { let _ = tx.send(b); } Ok::<_, String>(()) });
        let save = s.spawn(move || feed(o, |o| { let mut c = vec![0; w * h * 5 / 2]; for (jobs, new) in ro { let mut new = new.iter(); for j in &jobs { let n = j.at.and_then(|_| new.next()); lay(j, n, &mut c); o.write_all(&c)?; } } Ok(()) }));
        let go = || -> R<()> { for f in rx { let n = f.len(); let on: Vec<&Job> = f.iter().filter(|j| j.at.is_some()).collect(); let c = net.paint(&on.iter().map(|j| j.img.as_slice()).collect::<Vec<_>>(), &on.iter().map(|j| j.mask.as_slice()).collect::<Vec<_>>())?; if to.send((f, c)).is_err() { break; } p.add(n); } Ok(()) }; let g = go(); drop(to);
        let (a, b) = (read.join(), save.join()); g?; a.map_err(|_| "Đọc hình lỗi")??; b.map_err(|_| "Ghi lớp phủ lỗi")??; p.end()
    })
}
/// Lớp phủ đã xoá dòng chữ trôi, dán sau `under`; None nếu phim không có.
fn moving(v: &Path, dir: &Path, under: &[Patch]) -> R<Option<Patch>> {
    let ((w, h), fps, st) = (media::dims(v), rate(v)?, stamp(v)?); let names: Vec<String> = under.iter().map(|p| format!("\"{}\"", p.path.file_name().unwrap_or_default().to_string_lossy())).collect(); let path = dir.join(format!("logo_ai_troi_{}.mkv", sha(format!("[4, {st}, [{}]]", names.join(", "))))); let patch = Patch { path: path.clone(), x: 0, y: 0, half: 0.5 * fps.1 as f64 / fps.0 as f64 };
    if path.exists() { log("->  Dùng lại phần xoá chữ trôi đã làm (video không đổi)."); return Ok(Some(patch)); } if w % 2 != 0 || h % 2 != 0 { return Err("khung hình lẻ, không xoá chữ trôi được".into()); }
    let (f, found, fixed) = logo::find_moving(v)?; if found.is_empty() { return Ok(None); } let k = TRACK_W as f64 / w as f64; let t = template(&f, &found, w as usize, h as usize)?; drop(f);
    log("->  Bám theo chữ trôi cả phim..."); let every = (even(fps.0 as f64 / fps.1 as f64 / 4.0) as usize).max(1); let sh = (even(h as f64 * k / 2.0) * 2) as usize; let mut spots: Vec<(usize, usize)> = fixed.iter().map(|s| ((s.2[0] as f64 * k) as usize, (s.2[1] as f64 * k) as usize)).collect(); spots.sort_unstable(); spots.dedup();
    let p = track(v, &t, sh, &spots, fps, every)?; let share = p.iter().filter(|x| x.is_some()).count() as f64 / p.len().max(1) as f64 * 100.0; if share < 20.0 { return Err(format!("không bám được chữ trôi (chỉ thấy ở {share:.0}% phim)")); } log(format!("->  Bám được chữ trôi ở {share:.0}% thời lượng phim."));
    let total = media::duration(v); let _turn = gpu_turn("xoá chữ trôi", ((total / 60.0) as usize).max(1)); let part = path.with_extension("part.mkv"); let r = overlay(v, &p, &strokes(&t, k), k, (w as usize, h as usize), fps, every, &part, total, under); keep(part, &path, r)?; log("✓  Đã xoá chữ trôi bằng AI."); Ok(Some(patch))
}
/// (miếng vá, logo đứng yên đã xoá xong chưa, có bước nào hỏng không). Hộp nào hỏng thì bên gọi dùng delogo.
pub fn patches(v: &Path, dir: &Path, boxes: &[Rect], drifting: bool) -> (Vec<Patch>, bool, bool) {
    let (mut out, mut ok) = (vec![], true); let short = |e: String| e.chars().take(200).collect::<String>();
    if !boxes.is_empty() { match logos(v, boxes, dir) { Ok(p) => out = p, Err(e) => { ok = false; log(format!("⚠  Không xoá logo bằng AI được ({}); dùng delogo thay thế.", short(e))); } } } let fixed = !out.is_empty();
    if drifting { match moving(v, dir, &out) { Ok(p) => out.extend(p), Err(e) => { ok = false; log(format!("⚠  Không xoá được chữ trôi ({}); chữ này còn trong video.", short(e))); } } } (out, fixed, ok)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn o_quanh_logo() { assert_eq!(crop_around((1009, 13, 265, 81), 1280, 720), [944, 0, 336, 160]); assert_eq!(crop_around((0, 600, 100, 119), 1280, 720), [0, 536, 168, 184]); }
    #[test] fn khop_mau() {
        let (w, h) = (40, 30); let f: Vec<f32> = (0..w * h).map(|i| ((i * i * 31 + i * 7) % 9973) as f32).collect(); let t = Tpl { d: cut(&f, w, 13, 9, 8, 6), w: 8, h: 6 }; let (s, x, y) = peak(&correlate(&f, w, h, &t), w - 7); assert!((s - 1.0).abs() < 1e-4); assert_eq!((x, y), (13, 9)); assert!(Fast::new(&t, w, h).correlate(&f).iter().zip(correlate(&f, w, h, &t)).all(|(a, b)| (a - b).abs() < 1e-3)); assert_eq!(around(&f, w, h, &t, 15, 8, 4).map(|r| (r.1, r.2)), Some((13, 9)));
    }
    #[test] fn duong_di() {
        let at = |x: usize| (0.9, x, 10); let mut b = vec![at(0), at(10), (0.9, 900, 400), at(30), (0.1, 0, 0), at(50)]; let p = sure(&b, 0.25); assert_eq!(p[2], None); let g = guesses(&p, 0.25); assert_eq!((g[2], g[4]), (Some((20.0, 10.0)), Some((40.0, 10.0))));
        b.extend([(0.0, 0, 0); 30]); let mut p = sure(&b, 0.25); coast(&mut p, 0.25); assert_eq!((p[6], p[21].is_some(), p[22]), (Some((60.0, 10.0)), true, None));
    }
    #[test] fn cum_khop_nham() {
        // 5 điểm khớp nhầm liền nhau bị bỏ, chữ đổi chỗ hẳn thì theo
        let mut b: Vec<(f32, usize, usize)> = (0..40).map(|i| (0.9, 100, 300 + i)).collect(); for (i, x) in b.iter_mut().enumerate().skip(20).take(5) { *x = (0.9, 800 + i, 90); } b.extend((0..40).map(|i| (0.9, 700, 50 + i)));
        let p = sure(&b, 0.25); assert!(p[20..25].iter().all(|x| x.is_none())); assert_eq!((p[25], p[60]), (Some((100.0, 325.0)), Some((700.0, 70.0)))); assert_eq!(guesses(&p, 0.25)[22], Some((100.0, 322.0)));
    }
    #[test] fn canh_tinh_lay_trung_vi() {
        let f = |v: u8| vec![vec![50, 50, 50, v, v, v]]; let (tx, rx) = mpsc::channel(); for v in [1, 9, 2, 8, 3, 7] { tx.send((vec![vec![50; 6]], f(v))).unwrap(); } drop(tx); let mut o = vec![]; write_smooth(rx, &[0, 1], &mut o).unwrap(); assert_eq!(o.chunks(6).map(|c| c[3]).collect::<Vec<_>>(), [1, 9, 3, 7, 3, 7]);
        let (tx, rx) = mpsc::channel(); tx.send((vec![vec![0; 6]; 3], vec![vec![4; 6]; 3])).unwrap(); drop(tx); let mut o = vec![]; write_smooth(rx, &[0, 1], &mut o).unwrap(); assert_eq!(o.len(), 18);
    }
    #[test] fn doi_mau_hai_chieu() { for c in [[200u8, 30, 60], [10, 240, 90], [128, 128, 128]] { let q = yuv(&c); let p = rgb(&[q[0]; 4], &q[1..2], &q[2..3], 2); assert!((0..3).all(|i| p[i].abs_diff(c[i]) <= 3), "{c:?} {p:?}"); } }
    #[test] fn no_elip() { let mut m = vec![0; 49]; m[24] = 1; let d = dilate(&m, 7, 7, 5); assert_eq!(d.iter().filter(|x| **x > 0).count(), 17); assert_eq!((d[10], d[22], d[16], d[9]), (1, 1, 1, 0)); }
    /// Đo tay (chỉ CPU): XOA_VIDEO=<phim> cargo test --release -- --ignored do_tung_khau --nocapture > so.json
    #[test] #[ignore] fn do_tung_khau() {
        std::env::set_current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")).unwrap(); let v = PathBuf::from(std::env::var("XOA_VIDEO").unwrap()); let ((w, h), fps) = (media::dims(&v), rate(&v).unwrap()); let (w, h) = (w as usize, h as usize); let b = (w as i64 * 3 / 4, 20, 200, 60); let c = crop_around(b, w as i64, h as i64); let m = logo_mask(&logo::sample(&v, 40, w, h, media::duration(&v)).unwrap(), w, h, b, c);
        let (f, s, x) = logo::find_moving(&std::env::var("XOA_DO").map_or(v.clone(), PathBuf::from)).unwrap(); let k = TRACK_W as f64 / w as f64; let t = template(&f, &s, w, h).unwrap(); let every = (even(fps.0 as f64 / fps.1 as f64 / 4.0) as usize).max(1); let sh = (even(h as f64 * k / 2.0) * 2) as usize; let mut z: Vec<(usize, usize)> = x.iter().map(|s| ((s.2[0] as f64 * k) as usize, (s.2[1] as f64 * k) as usize)).collect(); z.sort_unstable(); z.dedup();
        let at = Instant::now(); let p = track(&v, &t, sh, &z, fps, every).unwrap(); let st = strokes(&t, k);
        if let Ok(d) = std::env::var("XOA_RA") { // cần GPU
            let d = PathBuf::from(d); let _g = gpu_turn("so xoá logo", 3); let total = media::duration(&v); let at = Instant::now(); still(&mut Net::new(c[2], c[3]).unwrap(), &v, c, &m, fps, &d.join("rs_logo.mp4"), total).unwrap(); println!("logo {:.1}s", at.elapsed().as_secs_f64());
            let at = Instant::now(); overlay(&v, &p, &st, k, (w, h), fps, every, &d.join("rs_troi.mkv"), total, &[]).unwrap(); println!("trôi {:.1}s", at.elapsed().as_secs_f64());
        }
        println!("KQ {}", serde_json::json!({"mask": m, "tpl": [t.w, t.h], "tpl_d": t.d, "path": p, "strokes": st.0, "sw": st.1, "giay": at.elapsed().as_secs_f64()}));
    }
}
