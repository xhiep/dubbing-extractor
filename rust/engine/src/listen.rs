//! Chọn nguồn lời thoại: nghe (Whisper), đọc chữ trên hình, hoặc cả hai rồi ghép (bản gốc: combined.py, merge_sources.py).
use crate::{ocr::{self, matching, Line}, proc::*, translate::txt};
use dub_core::config::Config;
use serde_json::{json, Value};
use std::path::Path;

fn clean(s: &str) -> Vec<char> { s.chars().filter(|c| c.is_alphanumeric()).collect() }
fn has(a: &[char], b: &[char]) -> bool { b.windows(a.len()).any(|w| w == a) }
fn junk(s: &str) -> bool { s.to_lowercase().contains("amara") || ["请不吝点赞", "感谢观看", "感谢收看", "中文字幕", "字幕由", "明镜与点点"].iter().any(|j| s.contains(j)) }
fn row(a: f64, b: f64, t: &str) -> Value { json!({"start": a, "end": b, "text": t}) }
/// (các câu, các chỗ cần người xem lại: câu, lý do, Whisper nghe được).
fn merge(ocr: &[Line], heard: &[Value]) -> (Vec<Value>, Vec<(Value, String, String)>) {
    let mut lines: Vec<Line> = vec![];
    for l in ocr { // chữ hiện dần, nhấp nháy: câu này nằm trọn trong câu kia thì là một
        if let Some(p) = lines.last_mut().filter(|p| l.start - p.end <= 0.6) { let (a, b) = (clean(&p.text), clean(&l.text)); if a.len().min(b.len()) >= 2 && (has(&a, &b) || has(&b, &a)) { if b.len() > a.len() { p.text = l.text.clone(); p.score = l.score; } p.end = p.end.max(l.end); continue; } } lines.push(l.clone());
    }
    let at = |v: &Value| (v["start"].as_f64().unwrap_or(0.0), v["end"].as_f64().unwrap_or(0.0)); let over = |v: &Value, l: &Line| { let (a, b) = at(v); (b.min(l.end) - a.max(l.start)).max(0.0) }; let (mut out, mut review, mut used): (Vec<Value>, Vec<(Value, String, String)>, Vec<&Line>) = (vec![], vec![], vec![]);
    for l in &lines {
        let near: Vec<&Value> = heard.iter().filter(|w| over(w, l) > 0.0).collect(); let said: String = near.iter().map(|w| txt(w)).collect(); let r = row(l.start, l.end, &l.text); if l.score < 0.6 && !near.is_empty() { continue; } // đọc không chắc: để Whisper lo
        if l.score < 0.6 { review.push((r.clone(), "OCR tin cậy thấp".into(), String::new())); } else if !near.is_empty() { let a = clean(&l.text); if a.is_empty() || (matching(&a, &clean(&said)) as f64 / a.len() as f64) < 0.5 { review.push((r.clone(), "Lệch nhiều so với Whisper".into(), said)); } }
        out.push(r); used.push(l);
    }
    for w in heard {
        let (a, b) = at(w); let (t, d) = (txt(w), b - a); if t.is_empty() || (d > 0.0 && used.iter().map(|l| over(w, l)).sum::<f64>() / d >= 0.5) || junk(t) { continue; } let r = row(a, b, t); if used.is_empty() { out.push(r); continue; }
        let n = t.chars().filter(|c| ('\u{3400}'..='\u{9fff}').contains(c)).count(); let bad = if n == 0 { "không có chữ Hán" } else if n == 1 { "chỉ một chữ" } else if d >= 8.0 && (n as f64) / d < 0.7 { "quá ít chữ so với độ dài" } else { "" };
        if bad.is_empty() { out.push(r.clone()); review.push((r, "Chỉ Whisper nghe thấy".into(), String::new())); } else { review.push((r, format!("Đã bỏ: {bad}"), String::new())); }
    }
    out.sort_by(|a, b| { let (a, b) = (at(a), at(b)); a.0.total_cmp(&b.0).then(a.1.total_cmp(&b.1)) }); for i in 1..out.len() { let (p, n) = (at(&out[i - 1]), at(&out[i]).0); if p.1 > n && n > p.0 { out[i - 1]["end"] = json!(n); } }
    for (i, s) in out.iter_mut().enumerate() { s["id"] = json!(i); } review.sort_by(|a, b| at(&a.0).0.total_cmp(&at(&b.0).0)); (out, review)
}
pub fn recognize(c: &Config, audio: &Value, video: &Path, dir: &Path) -> R<Vec<Value>> {
    let whisper = || crate::hear::transcribe(c, Path::new(audio.as_str().unwrap_or(""))); let src = c.s("subtitle_source"); if !["ocr", "both"].contains(&src) { return whisper(); }
    let scan = || ocr::read(video, c.f("cover_band_bottom_pct"), c.f("cover_band_height_pct"), &dir.join("ocr_phu_de.json")).unwrap_or_else(|e| { log(format!("! OCR lỗi: {e}")); vec![] });
    let (lines, heard) = if src == "both" { std::thread::scope(|s| { let o = s.spawn(scan); let w = whisper(); (o.join().unwrap_or_default(), Some(w)) }) } else { (scan(), None) };
    if let Some(Err(e)) = &heard { log(format!("! Whisper lỗi: {e}")); } if lines.is_empty() { log("! OCR không đọc được phụ đề trong dải che; dùng Whisper."); return heard.unwrap_or_else(whisper); }
    let (v, review) = merge(&lines, &heard.and_then(Result::ok).unwrap_or_default()); log(format!("->  Ghép nguồn: {} câu, {} câu cần xem lại.", v.len(), review.len()));
    let clock = |v: &Value| { let t = v["start"].as_f64().unwrap_or(0.0) as i64; format!("{:02}:{:02}:{:02}", t / 3600, t / 60 % 60, t % 60) };
    if !review.is_empty() { let p = dir.join("can_xem_lai.txt"); let _ = std::fs::write(&p, review.iter().map(|(s, why, w)| format!("{}  [{why}]  {}\n{}", clock(s), txt(s), if w.is_empty() { String::new() } else { format!("          Whisper: {w}\n") })).collect::<String>()); log(format!("->  Danh sách cần xem lại: {}", p.display())); }
    Ok(v)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn ghep_hai_nguon() {
        let l = |a, b, t: &str, s| Line { start: a, end: b, text: t.into(), score: s }; let o = [l(0.0, 1.0, "你好", 0.9), l(1.2, 2.0, "你好吗", 0.8), l(3.0, 4.0, "看不清", 0.5)];
        let (v, r) = merge(&o, &[row(0.1, 1.9, "你好吗"), row(3.1, 4.5, "看得清"), row(6.0, 7.0, "嗯"), row(8.0, 9.0, "感谢观看"), row(1.95, 2.9, "多一句")]);
        assert_eq!(v.iter().map(txt).collect::<Vec<_>>(), ["你好吗", "多一句", "看得清"]); assert_eq!(v[0]["end"], 1.95); assert_eq!(r.len(), 3);
    }
}
