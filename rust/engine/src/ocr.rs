//! Đọc phụ đề in cứng trên hình bằng PP-OCRv4 qua onnxruntime (bản gốc: transcription/subtitle_ocr.py + RapidOCR).
use crate::{media, proc::*};
use dub_core::{round_i, write_atomic};
use ort::{environment::Environment, session::{builder::GraphOptimizationLevel, Session}, value::Tensor};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{mpsc, Mutex};

const FPS: f64 = 4.0;
const MAX_WIDTH: usize = 1280;
const SAMPLES: usize = 120;
pub fn models() -> PathBuf { root().join("models") }
pub fn runtime() -> R<Environment> {
    static ONE: Mutex<Option<Environment>> = Mutex::new(None); let mut one = ONE.lock().unwrap(); if let Some(e) = &*one { return Ok(e.clone()); }
    let e = ort::init_from(models().join("onnxruntime.dll")).map_err(|e| e.to_string()).and_then(|b| b.build().map_err(|e| e.to_string())).map_err(|e| format!("Không nạp được onnxruntime: {e}"))?; *one = Some(e.clone()); Ok(e)
}
/// Nơi chạy model: một luồng CPU (nhiều bản song song), cả CPU, hoặc GPU (kèm cỡ cố định của các chiều động để chạy nhanh hơn).
pub enum On<'a> { One, Cpu, Gpu(&'a [(&'a str, usize)]) }
pub fn session(name: &str, on: On) -> R<Session> {
    let e = |e: String| format!("Không nạp được model {name}: {e}"); let make = || -> ort::Result<Session> {
        let mut b = Session::builder(&runtime().map_err(ort::Error::new)?)?.with_optimization_level(GraphOptimizationLevel::All)?;
        match on { On::One => b = b.with_intra_threads(1)?.with_inter_threads(1)?, On::Cpu => b = b.with_intra_threads(workers())?, On::Gpu(dims) => { b = b.with_memory_pattern(false)?.with_parallel_execution(false)?.with_execution_providers([ort::ep::DirectML::default().build().error_on_failure()])?; if dims.is_empty() { /* HDemucs: để DirectML gộp đồ thị thì ra tiếng sai hẳn */ b = b.with_config_entry("ep.dml.disable_graph_fusion", "1")?; } for (k, n) in dims { b = b.with_dimension_override(k, *n as i64)?; } } }
        b.commit_from_file(models().join(name))
    }; make().map_err(|x| e(x.to_string()))
}

/// Ảnh BGR 8-bit.
pub struct Img { w: usize, h: usize, d: Vec<u8> }
impl Img {
    pub fn gray(w: usize, h: usize, d: &[u8]) -> Img { Img { w, h, d: d.iter().flat_map(|v| [*v; 3]).collect() } }
    pub fn crop(&self, x0: usize, y0: usize, x1: usize, y1: usize) -> Img { Img { w: x1 - x0, h: y1 - y0, d: (y0..y1).flat_map(|y| self.d[(y * self.w + x0) * 3..(y * self.w + x1) * 3].iter().copied()).collect() } }
    /// Co giãn hai chiều rồi đưa về [-1, 1] theo thứ tự kênh trước; phần dư bên phải để 0.
    fn tensor(&self, w: usize, h: usize, pad: usize) -> Vec<f32> {
        let axis = |n: usize, m: usize| (0..n).map(|i| { let p = ((i as f32 + 0.5) * m as f32 / n as f32 - 0.5).clamp(0.0, (m - 1) as f32); (p as usize, (p as usize + 1).min(m - 1), p.fract()) }).collect::<Vec<_>>();
        let (xs, ys, mut o) = (axis(w, self.w), axis(h, self.h), vec![0f32; 3 * h * pad]);
        for (y, (a, b, fy)) in ys.iter().enumerate() { for (x, (l, r, fx)) in xs.iter().enumerate() { for c in 0..3 {
            let p = |y: usize, x: usize| self.d[(y * self.w + x) * 3 + c] as f32; let t = p(*a, *l) * (1.0 - fx) + p(*a, *r) * fx; let u = p(*b, *l) * (1.0 - fx) + p(*b, *r) * fx; o[(c * h + y) * pad + x] = (t * (1.0 - fy) + u * fy) / 127.5 - 1.0;
        } } }
        o
    }
}
/// Một dòng chữ: (y trên, y dưới, x trái, chữ, điểm).
type Row = (f64, f64, f64, String, f64);
pub struct Engine { det: Session, rec: Session, chars: Vec<String> }
impl Engine {
    pub fn new() -> R<Engine> {
        let rec = session("ch_PP-OCRv4_rec_infer.onnx", On::One)?; let k = rec.metadata().ok().and_then(|m| m.custom("character")).ok_or("Model đọc chữ thiếu bảng chữ")?;
        Ok(Engine { det: session("ch_PP-OCRv4_det_infer.onnx", On::One)?, chars: std::iter::once("").chain(k.lines()).chain([" "]).map(String::from).collect(), rec })
    }
    fn infer(s: &mut Session, shape: [usize; 4], x: Vec<f32>) -> R<(Vec<usize>, Vec<f32>)> {
        let e = |e: ort::Error| format!("Lỗi khi đọc chữ: {e}"); let t = Tensor::from_array((shape, x)).map_err(e)?; let o = s.run(ort::inputs![t]).map_err(e)?; let (d, v) = o[0].try_extract_tensor::<f32>().map_err(e)?; Ok((d.iter().map(|x| *x as usize).collect(), v.to_vec()))
    }
    /// Khung chữ (x0, y0, x1, y1).
    /// shortcut: chỉ khung nằm ngang, đủ cho phụ đề; cần đọc chữ nghiêng thì thêm khung xoay.
    fn boxes(&mut self, m: &Img) -> R<Vec<[usize; 4]>> {
        let side = m.w.max(m.h) as f64; let lim = if side < 960.0 { 960.0 } else if side < 1500.0 { 1500.0 } else { 2000.0 }; let k = (lim / side).min(1.0);
        let fit = |n: usize| (((n as f64 * k) as i64 as f64 / 32.0).round_ties_even() * 32.0) as usize; let (w, h) = (fit(m.w), fit(m.h)); if w == 0 || h == 0 { return Ok(vec![]); }
        let (_, p) = Self::infer(&mut self.det, [1, 3, h, w], m.tensor(w, h, w))?; let hot = |x: usize, y: usize| p[y * w + x] > 0.3;
        // nở thêm một điểm sang phải/xuống dưới rồi gom các vùng dính nhau
        let mut on: Vec<bool> = (0..w * h).map(|i| { let (x, y) = (i % w, i / w); hot(x, y) || (x > 0 && hot(x - 1, y)) || (y > 0 && (hot(x, y - 1) || (x > 0 && hot(x - 1, y - 1)))) }).collect();
        let mut out = vec![];
        for i in 0..w * h {
            if !on[i] { continue; } on[i] = false; let (mut todo, mut b) = (vec![i], [w, h, 0, 0]);
            while let Some(i) = todo.pop() {
                let (x, y) = (i % w, i / w); b = [b[0].min(x), b[1].min(y), b[2].max(x), b[3].max(y)];
                for v in y.saturating_sub(1)..(y + 2).min(h) { for u in x.saturating_sub(1)..(x + 2).min(w) { let j = v * w + u; if on[j] { on[j] = false; todo.push(j); } } }
            }
            let (bw, bh) = ((b[2] - b[0]) as f64, (b[3] - b[1]) as f64); if bw.min(bh) < 3.0 { continue; }
            let sum: f64 = (b[1]..=b[3]).map(|y| p[y * w + b[0]..=y * w + b[2]].iter().map(|x| *x as f64).sum::<f64>()).sum(); if sum / ((bw + 1.0) * (bh + 1.0)) < 0.5 { continue; }
            let d = bw * bh * 1.6 / (2.0 * (bw + bh)); let px = |v: f64, n: usize, full: usize| (v / n as f64 * full as f64).round_ties_even().clamp(0.0, (full - 1) as f64) as usize;
            let r = [px(b[0] as f64 - d, w, m.w), px(b[1] as f64 - d, h, m.h), px(b[2] as f64 + d, w, m.w), px(b[3] as f64 + d, h, m.h)]; if r[2] > r[0] + 3 && r[3] > r[1] + 3 { out.push(r); }
        }
        Ok(out)
    }
    fn text(&mut self, m: &Img) -> R<(String, f64)> {
        let r = m.w as f64 / m.h as f64; let pad = (48.0 * r.max(320.0 / 48.0)) as usize; let w = ((48.0 * r).ceil() as usize).clamp(1, pad); let (s, p) = Self::infer(&mut self.rec, [1, 3, 48, pad], m.tensor(w, 48, pad))?;
        let (mut t, mut sum, mut n, mut last) = (String::new(), 0.0, 0, 0);
        for c in p.chunks_exact(s[2]) { let (i, v) = c.iter().enumerate().fold((0, f32::MIN), |a, (i, v)| if *v > a.1 { (i, *v) } else { a }); if i != last && i != 0 { t += self.chars.get(i).map_or("", |c| c); sum += v as f64; n += 1; } last = i; }
        Ok((t, if n > 0 { sum / n as f64 } else { 0.0 }))
    }
    /// Mọi dòng chữ đọc đủ chắc: (khung x0 y0 x1 y1, chữ, điểm).
    pub fn all(&mut self, m: &Img) -> R<Vec<([usize; 4], String, f64)>> {
        let mut v = vec![]; for b in self.boxes(m)? { if (b[3] - b[1]) * 2 >= (b[2] - b[0]) * 3 { continue; } let (t, s) = self.text(&m.crop(b[0], b[1], b[2], b[3]))?; if s >= 0.5 { v.push((b, t.trim().to_string(), s)); } } Ok(v)
    }
    /// Các dòng có chữ Hán, đủ tin cậy, nằm gần giữa khung; xếp từ trên xuống.
    fn rows(&mut self, m: &Img) -> R<Vec<Row>> {
        let w = m.w as f64; let mut v: Vec<Row> = self.all(m)?.into_iter().filter(|(b, t, _)| b[0] as f64 <= w * 0.65 && b[2] as f64 >= w * 0.35 && crate::translate::cjk(t)).map(|(b, t, s)| (b[1] as f64, b[3] as f64, b[0] as f64, t, s)).collect();
        v.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.total_cmp(&b.1)).then(a.2.total_cmp(&b.2))); Ok(v)
    }
}

