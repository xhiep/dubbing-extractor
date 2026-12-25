//! VoiceStudio (mở ngầm, tạo giọng) và lượt dùng GPU chung (bản gốc: voicestudio_engine.py, voicestudio_launcher.py, gpu_lock.py).
use crate::{net, proc::*};
use dub_core::config::Config;
use serde_json::{json, Value};
use std::net::{TcpStream, ToSocketAddrs};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

pub const BASE: &str = "http://127.0.0.1:3900";
#[derive(PartialEq, Clone, Copy)]
enum State { Online, /** cổng mở nhưng chưa trả lời: đang nạp hoặc đang bận */ Busy, Offline }

fn host(b: &str) -> (String, u16) { let h = b.split("://").last().unwrap_or("").split('/').next().unwrap_or(""); h.rsplit_once(':').map_or((h.into(), 80), |(h, p)| (h.trim_matches(['[', ']']).into(), p.parse().unwrap_or(80))) }
fn local(b: &str) -> bool { matches!(host(b).0.as_str(), "127.0.0.1" | "localhost" | "::1") }
fn state(b: &str) -> State {
    if let Ok(r) = net::request(&format!("{}/health", b.trim_end_matches('/')), None, "", 2) { if r.status == 200 && r.json().is_ok_and(|v| v["status"] == "ok") { return State::Online; } }
    let (h, p) = host(b); if (h.as_str(), p).to_socket_addrs().is_ok_and(|mut a| a.any(|a| TcpStream::connect_timeout(&a, Duration::from_millis(500)).is_ok())) { State::Busy } else { State::Offline }
}
/// backend.json do VoiceStudio ghi: cổng đang dùng và giai đoạn khởi động.
fn record() -> Option<Value> {
    let d = std::env::var("VOICESTUDIO_USER_DATA").map(PathBuf::from).or_else(|_| std::env::var("APPDATA").map(|a| Path::new(&a).join("VoiceStudio"))).ok()?;
    serde_json::from_str(&std::fs::read_to_string(d.join("backend.json")).ok()?).ok()
}
/// Địa chỉ trong cài đặt; VoiceStudio đang chạy ở cổng khác thì dùng cổng thật.
pub fn base(c: &Config) -> String {
    let b = c.s("dub_remote_api_base").to_string();
    match record().and_then(|r| r["url"].as_str().map(String::from)) { Some(u) if u != b && local(&b) && state(&b) != State::Online && state(&u) == State::Online => u, // chưa chạy thì nó sẽ mở ở cổng mặc định, không phải cổng cũ ghi trong cài đặt
        _ => if b.is_empty() || (local(&b) && state(&b) == State::Offline) { BASE.into() } else { b } }
}
/// Bản Python chỉ lồng tiếng qua cổng 3900; giữ y để giọng đã tạo vẫn dùng lại được.
pub fn dub_base(b: &str) -> &str { if b.contains("3900") { b } else { BASE } }

