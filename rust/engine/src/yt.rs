//! Kênh YouTube qua Data API v3 (bản gốc: .xhsub/yt_upload.py, tools/{yt_pl,ytdup,dat_thumb,doi_tieu_de}.py). Không bao giờ in khoá hay token.
use crate::{net::{call, enc, header, Reply}, proc::*};
use serde_json::{json, Value};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

const API: &str = "https://www.googleapis.com/youtube/v3/";
const UPLOAD: &str = "https://www.googleapis.com/upload/youtube/v3/";
const CHUNK: u64 = 64 << 20; // bội của 256 KB như Google yêu cầu
const SCOPES: &str = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube https://www.googleapis.com/auth/youtube.force-ssl";

fn home() -> PathBuf { Path::new(&std::env::var("USERPROFILE").unwrap_or_default()).join(".xhsub") }
fn read(p: &Path) -> R<Value> { serde_json::from_str(&std::fs::read_to_string(p).map_err(|e| format!("Không đọc được {}: {e}", p.display()))?).map_err(|e| format!("{} hỏng: {e}", p.display())) }
fn form(v: &[(&str, &str)]) -> Vec<u8> { v.iter().map(|(k, v)| format!("{k}={}", enc(v))).collect::<Vec<_>>().join("&").into_bytes() }
fn why(r: &Reply) -> String { let v = r.json().unwrap_or(Value::Null); v["error"]["message"].as_str().or(v["error_description"].as_str()).map_or_else(|| r.text(), String::from) }
fn s<'a>(v: &'a Value, k: &str) -> &'a str { v.pointer(k).and_then(Value::as_str).unwrap_or("") }
fn ask_token(url: &str, f: &[(&str, &str)]) -> R<Value> { let r = call("POST", url, &[("Content-Type", "application/x-www-form-urlencoded")], &form(f), 60)?.0; if r.status == 200 { r.json() } else { Err(format!("Google từ chối đăng nhập (HTTP {}): {}", r.status, why(&r))) } }

pub struct Yt { token: String }
impl Yt {
    /// Mỗi lần chạy xin token mới từ refresh_token; không ghi lại token.json.
    pub fn login() -> R<Yt> {
        let t = read(&home().join("token.json")).map_err(|e| format!("{e}. Chạy: dub-engine yt auth"))?;
        let v = ask_token(s(&t, "/token_uri"), &[("client_id", s(&t, "/client_id")), ("client_secret", s(&t, "/client_secret")), ("refresh_token", s(&t, "/refresh_token")), ("grant_type", "refresh_token")]).map_err(|e| format!("{e}. Có thể cần đăng nhập lại: dub-engine yt auth"))?;
        Ok(Yt { token: s(&v, "/access_token").into() })
    }
    fn send(&self, m: &str, url: &str, kind: &str, body: &[u8], secs: u64) -> R<Value> {
        let r = call(m, url, &[("Authorization", &format!("Bearer {}", self.token)), ("Content-Type", kind)], body, secs)?.0;
        if r.status >= 400 { return Err(format!("YouTube trả HTTP {}: {}", r.status, why(&r))); } if r.body.is_empty() { Ok(Value::Null) } else { r.json() }
    }
    fn get(&self, what: &str, q: &[(&str, &str)]) -> R<Value> { self.send("GET", &format!("{API}{what}?{}", String::from_utf8_lossy(&form(q))), "application/json", &[], 60) }
    fn write(&self, m: &str, what: &str, part: &str, body: &Value) -> R<Value> { self.send(m, &format!("{API}{what}?part={}", enc(part)), "application/json; charset=utf-8", body.to_string().as_bytes(), 60) }
    /// Mọi trang của một danh sách.
    fn pages(&self, what: &str, q: &[(&str, &str)]) -> R<Vec<Value>> {
        let (mut all, mut next) = (vec![], String::new());
        loop { let mut q = q.to_vec(); if !next.is_empty() { q.push(("pageToken", &next)); } let v = self.get(what, &q)?; all.extend(v["items"].as_array().into_iter().flatten().cloned()); next = s(&v, "/nextPageToken").into(); if next.is_empty() { return Ok(all); } }
    }
    fn one(&self, what: &str, q: &[(&str, &str)]) -> R<Value> { self.get(what, q)?["items"].get(0).cloned().ok_or_else(|| "Không tìm thấy trên kênh.".into()) }
    fn add(&self, list: &str, video: &str) -> R<()> { self.write("POST", "playlistItems", "snippet", &json!({"snippet": {"playlistId": list, "resourceId": {"kind": "youtube#video", "videoId": video}}})).map(|_| ()) }
    fn thumb(&self, video: &str, img: &Path) -> R<()> {
        let b = std::fs::read(img).map_err(|e| format!("Không đọc được {}: {e}", img.display()))?; if b.len() > 2 << 20 { return Err(format!("Ảnh bìa {} quá 2 MB, YouTube không nhận.", img.display())); }
        self.send("POST", &format!("{UPLOAD}thumbnails/set?videoId={}&uploadType=media", enc(video)), if b.starts_with(b"\x89PNG") { "image/png" } else { "image/jpeg" }, &b, 180).map(|_| ())
    }