/// Phụ đề lặp lại ở cùng một độ cao qua rất nhiều khung; chữ trong cảnh thì không.
fn pick_rows(hits: &[(f64, f64)], samples: usize) -> Option<(f64, f64)> {
    if (hits.len() as f64) < (samples as f64 * 0.05).max(5.0) { return None; } let mut hs: Vec<f64> = hits.iter().map(|h| h.1 - h.0).collect(); hs.sort_by(f64::total_cmp); let lh = hs[hs.len() / 2]; let c: Vec<f64> = hits.iter().map(|h| (h.0 + h.1) / 2.0).collect();
    let (best, n) = c.iter().map(|c0| (*c0, c.iter().filter(|o| (*o - c0).abs() <= lh / 2.0).count())).fold((0.0, 0), |a, b| if b.1 > a.1 { b } else { a });
    ((n as f64) >= (hits.len() as f64 * 0.15).max(5.0)).then_some((best - lh * 1.8, best + lh)) // chừa chỗ một dòng nữa phía trên
}
/// Số chữ khớp giữa hai câu theo cách của Python `SequenceMatcher`.
pub fn matching(a: &[char], b: &[char]) -> usize {
    if a.is_empty() || b.is_empty() { return 0; } let (mut run, mut best) = (vec![0; b.len() + 1], (0, 0, 0));
    for (i, x) in a.iter().enumerate() { for j in (0..b.len()).rev() { run[j + 1] = if *x == b[j] { run[j] + 1 } else { 0 }; } for j in 0..b.len() { let n = run[j + 1]; if n > best.0 { best = (n, i + 1 - n, j + 1 - n); } } }
    let (n, i, j) = best; if n == 0 { 0 } else { n + matching(&a[..i], &b[..j]) + matching(&a[i + n..], &b[j + n..]) }
}
fn similar(a: &str, b: &str) -> bool { let (a, b): (Vec<char>, Vec<char>) = (a.chars().collect(), b.chars().collect()); 2.0 * matching(&a, &b) as f64 / (a.len() + b.len()).max(1) as f64 >= 0.8 }

