//! Xem khung hình và phát thử: ffmpeg giải mã ra RGBA qua ống, tiếng trộn ra một tệp WAV rồi phát bằng Windows.
use crate::work::NO_WINDOW;
use dub_core::model::Project;
use eframe::egui;
use std::io::Read;
use std::os::windows::{ffi::OsStrExt, process::CommandExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{atomic::{AtomicU64, Ordering::SeqCst}, mpsc, Arc};
use std::time::{Duration, Instant};

const FPS: u32 = 15;
/// shortcut: mỗi lần phát thử tối đa 60 giây, nâng lên phát liên tục khi có bộ trộn chạy trực tiếp.
pub const SPAN_MS: i64 = 60_000;

pub enum Ev { Frame(egui::ColorImage), Started(Instant), Err(String) }
pub struct Player { pub ffmpeg: PathBuf, cache: PathBuf, turn: Arc<AtomicU64>, tx: mpsc::Sender<(u64, Ev)>, rx: mpsc::Receiver<(u64, Ev)>, pub tex: Option<egui::TextureHandle>, /** (mốc phim, lúc bắt đầu, độ dài) */ pub playing: Option<(i64, Option<Instant>, i64)> }

fn ff(ffmpeg: &Path) -> Command { let mut c = Command::new(ffmpeg); c.args(["-v", "error", "-nostdin"]).creation_flags(NO_WINDOW).stdin(Stdio::null()); c }
/// Khung vừa trong 960x540, cạnh chẵn, giữ tỉ lệ.
fn fit((w, h): (u32, u32)) -> (u32, u32) { let k = (960.0 / w as f64).min(540.0 / h as f64).min(1.0); let e = |v: u32| ((v as f64 * k / 2.0).round() as u32 * 2).max(2); (e(w), e(h)) }

impl Player {
    pub fn new(root: &Path) -> Player { let (tx, rx) = mpsc::channel(); Player { ffmpeg: root.join("bin/ffmpeg/ffmpeg.exe"), cache: root.join("output/_preview_cache"), turn: Default::default(), tx, rx, tex: None, playing: None } }
    /// Kích thước khung hình; None nếu không đọc được.
    pub fn dims(&self, video: &Path) -> Option<(u32, u32)> {
        let o = Command::new(self.ffmpeg.with_file_name("ffprobe.exe")).args(["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0"]).arg(video).creation_flags(NO_WINDOW).output().ok()?;
        let s = String::from_utf8_lossy(&o.stdout); let mut p = s.trim().split(','); Some((p.next()?.parse().ok()?, p.next()?.trim().parse().ok()?))
    }
    /// Lấy một khung; yêu cầu mới hơn thì bỏ khung cũ.
    pub fn seek(&mut self, video: &Path, dims: (u32, u32), ms: i64, ctx: &egui::Context) {
        self.stop(); let my = self.turn.load(SeqCst);
        let (turn, tx, ctx, (w, h)) = (self.turn.clone(), self.tx.clone(), ctx.clone(), fit(dims));
        let mut c = ff(&self.ffmpeg); c.args(["-ss", &sec(ms), "-i"]).arg(video).args(["-frames:v", "1", "-vf", &format!("scale={w}:{h}"), "-f", "rawvideo", "-pix_fmt", "rgba", "-"]);
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(60)); if turn.load(SeqCst) != my { return; } // đang kéo vạch: đợi dừng tay
            let Ok(o) = c.output() else { return }; if o.stdout.len() == (w * h * 4) as usize { let _ = tx.send((my, Ev::Frame(egui::ColorImage::from_rgba_unmultiplied([w as usize, h as usize], &o.stdout)))); ctx.request_repaint(); }
        });
    }
    pub fn stop(&mut self) { self.turn.fetch_add(1, SeqCst); if self.playing.take().is_some() { sound(None); } }
    pub fn play(&mut self, dir: &Path, video: &Path, dims: (u32, u32), p: &Project, from: i64, ctx: &egui::Context) {
        self.stop(); let my = self.turn.load(SeqCst); let len = SPAN_MS.min(p.duration_ms(0) - from).max(1000); self.playing = Some((from, None, len));
        let _ = std::fs::create_dir_all(&self.cache); let wav = self.cache.join(format!("rust_phat_{}.wav", my % 2));
        let mut mix = mix_cmd(&self.ffmpeg, dir, p, from, len); mix.arg("-y").arg(&wav).stderr(Stdio::piped());
        let (turn, tx, ctx, (w, h)) = (self.turn.clone(), self.tx.clone(), ctx.clone(), fit(dims));
        let mut vid = ff(&self.ffmpeg); vid.args(["-ss", &sec(from), "-t", &sec(len), "-i"]).arg(video).args(["-an", "-vf", &format!("fps={FPS},scale={w}:{h}"), "-f", "rawvideo", "-pix_fmt", "rgba", "-"]).stdout(Stdio::piped()).stderr(Stdio::null());
        std::thread::spawn(move || {
            let send = |e| { let _ = tx.send((my, e)); ctx.request_repaint(); };
            let kid = vid.spawn();
            match mix.output() { Err(e) => return send(Ev::Err(format!("Không trộn được tiếng: {e}"))), Ok(o) if !o.status.success() => return send(Ev::Err(format!("Không trộn được tiếng: {}", String::from_utf8_lossy(&o.stderr).lines().last().unwrap_or("")))), _ => {} }
            let Ok(mut kid) = kid else { return send(Ev::Err("Không đọc được hình.".into())) };
            if turn.load(SeqCst) == my { sound(Some(&wav)); let t0 = Instant::now(); send(Ev::Started(t0));
                if let Some(mut out) = kid.stdout.take() {
                    let mut b = vec![0; (w * h * 4) as usize]; let mut n = 0u32;
                    while turn.load(SeqCst) == my && out.read_exact(&mut b).is_ok() {
                        let at = Duration::from_secs_f64(n as f64 / FPS as f64); let now = t0.elapsed(); n += 1;
                        if now > at + Duration::from_millis(120) { continue; } // hình chậm hơn tiếng: bỏ khung
                        std::thread::sleep(at.saturating_sub(now)); send(Ev::Frame(egui::ColorImage::from_rgba_unmultiplied([w as usize, h as usize], &b)));
                    }
                } }
            let _ = kid.kill(); let _ = kid.wait();
        });
    }
    /// Nhận khung mới; trả vị trí đang phát.
    pub fn poll(&mut self, ctx: &egui::Context) -> (Option<i64>, Option<String>) {
        let mut err = None;
        while let Ok((n, e)) = self.rx.try_recv() {
            if n != self.turn.load(SeqCst) { continue; }
            match e {
                Ev::Frame(i) => match &mut self.tex { Some(t) => t.set(i, egui::TextureOptions::LINEAR), None => self.tex = Some(ctx.load_texture("khung", i, egui::TextureOptions::LINEAR)) },
                Ev::Started(t) => if let Some(p) = &mut self.playing { p.1 = Some(t); },
                Ev::Err(t) => err = Some(t),
            }
        }
        if err.is_some() { self.stop(); }
        let Some((from, Some(t), len)) = self.playing else { return (None, err) };
        let at = t.elapsed().as_millis() as i64; if at >= len { self.stop(); } else { ctx.request_repaint_after(Duration::from_millis(33)); }
        (Some(from + at.min(len)), err)
    }
    /// Nghe một tệp tiếng.
    pub fn listen(&mut self, wav: &Path) { self.stop(); sound(Some(wav)); }
}
impl Drop for Player { fn drop(&mut self) { self.stop(); } }

