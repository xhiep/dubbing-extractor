//! Tải video bằng yt-dlp.exe (bản gốc: downloader/ytdlp_wrapper.py).
use crate::{net, proc::*};
use regex::Regex;
use serde_json::Value;
use std::path::{Path, PathBuf};
use std::process::Command;

const UA: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36";
const UA_PHONE: &str = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148";
fn re(p: &str) -> Regex { Regex::new(p).expect("INFALLIBLE: mẫu cố định") }
fn host(u: &str) -> String { u.split("://").nth(1).unwrap_or("").split(['/', '?', ':']).next().unwrap_or("").to_lowercase() }
/// Lấy link ra khỏi đoạn chữ dán vào ("【tên】 https://...") và đưa về dạng yt-dlp nhận ra.
fn tidy(text: &str) -> String {
    let t = text.trim(); let mut u = t.to_string();
    if let Some(m) = re(r"(?i)(?:https?://)?(?:[\w-]+\.)*(?:bilibili\.com|b23\.tv|bili2233\.cn)/[^\s\u{3000}\u{3010}\u{3011}]*").find(t) { u = m.as_str().trim_end_matches(['.', ',', ';', ')', ']', '}', '>', '"', '\'']).into(); if !u.to_lowercase().starts_with("http") { u = format!("https://{u}"); } }
    u
}
fn canonical(u: &str) -> String {
    if u.contains("douyin.com") { return re(r"[?&]modal_id=(\d+)").captures(u).map_or(u.into(), |c| format!("https://www.douyin.com/video/{}", &c[1])); }
    let u = re(r"(?i)(bilibili\.com)/(?:s|[a-z]{2,3}(?:-[a-z0-9]{2,8})?)/video/").replace(u, "$1/video/").into_owned(); if !["bilibili.com", "www.bilibili.com", "m.bilibili.com"].contains(&host(&u).as_str()) { return u; }
    let (path, query) = u.split_once('?').unwrap_or((&u, "")); let path = path.split('#').next().unwrap_or(""); let Some(i) = path.find("/video/") else { return u };
    // yt-dlp gửi link này làm Referer nên bỏ hết tham số theo dõi, chỉ giữ số tập và mốc giờ
    let q: Vec<&str> = query.split('#').next().unwrap_or("").split('&').filter(|x| x.starts_with("p=") || x.starts_with("t=")).filter(|x| x.len() > 2).collect(); format!("https://www.bilibili.com{}{}{}", &path[i..], if q.is_empty() { "" } else { "?" }, q.join("&"))
}
pub fn normalize(text: &str) -> String {
    let mut u = tidy(text); let h = host(&u); // link rút gọn: hỏi máy chủ link thật
    if ["b23.tv", "bili2233.cn"].contains(&h.as_str()) || h.contains("douyin.com") { if let Ok(r) = net::request(&u, None, "", 20) { u = r.url; } } canonical(&u)
}

