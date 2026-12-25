//! Tiến trình con: ffmpeg/ffprobe, whisper, yt-dlp. Bấm Dừng thì tắt hết ở đây.
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Read, Write};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::SeqCst};
use std::sync::{Mutex, OnceLock};
use std::time::Duration;

pub type R<T> = Result<T, String>;
const NO_WINDOW: u32 = 0x0800_0000;
static STOP: AtomicBool = AtomicBool::new(false);
static CHILDREN: Mutex<Vec<(u64, Child)>> = Mutex::new(vec![]);

pub fn emit(v: Value) { let mut o = std::io::stdout().lock(); let _ = writeln!(o, "{v}"); let _ = o.flush(); }
/// Chạy bằng dòng lệnh: in chữ thường thay vì sự kiện JSON.
pub static PLAIN: AtomicBool = AtomicBool::new(false);
pub fn log(t: impl AsRef<str>) { if PLAIN.load(SeqCst) { let (_, _, _, h, m) = crate::voice::now(); println!("{h:02}:{m:02} {}", t.as_ref()); } else { emit(json!({"ev": "log", "text": t.as_ref()})); } }

pub fn root() -> &'static Path {
    static R: OnceLock<PathBuf> = OnceLock::new();
    R.get_or_init(|| std::env::current_dir().unwrap_or_default())
}
fn tool(n: &str) -> PathBuf { let p = root().join("bin/ffmpeg").join(format!("{n}.exe")); if p.exists() { p } else { n.into() } }
pub fn ffmpeg() -> Command { cmd(tool("ffmpeg")) }
pub fn ffprobe() -> Command { let mut c = cmd(tool("ffprobe")); c.args(["-v", "error"]); c }
pub fn cmd(p: impl AsRef<std::ffi::OsStr>) -> Command { let mut c = Command::new(p); c.creation_flags(NO_WINDOW).stdin(Stdio::null()); c }

/// Chạy tới khi xong, `line` nhận từng dòng stderr. Trả (mã thoát 0?, stdout, stderr).
pub fn run_with(c: Command, line: impl FnMut(&str)) -> R<(bool, Vec<u8>, String)> { run_io(c, false, line) }
/// `swap`: đọc từng dòng ở stdout và gom stderr, thay vì ngược lại.
pub fn run_io(mut c: Command, swap: bool, mut line: impl FnMut(&str)) -> R<(bool, Vec<u8>, String)> {
    let mut k = c.stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(|e| format!("Không chạy được {}: {e}", c.get_program().to_string_lossy()))?;
    type Pipe = Option<Box<dyn Read + Send>>; let (mut out, mut err): (Pipe, Pipe) = (k.stdout.take().map(|x| Box::new(x) as _), k.stderr.take().map(|x| Box::new(x) as _)); if swap { std::mem::swap(&mut out, &mut err); } let id = track(k);
    let reader = std::thread::spawn(move || { let mut v = vec![]; if let Some(mut o) = out { let _ = o.read_to_end(&mut v); } v });
    let mut all = String::new();
    if let Some(e) = err {
        // ffmpeg ghi tiến độ bằng \r nên tách cả hai loại xuống dòng
        let (mut b, mut r) = (vec![], BufReader::new(e));
        loop {
            let part = r.fill_buf().map_err(|e| e.to_string())?; if part.is_empty() { break; }
            let (n, cut) = match part.iter().position(|c| matches!(c, b'\r' | b'\n')) { Some(i) => (i, true), None => (part.len(), false) };
            b.extend_from_slice(&part[..n]); r.consume(n + cut as usize);
            if cut && !b.is_empty() { let s = String::from_utf8_lossy(&b).into_owned(); line(&s); all.push_str(&s); all.push('\n'); b.clear(); }
        }
        all.push_str(&String::from_utf8_lossy(&b));
    }
    let v = reader.join().unwrap_or_default();
    Ok((finish(id)?, v, all))
}
/// Chạy lệnh xuất dữ liệu thô, `f` nhận từng khối `size` byte (khối cuối có thể ngắn hơn); trả false thì ngừng đọc.
pub fn chunks(mut c: Command, size: usize, mut f: impl FnMut(Vec<u8>) -> bool) -> R<()> {
    let mut k = c.stdout(Stdio::piped()).stderr(Stdio::null()).spawn().map_err(|e| format!("Không chạy được ffmpeg: {e}"))?; let mut o = k.stdout.take().ok_or("Không đọc được ffmpeg")?; let id = track(k);
    let mut go = true; while go { let mut b = Vec::with_capacity(size); if o.by_ref().take(size as u64).read_to_end(&mut b).is_err() || b.is_empty() { break; } go = f(b); }
    if !go { for (n, k) in CHILDREN.lock().unwrap().iter_mut() { if *n == id { let _ = k.kill(); } } } drop(o); if finish(id)? || !go { Ok(()) } else { Err("ffmpeg không đọc hết được tệp".into()) }
}
/// Như `chunks` nhưng chỉ nhận khung đủ cỡ.
pub fn frames(c: Command, size: usize, mut f: impl FnMut(Vec<u8>) -> bool) -> R<()> { chunks(c, size, |b| b.len() < size || f(b)) }
/// Chạy lệnh đọc dữ liệu từ stdin; `f` ghi vào đó.
pub fn feed(mut c: Command, f: impl FnOnce(&mut std::io::BufWriter<ChildStdin>) -> std::io::Result<()>) -> R<()> {
    let mut k = c.stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::null()).spawn().map_err(|e| format!("Không chạy được ffmpeg: {e}"))?; let i = k.stdin.take().ok_or("Không ghi được vào ffmpeg")?; let id = track(k);
    let mut o = std::io::BufWriter::with_capacity(1 << 20, i); let r = f(&mut o).and_then(|_| o.flush()); drop(o); let ok = finish(id)?; r.map_err(|e| format!("ffmpeg ngừng nhận dữ liệu: {e}"))?; if ok { Ok(()) } else { Err("ffmpeg không ghi được tệp".into()) }
}
/// Ghi nhận tiến trình con để nút Dừng tắt được nó.
fn track(mut k: Child) -> u64 { static NEXT: AtomicU64 = AtomicU64::new(1); let id = NEXT.fetch_add(1, SeqCst); let mut g = CHILDREN.lock().unwrap(); if STOP.load(SeqCst) { let _ = k.kill(); } g.push((id, k)); id }
fn finish(id: u64) -> R<bool> {
    let k = { let mut g = CHILDREN.lock().unwrap(); g.iter().position(|c| c.0 == id).map(|i| g.swap_remove(i).1) };
    let ok = match k { Some(mut k) => k.wait().map_err(|e| e.to_string())?.success(), None => false }; halt_if_stopped(); Ok(ok)
}
/// Chạy, lỗi thì trả phần cuối stderr kèm `what`.
pub fn run(c: Command, what: &str) -> R<Vec<u8>> { let (ok, out, err) = run_with(c, |_| {})?; if ok { Ok(out) } else { Err(format!("{what}:\n{}", tail(&err, 800))) } }
pub fn tail(s: &str, n: usize) -> String { let s = s.trim(); let k = s.chars().count().saturating_sub(n); s.chars().skip(k).collect() }