fn sec(ms: i64) -> String { format!("{:.3}", ms.max(0) as f64 / 1000.0) }
/// Trộn đoạn [from, from+len) đúng như lúc xuất: giọng Việt theo tốc độ và cắt đầu/đuôi, cộng tiếng gốc và nhạc nền theo mức đã đặt.
fn mix_cmd(ffmpeg: &Path, dir: &Path, p: &Project, from: i64, len: i64) -> Command {
    let mut c = ff(ffmpeg); let (mut f, mut n) = (String::new(), 0); let end = from + len;
    for (_, file, music) in crate::wave::stems(dir) { let v = if music { p.music_volume } else { p.source_volume }; if v > 0.0 { c.args(["-ss", &sec(from), "-t", &sec(len), "-i"]).arg(dir.join(file)); f += &format!("[{n}:a]aresample=48000,aformat=channel_layouts=stereo,volume={v:.3}[a{n}];"); n += 1; } }
    let any_solo = p.tracks.iter().any(|t| t.solo);
    for t in p.tracks.iter().filter(|t| !t.mute && (!any_solo || t.solo)) { for k in &t.clips {
        let wav = dir.join("dub_segments").join(&k.raw_audio); if k.mute || k.end_ms() <= from || k.start_ms >= end || !wav.is_file() { continue; }
        let skip = (from - k.start_ms).max(0); let at = k.trim_in_ms + (skip as f64 * k.speed) as i64; let left = k.raw_duration_ms - k.trim_out_ms - at; if left <= 0 { continue; }
        c.args(["-ss", &sec(at), "-t", &sec(left), "-i"]).arg(wav);
        // atempo chỉ nhận 0,5–100: tốc độ thấp hơn thì nối hai lần
        let tempo = if k.speed < 0.5 { format!("atempo=0.5,atempo={:.4}", (k.speed / 0.5).max(0.5)) } else { format!("atempo={:.4}", k.speed) };
        f += &format!("[{n}:a]aresample=48000,aformat=channel_layouts=stereo,{tempo},volume={:.3},adelay={}:all=1[a{n}];", k.volume * p.dub_volume, (k.start_ms - from).max(0)); n += 1;
    } }
    if n == 0 { c.args(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]); f += "[0:a]anull[m]"; } else { for i in 0..n { f += &format!("[a{i}]"); } f += &format!("amix=inputs={n}:normalize=0,alimiter=limit=0.95:level=0,apad[m]"); }
    c.args(["-filter_complex", &f, "-map", "[m]", "-t", &sec(len), "-ar", "48000", "-c:a", "pcm_s16le"]); c
}