#[derive(Clone, Debug, PartialEq)]
pub struct Line { pub start: f64, pub end: f64, pub text: String, pub score: f64 }
fn build(samples: &[(f64, &[(String, f64)])], step: f64) -> Vec<Line> {
    let mut seen: HashMap<&str, usize> = HashMap::new(); for s in samples { for l in s.1 { *seen.entry(&l.0).or_default() += 1; } }
    let fixed: HashSet<&str> = seen.into_iter().filter(|(_, n)| samples.len() >= 200 && *n as f64 > samples.len() as f64 * 0.25).map(|x| x.0).collect(); // chữ đứng yên là logo
    let (mut g, mut open): (Vec<Line>, bool) = (vec![], false);
    for (t, l) in samples {
        let l: Vec<_> = l.iter().filter(|x| !fixed.contains(x.0.as_str())).collect(); if l.is_empty() { open = false; continue; } let text: String = l.iter().map(|x| x.0.as_str()).collect(); let score = l.iter().map(|x| x.1).sum::<f64>() / l.len() as f64;
        match g.last_mut() { Some(c) if open && similar(&c.text, &text) => { c.end = t + step; if score > c.score { c.text = text; c.score = score; } } _ => { g.push(Line { start: *t, end: t + step, text, score }); open = true; } }
    }
    g.retain(|g| { let d = g.end - g.start; d <= 30.0 && (d > step * 1.5 || g.score >= 0.75) }); g
}