    /// Đăng phim theo tệp mô tả JSON; mặc định riêng tư. Trả mã video.
    pub fn upload(&mut self, m: &Value) -> R<String> {
        let g = |k: &str| m[k].as_str().unwrap_or(""); let title = g("title"); if title.is_empty() || title.chars().count() > 100 { return Err(format!("Tiêu đề phải từ 1 đến 100 chữ (đang {}).", title.chars().count())); }
        let (desc, img) = (g("description"), g("thumbnail")); if desc.len() > 5000 { return Err(format!("Mô tả dài {} byte, quá giới hạn 5000.", desc.len())); }
        let file = Path::new(g("video")); let mut f = std::fs::File::open(file).map_err(|e| format!("Không mở được {}: {e}", file.display()))?; let total = f.metadata().map_err(|e| e.to_string())?.len(); if total == 0 { return Err("Tệp phim rỗng.".into()); }
        for p in [img, g("captions")] { if !p.is_empty() && !Path::new(p).is_file() { return Err(format!("Không thấy {p}")); } }
        let lang = if g("language").is_empty() { "vi" } else { g("language") }; let or = |k: &str, d: &str| m[k].as_str().map(String::from).or_else(|| m[k].as_i64().map(|n| n.to_string())).unwrap_or(d.into());
        let mut st = json!({"privacyStatus": or("privacy", "private"), "selfDeclaredMadeForKids": m["made_for_kids"] == true, "embeddable": true}); if m["synthetic"] == true { st["containsSyntheticMedia"] = json!(true); }
        if !g("publish_at").is_empty() { st["privacyStatus"] = json!("private"); st["publishAt"] = m["publish_at"].clone(); }
        let body = json!({"snippet": {"title": title, "description": desc, "tags": m["tags"].as_array().cloned().unwrap_or_default(), "categoryId": or("category_id", "1"), "defaultLanguage": lang, "defaultAudioLanguage": lang}, "status": st});
        // phiên tải sống một tuần: lưu lại để lần sau chạy đúng lệnh này là tải tiếp
        let mark = PathBuf::from(format!("{}.dang-tai.json", file.display())); let same = json!([total, body]); let old = read(&mark).ok().filter(|v| v["cua"] == same).map(|v| s(&v, "/to").to_string());
        let resume = old.is_some(); let to = match old { Some(t) => { log("Có phiên tải dở, tải tiếp."); t } None => { let t = self.begin(&body, total)?; dub_core::write_atomic(&mark, &json!({"cua": same, "to": t}).to_string()).map_err(|e| format!("Không ghi được {}: {e}", mark.display()))?; t } };
        log(format!("Bắt đầu tải lên: {} ({:.2} GB)", file.file_name().unwrap_or_default().to_string_lossy(), total as f64 / 1e9)); let id = self.push(&to, &mut f, total, resume).inspect_err(|e| if e.contains("HTTP 4") { let _ = std::fs::remove_file(&mark); })?; let _ = std::fs::remove_file(&mark);
        if id.is_empty() { return Err("YouTube nhận phim nhưng không trả mã video; kiểm tra trong Studio trước khi tải lại.".into()); } log(format!("Đã tải lên: https://youtu.be/{id}"));
        // phim đã lên rồi: việc phụ hỏng chỉ báo, không để người dùng tải lại cả phim
        let say = |what: &str, r: R<()>| log(match r { Ok(()) => format!("Đã {what}"), Err(e) => format!("⚠  Chưa {what} được: {e}") });
        if !img.is_empty() { say("đặt ảnh bìa", self.thumb(&id, Path::new(img))); } if !g("captions").is_empty() { say("tải phụ đề", self.captions(&id, lang, Path::new(g("captions")))); }
        for l in m["playlist_id"].as_str().into_iter().chain(m["playlist_ids"].as_array().into_iter().flatten().filter_map(Value::as_str)) { say(&format!("thêm vào danh sách phát {l}"), self.add(l, &id)); }
        Ok(id)
    }
    /// Mở phiên tải nối tiếp, chưa gửi byte phim nào.
    fn begin(&self, body: &Value, total: u64) -> R<String> {
        let (r, h) = call("POST", &format!("{UPLOAD}videos?uploadType=resumable&part=snippet%2Cstatus"), &[("Authorization", &format!("Bearer {}", self.token)), ("Content-Type", "application/json; charset=utf-8"), ("X-Upload-Content-Type", "video/mp4"), ("X-Upload-Content-Length", &total.to_string())], body.to_string().as_bytes(), 60)?;
        if r.status != 200 { return Err(format!("YouTube không nhận phim (HTTP {}): {}", r.status, why(&r))); } header(&h, "location").map(String::from).ok_or("YouTube không cho địa chỉ tải lên.".into())
    }
    /// Gửi phim từng đoạn; rớt mạng thì hỏi lại chỗ đã nhận rồi gửi tiếp. Trả mã video.
    fn push(&mut self, to: &str, f: &mut std::fs::File, total: u64, resume: bool) -> R<String> {
        let (mut at, mut fail, mut pct, mut ask) = (0u64, 0u32, 0, resume);
        loop {
            // sau lỗi thì hỏi máy chủ đã nhận tới đâu rồi mới gửi tiếp
            let (range, buf) = if ask { (format!("bytes */{total}"), vec![]) } else { let mut b = vec![0; CHUNK.min(total - at) as usize]; f.seek(SeekFrom::Start(at)).and_then(|_| f.read_exact(&mut b)).map_err(|e| format!("Không đọc được phim: {e}"))?; (format!("bytes {at}-{}/{total}", at + b.len() as u64 - 1), b) };
            let e = match call("PUT", to, &[("Authorization", &format!("Bearer {}", self.token)), ("Content-Type", "video/mp4"), ("Content-Range", &range)], &buf, 1800) {
                Ok((r, _)) if matches!(r.status, 200 | 201) => return Ok(s(&r.json()?, "/id").to_string()),
                Ok((r, h)) if r.status == 308 => {
                    let now = received(header(&h, "range")); if now > at { fail = 0; } at = now; ask = false; let p = at * 100 / total; if p > pct { pct = p; log(format!("  tải lên {p}%")); } continue;
                }
                Ok((r, _)) if r.status == 401 && fail < 20 => { self.token = Yt::login()?.token; "token hết hạn, đã xin lại".into() }
                Ok((r, _)) if r.status < 500 && r.status != 429 => return Err(format!("YouTube dừng nhận phim (HTTP {}): {}", r.status, why(&r))),
                Ok((r, _)) => format!("HTTP {}", r.status), Err(e) => e,
            };
            fail += 1; if fail > 20 { return Err(format!("Tải lên hỏng sau 20 lần thử, chạy lại lệnh này để tải tiếp: {e}")); } log(format!("! {e}; thử lại lần {fail}")); ask = true; std::thread::sleep(Duration::from_secs(1 << fail.min(8)));
        }
    }
    fn captions(&self, id: &str, lang: &str, p: &Path) -> R<()> {
        let f = std::fs::read(p).map_err(|e| e.to_string())?; let b = "dub-engine-ranh-gioi-7f3a"; let m = json!({"snippet": {"videoId": id, "language": lang, "name": "Tiếng Việt", "isDraft": false}});
        let mut body = format!("--{b}\r\nContent-Type: application/json; charset=utf-8\r\n\r\n{m}\r\n--{b}\r\nContent-Type: application/octet-stream\r\n\r\n").into_bytes(); body.extend(f); body.extend(format!("\r\n--{b}--").bytes());
        self.send("POST", &format!("{UPLOAD}captions?part=snippet&uploadType=multipart"), &format!("multipart/related; boundary={b}"), &body, 180).map(|_| ())
    }
    fn mine(&self) -> R<Vec<Value>> {
        let ch = self.one("channels", &[("part", "contentDetails"), ("mine", "true")])?; let up = s(&ch, "/contentDetails/relatedPlaylists/uploads"); let ids: Vec<String> = self.pages("playlistItems", &[("part", "contentDetails"), ("playlistId", up), ("maxResults", "50")])?.iter().map(|i| s(i, "/contentDetails/videoId").into()).collect();
        let mut v = vec![]; for k in ids.chunks(50) { v.extend(self.get("videos", &[("part", "snippet,contentDetails,status,statistics"), ("id", &k.join(","))])?["items"].as_array().into_iter().flatten().cloned()); } Ok(v)
    }
    fn set_privacy(&self, id: &str, to: &str) -> R<()> {
        if !matches!(to, "public" | "private" | "unlisted") { return Err(format!("Trạng thái lạ: {to}")); }
        let mut st = self.one("videos", &[("part", "status"), ("id", id)])?["status"].clone(); st["privacyStatus"] = json!(to); if to != "private" { if let Some(m) = st.as_object_mut() { m.remove("publishAt"); } } self.write("PUT", "videos", "status", &json!({"id": id, "status": st})).map(|_| ())
    }
    fn rename(&self, id: &str, title: &str) -> R<()> {
        if title.is_empty() || title.chars().count() > 100 || title.contains(['<', '>']) { return Err("Tiêu đề phải từ 1 đến 100 chữ, không có < >.".into()); }
        let v = self.one("videos", &[("part", "snippet"), ("id", id)])?; let mut n = json!({"title": title}); for k in ["description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage"] { if let Some(x) = v["snippet"].get(k) { n[k] = x.clone(); } } self.write("PUT", "videos", "snippet", &json!({"id": id, "snippet": n})).map(|_| ())
    }
    /// Phim dài tiếng Việt đã có trên YouTube theo từ khoá: (lượt xem, kênh, tiêu đề, mã).
    fn search(&self, q: &str) -> R<Vec<(u64, String, String, String)>> {
        let r = self.get("search", &[("part", "snippet"), ("q", q), ("type", "video"), ("maxResults", "5"), ("regionCode", "VN"), ("relevanceLanguage", "vi"), ("videoDuration", "long")])?; let ids: Vec<&str> = r["items"].as_array().into_iter().flatten().map(|i| s(i, "/id/videoId")).collect(); if ids.is_empty() { return Ok(vec![]); }
        Ok(self.get("videos", &[("part", "snippet,statistics"), ("id", &ids.join(","))])?["items"].as_array().into_iter().flatten().map(|v| (s(v, "/statistics/viewCount").parse().unwrap_or(0), s(v, "/snippet/channelTitle").into(), s(v, "/snippet/title").into(), s(v, "/id").into())).collect())
    }
    /// Đưa donate.txt vào cuối mô tả kênh. Có số tài khoản nên người dùng tự chạy.
    fn donate(&self) -> R<()> {
        let t = [PathBuf::from("E:/dubbing-extractor/tiktok_films/donate.txt"), home().join("donate.txt")].iter().find_map(|p| std::fs::read_to_string(p).ok()).ok_or("Không thấy donate.txt")?; let foot = t.lines().map(str::trim_end).filter(|l| !l.trim().is_empty() && !l.trim_start().starts_with('#')).collect::<Vec<_>>().join("\n"); if foot.is_empty() { return Err("donate.txt chưa có dòng nào.".into()); }
        let mut c = self.one("channels", &[("part", "brandingSettings,localizations"), ("mine", "true")])?; let old = s(&c, "/brandingSettings/channel/description").to_string(); if old.contains(&foot) { log("Mô tả kênh đã có sẵn phần ủng hộ."); return Ok(()); }
        let new = format!("{}\n\n{foot}", old.trim_end()); if new.chars().count() > 1000 { return Err(format!("Mô tả kênh sẽ dài {} chữ, quá giới hạn 1000. Chưa sửa gì.", new.chars().count())); }
        // gửi lại nguyên brandingSettings: thiếu trường nào YouTube xoá trường đó
        c["brandingSettings"]["channel"]["description"] = json!(new); self.write("PUT", "channels", "brandingSettings", &json!({"id": c["id"], "brandingSettings": c["brandingSettings"]}))?;
        if let Some(l) = c["localizations"].as_object_mut().filter(|l| !l.is_empty()) { for x in l.values_mut() { if s(x, "/description").trim() == old.trim() { x["description"] = json!(new); } } let l = json!(l); self.write("PUT", "channels", "localizations", &json!({"id": c["id"], "localizations": l}))?; }
        log("Đã đưa phần ủng hộ vào mô tả kênh."); Ok(())
    }
}
/// `Range: bytes=0-N` → đã nhận N+1 byte; không có thì chưa nhận gì.
fn received(range: Option<&str>) -> u64 { range.and_then(|r| r.rsplit('-').next()?.trim().parse::<u64>().ok()).map_or(0, |n| n + 1) }