fn cookies(kind: &str) -> R<Option<PathBuf>> {
    let p = root().join("cookies.txt"); let t = std::fs::read(&p).map(|b| String::from_utf8_lossy(&b).into_owned()).unwrap_or_default(); let has = |k: &[&str]| t.lines().any(|l| !l.starts_with('#') && k.iter().any(|k| l.contains(k)));
    match kind {
        "douyin" if t.is_empty() => Err("Douyin cần cookies.txt: mở douyin.com trên Chrome, dùng tiện ích \"Get cookies.txt LOCALLY\" xuất ra cookies.txt rồi đặt vào thư mục app.".into()),
        "douyin" => { if !has(&["douyin.com", "ttwid", "msToken"]) { log("⚠  cookies.txt không chứa cookie của douyin.com!"); } Ok(Some(p)) }
        "bilibili" if t.lines().next().is_some_and(|l| l.contains("HTTP Cookie File")) && has(&["SESSDATA", "bili_jct", "DedeUserID"]) => { log("->  Tìm thấy cookie đăng nhập Bilibili trong cookies.txt"); Ok(Some(p)) }
        "bilibili" => { log("⚠  cookies.txt không có cookie đăng nhập Bilibili."); Ok(None) }
        _ => Ok(None),
    }
}
fn explain(e: &str) -> String {
    if e.contains("BiliBili") && e.contains("HTTP Error 412") { return "Bilibili đang chặn (HTTP 412). Đăng nhập bilibili.com trên Chrome, xuất cookies.txt rồi ghi đè vào thư mục app".into(); }
    if e.to_lowercase().contains("fresh cookies") { return "Douyin báo cookies.txt hết hạn. Mở lại douyin.com, xuất cookies.txt mới rồi chạy lại".into(); }
    e.lines().rfind(|l| l.contains("ERROR:")).map_or_else(|| tail(e, 500), |l| l.trim().into())
}
/// Tải video + tiếng vào `work`; trả (video, tiếng mp3, tên phim).
pub fn download(text: &str, work: &Path) -> R<(PathBuf, PathBuf, String)> {
    let url = normalize(text); if url != text.trim() { log(format!("->  Chuyển về link chuẩn: {url}")); } let h = host(&url);
    let kind = if h.contains("douyin.com") { "douyin" } else if h.contains("bilibili.com") || h.contains("b23.tv") { "bilibili" } else { "" }; let jar = cookies(kind)?;
    let dl = |extra: &[&str]| -> Command {
        let own = root().join("bin/yt-dlp.exe"); let mut c = cmd(if own.exists() { own.as_os_str() } else { "yt-dlp".as_ref() }); c.env("PYTHONUTF8", "1").args(["--ignore-config", "--no-warnings", "--color", "never", "--encoding", "utf-8", "--retries", "5", "--user-agent", if kind == "douyin" { UA_PHONE } else { UA }]);
        let ff = root().join("bin/ffmpeg"); if ff.exists() { c.arg("--ffmpeg-location").arg(ff); } if let Some(j) = &jar { c.arg("--cookies").arg(j); }
        match kind {
            "douyin" => { c.args(["--referer", "https://www.douyin.com/", "--no-check-certificates", "--extractor-args", "douyin:download_video_params=pq=0&dr=0"]); }
            // máy chủ Bilibili trả 403 nếu xin cả tệp một lần: tải từng khúc 10 MB
            "bilibili" => { c.args(["--referer", "https://www.bilibili.com/", "--http-chunk-size", "10M", "-N", "1"]); } _ => {}
        }
        c.args(extra).arg("--").arg(&url); c
    };
    log("->  Đang lấy thông tin video..."); let (ok, out, err) = run_with(dl(&["-J"]), |_| {}).map_err(|e| format!("Không chạy được yt-dlp: {e}"))?; if !ok { return Err(explain(&err)); }
    let m: Value = serde_json::from_slice(&out).map_err(|_| "yt-dlp trả về thông tin không đọc được".to_string())?;
    if !kind.is_empty() && m["extractor_key"].as_str().unwrap_or("").eq_ignore_ascii_case("generic") { return Err(format!("Link này không phải trang video ({url}). Dùng link dạng https://www.bilibili.com/video/BV...")); }
    let title = m["title"].as_str().unwrap_or("video").to_string(); let d = m["duration"].as_f64().unwrap_or(0.0) as i64; log(format!("   {}", title.chars().take(60).collect::<String>())); log(format!("   {}:{:02}", d / 60, d % 60));
    // yt-dlp bỏ qua khi tệp đích đã có, nên tệp cũ còn sót sẽ biến thành video của phim mới
    for p in files(work, "raw_video").into_iter().chain(files(work, "audio_raw")) { std::fs::remove_file(&p).map_err(|e| format!("Không xoá được tệp tạm cũ {} ({e}). Đóng chương trình đang mở tệp này rồi thử lại", p.display()))?; }
    let get = |what: &str, extra: &[&str]| -> R<()> {
        let mut a = vec!["--newline", "--progress", "--progress-template", "download:@%(progress.downloaded_bytes)s/%(progress.total_bytes)s/%(progress.total_bytes_estimate)s/%(progress.speed)s"]; a.extend(extra); let mut last = -1.0;
        let (ok, err, _) = run_io(dl(&a), true, |l| {
            let Some(l) = l.trim().strip_prefix('@') else { return }; let v: Vec<f64> = l.split('/').map(|x| x.parse().unwrap_or(0.0)).collect(); let [done, t, est, speed] = v[..] else { return }; let t = if t > 0.0 { t } else { est }; if t <= 0.0 { return; }
            let p = (done / t * 100.0).min(100.0); if (p >= 100.0 && last < 100.0) || p - last >= 1.0 || p < last { last = p; let m = 1048576.0; log(format!("-> {what}: {p:.1}% [{:.1}/{:.1} MB] {:.1} MB/s", done / m, t / m, speed / m)); }
        })?;
        if ok { Ok(()) } else { Err(explain(&String::from_utf8_lossy(&err))) }
    };
    log("->  Tải VIDEO chất lượng cao nhất..."); let target = work.join("raw_video.mp4").to_string_lossy().into_owned(); let best = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best";
    get("Tải video", &["-f", &if kind == "bilibili" { format!("bestvideo[vcodec^=avc1][ext=mp4]+bestaudio[ext=m4a]/{best}") } else { best.into() }, "--merge-output-format", "mp4", "-o", &target])?;
    let video = files(work, "raw_video").into_iter().next().ok_or("Không tìm thấy tệp video sau khi tải")?; log(format!("✓  Video: {:.1} MB", crate::media::mb(&video)));
    log("->  Tải AUDIO gốc (mp3)..."); let raw = work.join("audio_raw.%(ext)s").to_string_lossy().into_owned(); get("Tải audio", &["-f", "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", "192K", "-o", &raw])?;
    let audio = work.join("audio_goc.mp3"); let a = files(work, "audio_raw").into_iter().next().ok_or("Không tìm thấy tệp tiếng sau khi tải")?; std::fs::rename(&a, &audio).map_err(|e| format!("Không ghi được {}: {e}", audio.display()))?; Ok((video, audio, title))
}
fn files(d: &Path, prefix: &str) -> Vec<PathBuf> { let mut v: Vec<PathBuf> = std::fs::read_dir(d).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| p.is_file() && p.file_name().is_some_and(|n| n.to_string_lossy().starts_with(prefix))).collect(); v.sort(); v }

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn link() {
        let f = |s: &str| canonical(&tidy(s));
        assert_eq!(f("【tên】 https://www.bilibili.com/zh-Hans/video/BV1x/?vd_source=ab&p=2&spm=1"), "https://www.bilibili.com/video/BV1x/?p=2"); assert_eq!(f("bilibili.com/video/BV1x"), "https://www.bilibili.com/video/BV1x");
        assert_eq!(f("https://www.douyin.com/user/a?modal_id=123"), "https://www.douyin.com/video/123"); assert_eq!(f("https://youtu.be/ab?t=3"), "https://youtu.be/ab?t=3");
    }
}