/// ffmpeg dựng video: báo "Render: x%".
pub fn render(c: Command) -> R<()> {
    let (mut total, mut last) = (0.0, -1.0);
    let (ok, _, err) = run_with(c, |l| {
        if total == 0.0 { if let Some(t) = after_time(l, "Duration:") { total = t; } }
        if let (Some(t), true) = (after_time(l, "time="), total > 0.0) { let p = (t / total * 100.0f64).min(100.0); if p - last >= 0.5 { last = p; log(format!("  Render: {p:.1}%")); } }
    })?;
    if ok { Ok(()) } else { let l: Vec<&str> = err.lines().collect(); Err(format!("ffmpeg thất bại:\n{}", l[l.len().saturating_sub(20)..].join("\n"))) }
}
fn after_time(l: &str, key: &str) -> Option<f64> {
    let s = l[l.find(key)? + key.len()..].trim_start(); let s = &s[..s.find([' ', ',']).unwrap_or(s.len())]; let mut p = s.split(':');
    let (h, m, x): (f64, f64, f64) = (p.next()?.parse().ok()?, p.next()?.parse().ok()?, p.next()?.parse().ok()?);
    Some(h * 3600.0 + m * 60.0 + x)
}

/// Đã bấm Dừng: luồng chính đứng yên, để luồng canh dọn dẹp rồi thoát.
fn halt_if_stopped() { while STOP.load(SeqCst) { std::thread::sleep(Duration::from_secs(1)); } }
/// App đóng stdin (bấm Dừng hoặc tắt app): tắt tiến trình con, nhả GPU, báo dừng rồi thoát.
pub fn watch_stdin() {
    std::thread::spawn(|| {
        let mut b = [0u8; 256]; while matches!(std::io::stdin().read(&mut b), Ok(n) if n > 0) {}
        STOP.store(true, SeqCst);
        for (_, k) in CHILDREN.lock().unwrap().iter_mut() { let _ = k.kill(); }
        crate::voice::release();
        emit(json!({"ev": "failed", "text": "Đã dừng. Bấm Bắt đầu để làm tiếp từ bước đang dở.", "stopped": true}));
        std::process::exit(2);
    });
}