/// Đăng nhập Google một lần bằng trình duyệt, lưu token.json.
fn auth() -> R<()> {
    let c = read(&home().join("client_secret.json"))?; let c = &c["installed"]; let l = std::net::TcpListener::bind("127.0.0.1:0").map_err(|e| e.to_string())?; let back = format!("http://localhost:{}/", l.local_addr().map_err(|e| e.to_string())?.port());
    let state = sha1_smol::Sha1::from(format!("{:?}{:?}{}", std::time::SystemTime::now(), std::time::Instant::now(), std::process::id())).digest().to_string();
    println!("Mở địa chỉ này trong Chrome hồ sơ vietsub rồi bấm Cho phép:\n{}?{}", s(c, "/auth_uri"), String::from_utf8_lossy(&form(&[("client_id", s(c, "/client_id")), ("redirect_uri", &back), ("response_type", "code"), ("scope", SCOPES), ("access_type", "offline"), ("prompt", "consent"), ("state", &state)])));
    let code = loop {
        let (mut k, _) = l.accept().map_err(|e| e.to_string())?; let mut b = [0u8; 8192]; let n = k.read(&mut b).unwrap_or(0); let q = String::from_utf8_lossy(&b[..n]).split_whitespace().nth(1).unwrap_or("").to_string();
        let arg = |n: &str| q.split(['?', '&']).find_map(|x| x.strip_prefix(&format!("{n}="))).map(unescape); let ok = arg("state").as_deref() == Some(&state);
        let _ = k.write_all("HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\nConnection: close\r\n\r\nXong, quay lại cửa sổ lệnh.".as_bytes()); if !ok { continue; }
        break arg("code").ok_or_else(|| format!("Google không cho phép: {}", arg("error").unwrap_or_default()))?;
    };
    let v = ask_token(s(c, "/token_uri"), &[("client_id", s(c, "/client_id")), ("client_secret", s(c, "/client_secret")), ("code", &code), ("redirect_uri", &back), ("grant_type", "authorization_code")])?; if s(&v, "/refresh_token").is_empty() { return Err("Google không trả refresh_token.".into()); }
    let t = json!({"token": v["access_token"], "refresh_token": v["refresh_token"], "token_uri": c["token_uri"], "client_id": c["client_id"], "client_secret": c["client_secret"], "scopes": SCOPES.split(' ').collect::<Vec<_>>()});
    dub_core::write_atomic(&home().join("token.json"), &t.to_string()).map_err(|e| format!("Không ghi được token.json: {e}"))?; log("Đã đăng nhập."); Ok(())
}
fn unescape(t: &str) -> String { let b = t.as_bytes(); let (mut o, mut i) = (vec![], 0); while i < b.len() { match (b[i], b.get(i + 1..i + 3).and_then(|h| u8::from_str_radix(std::str::from_utf8(h).ok()?, 16).ok())) { (b'%', Some(x)) => { o.push(x); i += 3; } (x, _) => { o.push(x); i += 1; } } } String::from_utf8_lossy(&o).into_owned() }