/// Số bộ đọc chữ chạy cùng lúc, chừa 2 luồng cho máy.
pub fn workers() -> usize { std::thread::available_parallelism().map_or(6, |n| n.get().saturating_sub(2).max(1)) }
/// Quét vùng phụ đề, chỉ đọc chữ khi hình chữ đổi (hoặc sau 1,5 giây).
pub fn read(video: &Path, bottom: f64, height: f64, cache: &Path) -> R<Vec<Line>> {
    let key = json!([2, video.metadata().map_or(0, |m| m.len()), bottom, height, FPS]);
    if let Some(v) = std::fs::read_to_string(cache).ok().and_then(|s| serde_json::from_str::<Value>(&s).ok()).filter(|v| v["key"] == key) {
        log("->  OCR: dùng kết quả đã lưu."); return Ok(v["segments"].as_array().into_iter().flatten().map(|s| Line { start: s["start"].as_f64().unwrap_or(0.0), end: s["end"].as_f64().unwrap_or(0.0), text: s["text"].as_str().unwrap_or("").into(), score: s["score"].as_f64().unwrap_or(1.0) }).collect());
    }
    let (w, h) = media::dims(video); let (w, h) = (w as usize, h as usize); let total = media::duration(video); let n = workers(); let engines: Vec<Mutex<Engine>> = crate::export::par(&vec![(); n], n, |_| Engine::new().map(Mutex::new))?;
    let ow = w.min(MAX_WIDTH) / 2 * 2; let k = ow as f64 / w as f64; let raw = |c: &mut std::process::Command, vf: String| { c.args(["-an", "-sn", "-vf", &vf, "-f", "rawvideo", "-pix_fmt", "bgr24"]); };
    // dò độ cao phụ đề: đọc thử khung rải đều ở nửa dưới (phụ đề cứng hầu như luôn nằm ở đó)
    let top = round_i(h as f64 * 0.55) as usize; let ch = (((h - top) as f64 * k) as usize / 2 * 2).max(2); let next = std::sync::atomic::AtomicUsize::new(0);
    let hits = crate::export::par(&(0..SAMPLES).collect::<Vec<_>>(), n, |i| -> R<Vec<(f64, f64)>> {
        let mut c = ffmpeg(); c.args(["-v", "error", "-threads", "1", "-ss", &format!("{:.3}", total * (*i as f64 + 0.5) / SAMPLES as f64)]).arg("-i").arg(video); raw(&mut c, format!("crop={w}:{}:0:{top},scale={ow}:{ch}:flags=area", h - top)); c.args(["-frames:v", "1", "-"]);
        let d = run(c, "Không đọc được khung hình")?; if d.len() != ow * ch * 3 { return Ok(vec![]); } let e = next.fetch_add(1, std::sync::atomic::Ordering::SeqCst) % n;
        Ok(engines[e].lock().unwrap().rows(&Img { w: ow, h: ch, d })?.iter().map(|r| (top as f64 + r.0 / k, top as f64 + r.1 / k)).collect())
    })?.concat();
    let (y0, y1) = match pick_rows(&hits, SAMPLES) {
        Some((a, b)) => { let r = (a.max(0.0) as usize, (b as usize + 1).min(h)); log(format!("->  OCR: tự dò thấy phụ đề ở y={}-{}px.", r.0, r.1)); r }
        None => { let (a, b) = media::band(h as i64, bottom, height); let m = round_i(h as f64 * 0.03); let r = ((a - m).max(0) as usize, ((b + 1 + m) as usize).min(h)); log(format!("->  OCR: không dò được vị trí phụ đề, quét theo dải che y={}-{}px.", r.0, r.1)); r }
    };
    let oh = (round_i((y1 - y0) as f64 * k) as usize / 2 * 2).max(32); let step = 1.0 / FPS; let (mut marks, mut jobs, mut mask, mut at): (Vec<(f64, usize)>, usize, Vec<bool>, f64) = (vec![], 0, vec![], -10.0);
    let (tx, rx) = mpsc::sync_channel::<(usize, Img)>(n * 4); let rx = Mutex::new(rx); let got: Mutex<HashMap<usize, Vec<(String, f64)>>> = Mutex::default(); let bad: Mutex<Option<String>> = Mutex::default();
    let mut c = ffmpeg(); c.args(["-v", "error"]).arg("-i").arg(video); raw(&mut c, format!("fps={FPS:.1},crop={w}:{}:0:{y0},scale={ow}:{oh}", y1 - y0)); c.arg("-");
    std::thread::scope(|s| {
        for e in &engines { let (rx, got, bad) = (&rx, &got, &bad); s.spawn(move || loop {
            let Ok((i, m)) = ({ let r = rx.lock().unwrap(); r.recv() }) else { return };
            match e.lock().unwrap().rows(&m) { Ok(r) => { got.lock().unwrap().insert(i, r.into_iter().map(|r| (r.3, r.4)).collect()); } Err(x) => { bad.lock().unwrap().get_or_insert(x); } }
        }); }
        let r = frames(c, ow * oh * 3, |d| {
            let t = marks.len() as f64 * step; let now: Vec<bool> = d.chunks_exact(3).map(|p| (p[0] as u32 * 1868 + p[1] as u32 * 9617 + p[2] as u32 * 4899 + 8192) >> 14 > 200).collect();
            let (any, diff) = now.iter().zip(&mask).fold((0, 0), |a, (x, y)| (a.0 + (x | y) as usize, a.1 + (x ^ y) as usize));
            if mask.is_empty() || (any > 0 && diff as f64 / any as f64 > 0.15) || t - at >= 1.5 { let _ = tx.send((jobs, Img { w: ow, h: oh, d })); jobs += 1; mask = now; at = t; }
            marks.push((t, jobs - 1)); if marks.len() % (FPS as usize * 300) == 0 { log(format!("->  OCR: đã quét {} phút video ({jobs} lần đọc chữ)", (t / 60.0) as i64 + 1)); } true
        }); drop(tx); r
    })?;
    if let Some(e) = bad.into_inner().unwrap() { return Err(e); } if marks.is_empty() { return Err("ffmpeg không đọc được video".into()); }
    let got = got.into_inner().unwrap(); let v = build(&marks.iter().map(|(t, j)| (*t, got[j].as_slice())).collect::<Vec<_>>(), step);
    let _ = write_atomic(cache, &json!({"key": key, "segments": v.iter().map(|l| json!({"start": l.start, "end": l.end, "text": l.text, "score": l.score})).collect::<Vec<_>>()}).to_string()); log(format!("->  OCR xong: {} câu phụ đề.", v.len())); Ok(v)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn ghep_cau() {
        assert!(similar("你好世界啊", "你好世界") && !similar("你好", "再见")); let l = |t: &str, s: f64| vec![(t.to_string(), s)]; let v = [l("你好世界啊", 0.8), l("你好世界呀", 0.9), vec![], l("一闪", 0.6), l("再见了", 0.95)];
        let r = build(&v.iter().enumerate().map(|(i, x)| (i as f64 * 0.25, x.as_slice())).collect::<Vec<_>>(), 0.25); assert_eq!(r.iter().map(|l| (l.start, l.end, l.text.as_str())).collect::<Vec<_>>(), [(0.0, 0.5, "你好世界呀"), (1.0, 1.25, "再见了")]);
    }
    #[test] fn do_cao_phu_de() { let mut h = vec![(500.0, 540.0); 20]; h.extend([(100.0, 150.0), (300.0, 330.0)]); assert_eq!(pick_rows(&h, 120), Some((520.0 - 72.0, 560.0))); assert_eq!(pick_rows(&h[..4], 120), None); }
    /// Đo tay: OCR_VIDEO=<phim> OCR_CACHE=<tệp kết quả mới> cargo test --release -- --ignored doc_that --nocapture
    #[test] #[ignore] fn doc_that() {
        std::env::set_current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")).unwrap(); let e = |k: &str| std::env::var(k).unwrap(); let t = std::time::Instant::now(); let v = read(Path::new(&e("OCR_VIDEO")), 3.7, 12.5, Path::new(&e("OCR_CACHE"))).unwrap(); println!("{} câu, {:.1}s", v.len(), t.elapsed().as_secs_f64());
    }
}
