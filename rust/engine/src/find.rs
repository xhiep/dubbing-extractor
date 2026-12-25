//! Tìm phim dài trên Bilibili và xem thông tin từng mã (bản gốc: tools/{bsearch,binfo}.py).
use crate::{net::{call, enc}, proc::*};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::time::Duration;

const UA: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36";
const WORDS: [&str; 6] = ["一口气看完 末世 系统", "一口气看完 AI 真人", "一口气看完 修仙 爽文", "一口气看完 系统 逆袭", "一口气看完 神豪 系统", "一口气看完 规则怪谈"];
struct Bili { cookie: String }
impl Bili {
    fn open() -> R<Bili> { let (_, h) = call("GET", "https://www.bilibili.com/", &[("User-Agent", UA)], &[], 30)?; Ok(Bili { cookie: h.iter().filter(|x| x.0 == "set-cookie").filter_map(|x| x.1.split(';').next()).collect::<Vec<_>>().join("; ") }) }
    fn get(&self, url: &str) -> R<Value> { let r = call("GET", url, &[("User-Agent", UA), ("Referer", "https://search.bilibili.com/"), ("Cookie", &self.cookie)], &[], 30)?.0; let v = r.json().map_err(|_| format!("Bilibili trả HTTP {}", r.status))?; if v["code"] == 0 { Ok(v["data"].clone()) } else { Err(format!("Bilibili từ chối: {}", v["message"].as_str().unwrap_or("?"))) } }
}
fn secs(t: &str) -> i64 { t.split(':').fold(0, |a, x| a * 60 + x.trim().parse::<i64>().unwrap_or(0)) }
/// Ngày (giờ Việt Nam) của một mốc unix.
fn day(t: i64) -> String {
    let z = (t + 7 * 3600).div_euclid(86400) + 719_468; let era = z.div_euclid(146_097); let d = z.rem_euclid(146_097); let y = (d - d / 1460 + d / 36_524 - d / 146_096) / 365; let n = d - (365 * y + y / 4 - y / 100); let m = (5 * n + 2) / 153;
    let mon = if m < 10 { m + 3 } else { m - 9 }; format!("{:04}-{mon:02}-{:02}", y + era * 400 + (mon <= 2) as i64, n - (153 * m + 2) / 5 + 1)
}
fn bare(t: &str) -> String { let mut o = String::new(); let mut tag = false; for c in t.chars() { match c { '<' => tag = true, '>' if tag => tag = false, c if !tag => o.push(c), _ => {} } } o }

/// Phim 50 phút – 4 giờ đăng trong một năm, xếp theo lượt xem.
pub fn search(words: &[&str]) -> R<()> {
    let b = Bili::open()?; let words = if words.is_empty() { &WORDS[..] } else { words }; let mut seen: BTreeMap<String, (Value, BTreeSet<&str>)> = BTreeMap::new(); let mut bad = 0;
    for w in words { for order in ["click", "pubdate"] { for page in 1..=2 {
        match b.get(&format!("https://api.bilibili.com/x/web-interface/search/type?search_type=video&keyword={}&order={order}&duration=4&page={page}", enc(w))) { Ok(d) => for v in d["result"].as_array().into_iter().flatten() { let id = v["bvid"].as_str().unwrap_or("").to_string(); seen.entry(id).or_insert_with(|| (v.clone(), BTreeSet::new())).1.insert(w); }, Err(e) => { bad += 1; eprintln!("! {w}: {e}"); } }
        std::thread::sleep(Duration::from_millis(600)); // gọi dồn thì bị chặn
    } } }
    if bad == words.len() * 4 { return Err("Bilibili không trả lời lượt tìm nào.".into()); }
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64); let n = |v: &Value| v.as_i64().unwrap_or(0);
    let mut rows: Vec<Value> = seen.into_iter().filter_map(|(id, (v, k))| { let d = secs(v["duration"].as_str().unwrap_or("")); ((3000..=14400).contains(&d) && now - n(&v["pubdate"]) < 365 * 86400).then(|| json!({"bv": id, "title": bare(v["title"].as_str().unwrap_or("")), "author": v["author"], "play": n(&v["play"]), "dur": d, "pub": n(&v["pubdate"]), "tag": v["tag"], "kw": k})) }).collect();
    rows.sort_by_key(|r| -n(&r["play"])); let dir = root().join("output"); let p = std::path::Path::new("E:/dubbing-extractor/research"); let p = if p.is_dir() { p } else { &dir }.join("cands.json"); dub_core::write_atomic(&p, &serde_json::to_string_pretty(&rows).map_err(|e| e.to_string())?).map_err(|e| format!("Không ghi được {}: {e}", p.display()))?;
    let cut = |v: &Value, k: usize| v.as_str().unwrap_or("").chars().take(k).collect::<String>(); for r in rows.iter().take(120) { println!("{:>9} {:>4}p {} {} {} | {}", n(&r["play"]), n(&r["dur"]) / 60, day(n(&r["pub"])), cut(&r["bv"], 20), cut(&r["author"], 12), cut(&r["title"], 80)); } println!("{} phim, đủ ở {}", rows.len(), p.display()); Ok(())
}
pub fn info(ids: &[&str]) -> R<()> {
    let b = Bili::open()?; let mut bad = 0;
    for id in ids {
        match b.get(&format!("https://api.bilibili.com/x/web-interface/view?bvid={}", enc(id))) {
            Ok(v) => { let t = b.get(&format!("https://api.bilibili.com/x/tag/archive/tags?bvid={}", enc(id))).unwrap_or(Value::Null); let st = &v["stat"];
                println!("{}", json!({"bv": id, "title": v["title"], "owner": v["owner"]["name"], "mid": v["owner"]["mid"], "dur_min": v["duration"].as_i64().unwrap_or(0) / 60, "pages": v["pages"].as_array().map_or(0, Vec::len), "view": st["view"], "like": st["like"], "coin": st["coin"], "fav": st["favorite"], "pub": day(v["pubdate"].as_i64().unwrap_or(0)), "copyright": v["copyright"], "paid": v["is_upower_exclusive"], "desc": v["desc"].as_str().unwrap_or("").chars().take(160).collect::<String>(), "tags": t.as_array().into_iter().flatten().take(10).map(|t| t["tag_name"].clone()).collect::<Vec<_>>(), "w": v["dimension"]["width"], "h": v["dimension"]["height"]})); }
            Err(e) => { bad += 1; println!("{id} {e}"); }
        }
        std::thread::sleep(Duration::from_millis(400));
    }
    if bad == ids.len() { Err("Không xem được mã nào.".into()) } else { Ok(()) }
}

#[cfg(test)]
mod tests { use super::*; #[test] fn ngay_gio() { assert_eq!((day(0), day(1_798_131_600), day(1_709_139_600)), ("1970-01-01".into(), "2026-12-25".into(), "2024-02-29".into())); assert_eq!(secs("1:02:03"), 3723); assert_eq!(bare("a<em class=\"k\">b</em>c"), "abc"); } }