fn find(c: &Config) -> Option<PathBuf> {
    let one = |p: String| Some(PathBuf::from(p)).filter(|p| p.is_file()); if let Some(p) = one(c.s("voicestudio_path").into()).or_else(|| one(std::env::var("VOICESTUDIO_DESKTOP_APP").ok()?)) { return Some(p); }
    let mut dirs = vec![];
    for h in ["HKCU", "HKLM"] { for v in ["/reg:64", "/reg:32"] {
        let mut k = cmd("reg"); k.args(["query", &format!(r"{h}\Software\Microsoft\Windows\CurrentVersion\Uninstall"), "/s", "/v", "InstallLocation", v]); let Ok(o) = k.output() else { continue };
        dirs.extend(String::from_utf8_lossy(&o.stdout).lines().filter(|l| { let l = l.to_lowercase(); l.contains("voicestudio") || l.contains("omnivoice") }).filter_map(|l| Some(PathBuf::from(l.split_once("REG_SZ")?.1.trim().trim_matches('"')))));
    } }
    for k in ["LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"] { if let Ok(d) = std::env::var(k) { dirs.extend(["Programs/VoiceStudio", "VoiceStudio", "voicestudio-electron", "OmniVoice Studio"].map(|s| Path::new(&d).join(s))); } }
    dirs.iter().flat_map(|d| ["VoiceStudio.exe", "OmniVoice Studio.exe", "omnivoice-studio.exe"].map(|n| d.join(n))).find(|p| p.is_file())
}
/// Trả về khi VoiceStudio sẵn sàng; đang tắt thì mở ngầm rồi chờ (tối đa 10 phút).
pub fn ensure(b: &str, c: &Config) -> R<()> {
    static ONE: Mutex<()> = Mutex::new(()); if state(b) == State::Online { return Ok(()); }
    if !local(b) { return Err(format!("VoiceStudio chưa sẵn sàng tại {b} (máy khác, không tự khởi động được).")); }
    let _one = ONE.lock(); let now = state(b); if now == State::Online { return Ok(()); } let (before, mut child) = (record(), None::<Child>);
    if now == State::Offline {
        if !c.b("voicestudio_autostart") { return Err(format!("VoiceStudio chưa chạy tại {b} và đang tắt tự khởi động.")); }
        let p = find(c).ok_or("Không tìm thấy VoiceStudio.exe. Mở VoiceStudio một lần, hoặc chọn tệp trong Cài đặt.")?; log(format!("->  VoiceStudio chưa chạy, đang khởi động: {}", p.display()));
        let mut k = Command::new(&p); k.arg("--voicestudio-background").current_dir(p.parent().unwrap_or(root())).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).creation_flags(0x208); // tách khỏi app: đóng app không tắt VoiceStudio
        // biến trỏ vào thư mục dự án (run.bat đặt) làm VoiceStudio không thấy model của nó
        for (n, v) in std::env::vars() { if v.to_lowercase().starts_with(&root().to_string_lossy().to_lowercase()) || matches!(n.to_uppercase().as_str(), "PYTHONHOME" | "PYTHONPATH" | "PYTHONUTF8" | "ELECTRON_RUN_AS_NODE") { k.env_remove(n); } }
        child = Some(k.spawn().map_err(|e| format!("Không mở được VoiceStudio ({}): {e}", p.display()))?);
    } else { log("->  VoiceStudio đang khởi động hoặc đang bận, chờ sẵn sàng..."); }
    let (t, mut next) = (Instant::now(), 10);
    while t.elapsed().as_secs() < 600 {
        std::thread::sleep(Duration::from_secs(1)); if state(b) == State::Online { log("✓  VoiceStudio đã sẵn sàng."); return Ok(()); }
        let code = child.as_mut().and_then(|k| k.try_wait().ok().flatten()).map(|s| s.code().unwrap_or(1)); if let Some(x) = code.filter(|x| *x != 0) { return Err(format!("VoiceStudio thoát khi đang khởi động (mã {x}). Mở VoiceStudio để xem lỗi.")); }
        let r = record(); if child.is_some() && r.is_some() && (r != before || code == Some(0)) {
            let r = r.unwrap_or_default(); if let Some(u) = r["url"].as_str() { if host(u).1 != host(b).1 && state(u) == State::Online { return Err(format!("VoiceStudio đang chạy ở {u} thay vì {b} (cổng bị chiếm). Giải phóng cổng rồi mở lại VoiceStudio.")); } }
            if let Some(s) = r["stage"].as_str().filter(|s| ["setup_required", "failed", "crashed", "port_in_use"].contains(s)) { return Err(format!("VoiceStudio không khởi động được ({s}). Mở VoiceStudio để xem và sửa.")); }
        }
        if t.elapsed().as_secs() >= next { log(format!("->  Đang chờ VoiceStudio... {}s", t.elapsed().as_secs())); next += 10; }
    }
    Err(format!("VoiceStudio không sẵn sàng sau 600s tại {b}."))
}
/// Gọi VoiceStudio; nó đã tự tắt (rảnh 15 phút) thì mở lại rồi thử một lần. Đang bận hay quá giờ thì không gửi lại, tránh đọc hai lần.
fn ask(b: &str, path: &str, body: Option<&Value>, c: &Config) -> R<net::Reply> {
    let u = format!("{}{path}", b.trim_end_matches('/'));
    let r = match net::request(&u, body, "", 120) { Err(_) if state(b) == State::Offline => { log("->  VoiceStudio đã tự tắt khi rảnh, đang mở lại..."); ensure(b, c)?; net::request(&u, body, "", 120) } r => r }.map_err(|e| format!("Không nói chuyện được với VoiceStudio tại {b}: {e}"))?;
    match r.status { 200..=299 => Ok(r), 409 => Err(format!("VoiceStudio chưa cài model hoặc giọng này: {}", r.text())), s => Err(format!("VoiceStudio HTTP {s}: {}", r.text())) }
}
pub fn voices(b: &str, c: &Config) -> R<Vec<String>> { ensure(b, c)?; Ok(ask(b, "/v1/audio/voices", None, c)?.json()?["voices"].as_array().into_iter().flatten().filter_map(|v| v["name"].as_str()).filter(|n| !n.is_empty()).map(String::from).collect()) }
pub fn synth(text: &str, voice: &str, b: &str, out: &Path, c: &Config) -> R<()> {
    let t = text.trim(); if t.is_empty() { return Err("Câu cần đọc đang trống.".into()); } if voice.is_empty() { return Err("Hãy chọn giọng VoiceStudio.".into()); }
    let r = ask(b, "/v1/audio/speech", Some(&json!({"model": "omnivoice", "voice": voice, "input": t, "response_format": "wav", "speed": 1.0, "language": "vi"})), c)?;
    if r.body.get(..4) != Some(b"RIFF") || r.body.get(8..12) != Some(b"WAVE") { return Err("VoiceStudio trả về âm thanh không phải WAV.".into()); }
    if let Some(d) = out.parent() { let _ = std::fs::create_dir_all(d); } std::fs::write(out, r.body).map_err(|e| format!("Không ghi được {}: {e}", out.display()))
}
/// Dấu nhận diện giọng (chữ + giọng đọc), giống bản Python nên dùng lại được giọng cũ.
pub fn key(text: &str, voice: &str, b: &str) -> String { sha1_smol::Sha1::from(format!("{text}\npreset\n{voice}\n{}", dub_base(b))).digest().to_string() }