#[link(name = "winmm")]
extern "system" { fn PlaySoundW(name: *const u16, module: *mut core::ffi::c_void, flags: u32) -> i32; }
fn sound(p: Option<&Path>) {
    const ASYNC: u32 = 1; const NODEFAULT: u32 = 2; const FILENAME: u32 = 0x20000;
    let w: Option<Vec<u16>> = p.map(|p| p.as_os_str().encode_wide().chain([0]).collect());
    // SAFETY: chuỗi UTF-16 kết thúc bằng 0 còn sống hết lời gọi (PlaySound chép tên tệp); null nghĩa là ngừng phát.
    unsafe { PlaySoundW(w.as_ref().map_or(std::ptr::null(), |v| v.as_ptr()), std::ptr::null_mut(), ASYNC | NODEFAULT | FILENAME); }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn tron_mot_doan_that() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../.."); let Some(j) = dub_core::jobs::list(&root.join("output")).into_iter().find(|j| j.dir.join("dub_timeline.json").exists()) else { return };
        let p = Project::load(&j.dir.join("dub_timeline.json")).unwrap(); let k = &p.dub().clips[0]; let out = std::env::temp_dir().join(format!("tron{}.wav", std::process::id()));
        let o = mix_cmd(&root.join("bin/ffmpeg/ffmpeg.exe"), &j.dir, &p, k.start_ms, 3000).arg("-y").arg(&out).output().unwrap(); assert!(o.status.success(), "{}", String::from_utf8_lossy(&o.stderr));
        let b = std::fs::read(&out).unwrap(); std::fs::remove_file(&out).unwrap(); assert!((b.len() as i64 - 3 * 48000 * 4).abs() < 5000, "{}", b.len()); // 3 giây, 2 kênh 16 bit
        assert!(b[100..].chunks_exact(2).any(|s| i16::from_le_bytes([s[0], s[1]]).unsigned_abs() > 500));
    }
}