pub fn main(a: &[&str]) -> R<()> {
    if a == ["auth"] { return auth(); } let mut y = Yt::login()?;
    match a {
        ["whoami"] => { let c = y.one("channels", &[("part", "snippet"), ("mine", "true")])?; println!("{} ({}) {}", s(&c, "/snippet/title"), s(&c, "/id"), s(&c, "/snippet/customUrl")); }
        ["upload", f] => { y.upload(&read(Path::new(f))?)?; }
        ["list"] => for p in y.pages("playlists", &[("part", "snippet,contentDetails,status"), ("mine", "true"), ("maxResults", "50")])? { println!("{} | {} | {} | {}", s(&p, "/id"), s(&p, "/snippet/title"), p["contentDetails"]["itemCount"], s(&p, "/status/privacyStatus")); },
        ["items", l] => for i in y.pages("playlistItems", &[("part", "contentDetails"), ("playlistId", l), ("maxResults", "50")])? { println!("{}", s(&i, "/contentDetails/videoId")); },
        ["videos"] => for v in y.mine()? { println!("{} | {} | {} | {} | {}", s(&v, "/id"), s(&v, "/contentDetails/duration"), s(&v, "/status/privacyStatus"), s(&v, "/statistics/viewCount"), s(&v, "/snippet/title")); },
        ["create", t, d, p] => println!("{}", s(&y.write("POST", "playlists", "snippet,status", &json!({"snippet": {"title": t, "description": d, "defaultLanguage": "vi"}, "status": {"privacyStatus": p}}))?, "/id")),
        ["add", l, v @ ..] if !v.is_empty() => for v in v { y.add(l, v)?; println!("đã thêm {v}"); },
        ["privacy", id, to] => { let mut p = y.one("playlists", &[("part", "snippet,status"), ("id", id)])?; p["status"]["privacyStatus"] = json!(to); y.write("PUT", "playlists", "snippet,status", &json!({"id": p["id"], "snippet": p["snippet"], "status": p["status"]}))?; println!("{id} -> {to}"); }
        ["vprivacy", id, to] => { y.set_privacy(id, to)?; println!("{id} -> {to}"); }
        ["thumb", id, f] => { y.thumb(id, Path::new(f))?; println!("đã đổi ảnh bìa {id}"); }
        ["title", id, t] => { y.rename(id, t)?; println!("đã đổi tiêu đề {id}"); }
        ["comments"] => { let c = y.one("channels", &[("part", "id"), ("mine", "true")])?; for t in y.get("commentThreads", &[("part", "snippet,replies"), ("allThreadsRelatedToChannelId", s(&c, "/id")), ("maxResults", "50"), ("order", "time")])?["items"].as_array().into_iter().flatten() {
            let k = &t["snippet"]["topLevelComment"]["snippet"]; println!("[{}] video={} thread={} replies={} likes={}\n  {}: {}", k["publishedAt"].as_str().and_then(|x| x.get(..16)).unwrap_or(""), s(t, "/snippet/videoId"), s(t, "/id"), t["snippet"]["totalReplyCount"], k["likeCount"], s(k, "/authorDisplayName"), s(k, "/textOriginal"));
            for r in t["replies"]["comments"].as_array().into_iter().flatten() { println!("    -> {}: {}", s(r, "/snippet/authorDisplayName"), s(r, "/snippet/textOriginal")); }
        } }
        ["reply", id, t] => println!("đã trả lời {}", s(&y.write("POST", "comments", "snippet", &json!({"snippet": {"parentId": id, "textOriginal": t}}))?, "/id")),
        ["comment", id, t] => println!("đã bình luận {}", s(&y.write("POST", "commentThreads", "snippet", &json!({"snippet": {"videoId": id, "topLevelComment": {"snippet": {"textOriginal": t}}}}))?, "/id")),
        ["dup", q @ ..] if !q.is_empty() => for q in q { println!("== {q}"); for (n, c, t, id) in y.search(q)? { println!("   {n:>8} | {} | {} | {id}", c.chars().take(20).collect::<String>(), t.chars().take(90).collect::<String>()); } },
        ["donate"] => y.donate()?,
        _ => return Err("Lệnh yt: auth | whoami | upload <meta.json> | list | items <ds> | videos | create <tên> <mô tả> <public|private> | add <ds> <video>... | privacy <ds> <trạng thái> | vprivacy <video> <trạng thái> | thumb <video> <ảnh> | title <video> <tiêu đề> | comments | reply <id> <chữ> | comment <video> <chữ> | dup <từ khoá>... | donate".into()),
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn chu_trong_dia_chi() { assert_eq!(enc("a b/ơ"), "a%20b%2F%C6%A1"); assert_eq!(unescape("4%2F0A%C6%A1%"), "4/0Aơ%"); assert_eq!((received(None), received(Some("bytes=0-262143"))), (0, 262144)); }
    /// Máy chủ giả: nhận nửa đầu, sập một lần, báo đã giữ tới đâu, rồi nhận nốt.
    #[test] fn tai_noi_tiep_khi_rot() {
        let p = std::env::temp_dir().join(format!("tai_noi_{}", std::process::id())); std::fs::write(&p, b"0123456789").unwrap(); let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap(); let url = format!("http://{}/x", l.local_addr().unwrap());
        let srv = std::thread::spawn(move || { let mut seen = vec![]; for ans in ["HTTP/1.1 503 X\r\nContent-Length: 0\r\nConnection: close\r\n\r\n", "HTTP/1.1 308 X\r\nRange: bytes=0-3\r\nContent-Length: 0\r\nConnection: close\r\n\r\n", "HTTP/1.1 200 OK\r\nContent-Length: 12\r\nConnection: close\r\n\r\n{\"id\":\"abc\"}"] {
            let (mut k, _) = l.accept().unwrap(); let mut t = vec![]; let mut b = [0u8; 4096]; loop { let n = k.read(&mut b).unwrap(); t.extend(&b[..n]); let q = String::from_utf8_lossy(&t).to_lowercase(); if let Some(i) = q.find("\r\n\r\n") { let need = q.split("content-length: ").nth(1).and_then(|x| x.lines().next()?.trim().parse::<usize>().ok()).unwrap_or(0); if n == 0 || t.len() >= i + 4 + need { seen.push((q.split("content-range: ").nth(1).unwrap().lines().next().unwrap().to_string(), String::from_utf8_lossy(&t[i + 4..]).into_owned())); break; } } } k.write_all(ans.as_bytes()).unwrap(); } seen });
        let id = Yt { token: "x".into() }.push(&url, &mut std::fs::File::open(&p).unwrap(), 10, false).unwrap(); let _ = std::fs::remove_file(&p); let seen = srv.join().unwrap(); let s = |a: &str, b: &str| (a.to_string(), b.to_string());
        assert_eq!(id, "abc"); assert_eq!(seen, [s("bytes 0-9/10", "0123456789"), s("bytes */10", ""), s("bytes 4-9/10", "456789")]);
    }
}
