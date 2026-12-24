//! Chạy một việc ở tiến trình phụ `dub-engine.exe` (nằm cạnh app), nhận sự kiện JSON từng dòng.
use eframe::egui;
use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::os::windows::process::CommandExt;
use std::path::Path;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc;
use std::time::{Duration, Instant};

pub const NO_WINDOW: u32 = 0x0800_0000;

pub struct Work { child: Child, stdin: Option<ChildStdin>, rx: mpsc::Receiver<Value>, pub t0: Instant, stopping: Option<Instant>, ended: bool }
impl Work {
    pub fn start(root: &Path, cmd: &Value, ctx: &egui::Context) -> Result<Work, String> {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?.with_file_name("dub-engine.exe"); if !exe.exists() { return Err(format!("Không thấy {}", exe.display())); }
        let err = std::fs::File::create(root.join("output/rust_worker.log")).map_or_else(|_| Stdio::null(), Stdio::from);
        let mut child = Command::new(exe).current_dir(root).creation_flags(NO_WINDOW)
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(err).spawn().map_err(|e| format!("Không chạy được bộ xử lý: {e}"))?;
        let (Some(mut stdin), Some(out)) = (child.stdin.take(), child.stdout.take()) else { return Err("Không nối được với bộ xử lý.".into()) };
        writeln!(stdin, "{cmd}").and_then(|_| stdin.flush()).map_err(|e| format!("Không gửi được lệnh: {e}"))?;
        let (tx, rx) = mpsc::channel(); let ctx = ctx.clone();
        std::thread::spawn(move || {
            for l in BufReader::new(out).lines() {
                let Ok(l) = l else { break };
                if let Ok(v) = serde_json::from_str(&l) { if tx.send(v).is_err() { break; } ctx.request_repaint(); }
            }
            drop(tx); ctx.request_repaint();
        });
        Ok(Work { child, stdin: Some(stdin), rx, t0: Instant::now(), stopping: None, ended: false })
    }
    /// Sự kiện mới; luôn có đúng một sự kiện kết thúc ("done" hoặc "failed").
    pub fn poll(&mut self, ctx: &egui::Context) -> Vec<Value> {
        let mut v = vec![];
        loop {
            match self.rx.try_recv() {
                Ok(e) => { self.ended |= matches!(e["ev"].as_str(), Some("done" | "failed")); v.push(e); }
                Err(mpsc::TryRecvError::Empty) => break,
                Err(_) => {
                    if !self.ended { self.ended = true; v.push(serde_json::json!({"ev": "failed", "text": "Bộ xử lý dừng bất thường. Chi tiết ở output\\rust_worker.log."})); }
                    break;
                }
            }
        }
        // dừng êm không xong trong 15 giây (đang kẹt trong một lệnh dài) thì tắt cả cây tiến trình
        if let Some(t) = self.stopping { if t.elapsed() > Duration::from_secs(15) { self.stopping = None; self.kill(); } else { ctx.request_repaint_after(Duration::from_secs(1)); } }
        v
    }
    /// Đóng stdin: bộ xử lý tự dừng êm và nhả khoá GPU.
    pub fn stop(&mut self) { if self.stdin.take().is_some() { self.stopping = Some(Instant::now()); } }
    pub fn stopping(&self) -> bool { self.stdin.is_none() }
    fn kill(&mut self) { let _ = Command::new("taskkill").args(["/T", "/F", "/PID", &self.child.id().to_string()]).creation_flags(NO_WINDOW).output(); }
}
impl Drop for Work {
    /// Tắt app: stdin đóng theo nên bộ xử lý tự dừng êm; không giết ngang để khoá GPU kịp nhả.
    fn drop(&mut self) { self.stdin.take(); }
}
