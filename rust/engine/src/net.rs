//! Gọi HTTP: dịch vụ dịch AI và VoiceStudio.
use crate::proc::R;
use serde_json::Value;
use std::time::Duration;
use ureq::tls::{RootCerts, TlsConfig, TlsProvider};
use ureq::ResponseExt;

pub struct Reply { pub status: u16, pub body: Vec<u8>, pub kind: String, /** Retry-After tính bằng giây */ pub retry: Option<f64>, pub url: String }
impl Reply {
    pub fn json(&self) -> R<Value> { serde_json::from_slice(&self.body).map_err(|_| "phản hồi không phải JSON".into()) }
    pub fn text(&self) -> String { String::from_utf8_lossy(&self.body).chars().take(500).collect() }
}
/// Tin chứng chỉ gốc của Windows; mặc định của ureq thì native-tls không nối được tới Google.
fn tls() -> TlsConfig { TlsConfig::builder().provider(TlsProvider::NativeTls).root_certs(RootCerts::PlatformVerifier).build() }
fn agent(secs: u64) -> ureq::Agent {
    ureq::Agent::config_builder().timeout_global(Some(Duration::from_secs(secs))).timeout_connect(Some(Duration::from_secs(secs.min(10)))).http_status_as_error(false)
        .tls_config(tls()).build().new_agent()
}
/// Có `body` thì POST JSON, không thì GET. Mã 4xx/5xx vẫn trả về Reply; Err là không nói chuyện được với máy chủ.
pub fn request(url: &str, body: Option<&Value>, key: &str, secs: u64) -> R<Reply> {
    let a = agent(secs);
    let r = match body {
        Some(b) => { let mut q = a.post(url).header("Content-Type", "application/json"); if !key.is_empty() { q = q.header("Authorization", &format!("Bearer {key}")); } q.send(b.to_string()) }
        None => a.get(url).header("User-Agent", "Mozilla/5.0").call(),
    };
    let mut r = r.map_err(|e| match e { ureq::Error::Timeout(_) => format!("quá thời gian {secs}s"), e => format!("lỗi kết nối ({e})") })?;
    let h = |k: &str| r.headers().get(k).and_then(|v| v.to_str().ok()).unwrap_or("").to_string();
    let (kind, retry, status, url) = (h("content-type"), h("retry-after").trim().parse().ok(), r.status().as_u16(), r.get_uri().to_string());
    let body = r.body_mut().with_config().limit(1 << 30).read_to_vec().map_err(|e| format!("lỗi kết nối ({e})"))?;
    Ok(Reply { status, body, kind, retry, url })
}

/// Gọi HTTP tự do, không tự chuyển hướng (tải nối tiếp của Google trả 308 mà không phải chuyển hướng). Trả thêm mọi tiêu đề.
pub fn call(method: &str, url: &str, head: &[(&str, &str)], body: &[u8], secs: u64) -> R<(Reply, Vec<(String, String)>)> {
    let a: ureq::Agent = ureq::Agent::config_builder().timeout_global(Some(Duration::from_secs(secs))).timeout_connect(Some(Duration::from_secs(20))).http_status_as_error(false).max_redirects(0)
        .tls_config(tls()).build().into();
    let mut q = ureq::http::Request::builder().method(method).uri(url); for (k, v) in head { q = q.header(*k, *v); }
    let bad = |e: ureq::Error| format!("lỗi kết nối ({e})");
    let mut r = if method == "GET" || method == "DELETE" { a.run(q.body(()).map_err(|e| e.to_string())?) } else { a.run(q.body(body).map_err(|e| e.to_string())?) }.map_err(bad)?;
    let h: Vec<(String, String)> = r.headers().iter().filter_map(|(k, v)| Some((k.as_str().to_string(), v.to_str().ok()?.to_string()))).collect(); let status = r.status().as_u16();
    let body = r.body_mut().with_config().limit(1 << 28).read_to_vec().map_err(bad)?; Ok((Reply { status, body, kind: String::new(), retry: None, url: url.into() }, h))
}
pub fn header<'a>(h: &'a [(String, String)], k: &str) -> Option<&'a str> { h.iter().find(|x| x.0.eq_ignore_ascii_case(k)).map(|x| x.1.as_str()) }
/// Mã hoá một giá trị trong địa chỉ.
pub fn enc(s: &str) -> String { s.bytes().map(|b| if b.is_ascii_alphanumeric() || b"-._~".contains(&b) { (b as char).to_string() } else { format!("%{b:02X}") }).collect() }