// ---- lượt dùng GPU chung giữa các phiên: chỉ bật khi có GPU_LOCK_NAME ----
const USING: &str = "ĐANG DÙNG:";
const WAITING: &str = "CHỜ:";
static NAME: Mutex<Option<String>> = Mutex::new(None);
fn lock_file() -> PathBuf { std::env::var("GPU_LOCK_FILE").unwrap_or(r"C:\Users\xhiep\gpu-lock.md".into()).into() }
fn field(t: &str, k: &str) -> String { t.lines().find_map(|l| l.strip_prefix(k)).unwrap_or("").trim().into() }
fn set(k: &str, v: &str) {
    let Ok(t) = std::fs::read_to_string(lock_file()) else { return }; let mut done = false;
    let s: String = t.split_inclusive('\n').map(|l| if !done && l.starts_with(k) { done = true; let end = &l[l.trim_end_matches(['\r', '\n']).len()..]; format!("{}{end}", format!("{k} {v}").trim_end()) } else { l.into() }).collect(); let _ = std::fs::write(lock_file(), s);
}
fn waiting(t: &str) -> Vec<String> { field(t, WAITING).split(" | ").map(str::trim).filter(|s| !s.is_empty()).map(String::from).collect() }
pub struct Turn;
impl Drop for Turn { fn drop(&mut self) { release(); } }
/// Chờ tới lượt; giữ tới khi `Turn` bị bỏ. Phiên khác đang CHỜ được đi trước (bỏ qua nếu nằm im quá 20 phút).
pub fn gpu_turn(task: &str, minutes: usize) -> Option<Turn> {
    let name = std::env::var("GPU_LOCK_NAME").ok().map(|s| s.trim().to_string()).filter(|s| !s.is_empty())?; let read = || std::fs::read_to_string(lock_file()).ok(); let t = read()?;
    let me = format!("{name} — {task} (~{minutes} phút)"); let others = |t: &str| waiting(t).into_iter().filter(|e| !e.starts_with(&name)).collect::<Vec<_>>(); *NAME.lock().unwrap() = Some(name.clone());
    let mut q = others(&t); q.push(me.clone()); set(WAITING, &q.join(" | ")); let (mut seen, mut told) = (std::collections::HashMap::new(), false);
    loop {
        let t = read().unwrap_or_default(); let using = field(&t, USING); let k = others(&t).into_iter().filter(|e| seen.entry(e.clone()).or_insert_with(Instant::now).elapsed().as_secs() < 1200).count(); if using.is_empty() && k == 0 { break; }
        if !told { log(format!("GPU: chờ lượt (đang dùng: {}; nhường {k} phiên đang CHỜ)", if using.is_empty() { "-" } else { &using })); told = true; } std::thread::sleep(Duration::from_secs(20));
    }
    let d = now(); set(USING, &format!("{me}, bắt đầu {:02}:{:02} {:02}/{:02}", d.3, d.4, d.2, d.1)); set(WAITING, &others(&read().unwrap_or_default()).join(" | ")); log(format!("GPU: nhận lượt cho '{task}'")); Some(Turn)
}
/// Gỡ model rồi nhả khoá; gọi cả khi bấm Dừng.
pub fn release() {
    let Some(name) = NAME.lock().unwrap().take() else { return }; let t = std::fs::read_to_string(lock_file()).unwrap_or_default();
    if field(&t, USING).starts_with(&name) {
        // lệnh gỡ model tự mở VoiceStudio khi nó đang tắt, nên tắt rồi thì thôi
        if state(BASE) != State::Offline { if let Ok(mut k) = cmd("voicestudio").args(["models", "unload", "tts"]).stdout(Stdio::null()).stderr(Stdio::null()).spawn() { let t = Instant::now(); while t.elapsed().as_secs() < 10 && matches!(k.try_wait(), Ok(None)) { std::thread::sleep(Duration::from_millis(100)); } } }
        set(USING, ""); log("GPU: đã gỡ model và nhả khoá");
    }
    set(WAITING, &waiting(&t).into_iter().filter(|e| !e.starts_with(&name)).collect::<Vec<_>>().join(" | "));
}
/// Giờ máy: (năm, tháng, ngày, giờ, phút).
pub fn now() -> (u16, u16, u16, u16, u16) {
    #[link(name = "kernel32")] extern "system" { fn GetLocalTime(t: *mut [u16; 8]); } let mut t = [0u16; 8];
    // SAFETY: SYSTEMTIME là đúng 8 số u16 liền nhau, hàm chỉ ghi vào vùng đó
    unsafe { GetLocalTime(&mut t) }; (t[0], t[1], t[3], t[4], t[5])
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn dia_chi() { assert_eq!(host("http://127.0.0.1:3900/"), ("127.0.0.1".into(), 3900)); assert!(local("http://localhost:1") && !local("https://a.vn/v1")); assert_eq!(dub_base("http://127.0.0.1:23333"), BASE); }
    #[test] fn khoa_gpu() {
        let p = std::env::temp_dir().join("khoa_gpu_thu.md"); std::fs::write(&p, "luật CHỜ: x\r\n---\r\nĐANG DÙNG:\r\nCHỜ:\r\n").unwrap(); std::env::set_var("GPU_LOCK_FILE", &p); std::env::set_var("GPU_LOCK_NAME", "thu");
        let g = gpu_turn("việc", 1); let t = std::fs::read_to_string(&p).unwrap(); assert!(field(&t, USING).starts_with("thu — việc") && field(&t, WAITING).is_empty(), "{t}");
        *NAME.lock().unwrap() = None; drop(g); set(USING, ""); assert_eq!(std::fs::read_to_string(&p).unwrap(), "luật CHỜ: x\r\n---\r\nĐANG DÙNG:\r\nCHỜ:\r\n");
    }
}
