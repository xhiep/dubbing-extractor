//! Bảng kiểm tra bản dịch (bản gốc: src/utils/review_table.py và text_utils.py).
use regex::Regex;
use serde_json::{json, Value};
use std::sync::LazyLock;

/// `str.split()` của Python cũng cắt ở \x1c–\x1f, `char::is_whitespace` thì không.
fn words(s: &str) -> impl Iterator<Item = &str> { s.split(|c: char| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)).filter(|w| !w.is_empty()) }
pub fn normalize(s: &str) -> String {
    static R: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\s+([,.;:!?…])").expect("INFALLIBLE: mẫu cố định"));
    R.replace_all(&words(s).collect::<Vec<_>>().join(" "), "$1").into_owned()
}
fn ended(s: &str) -> bool { s.trim_end_matches(['"', '\'', '”', '’', '»', ')', ']', '}', '」', '』', '）']).ends_with(['.', '!', '?', '…', '。', '！', '？']) }
/// Chuẩn hoá khoảng trắng và bảo đảm câu kết thúc bằng dấu câu; rỗng thì vẫn rỗng.
pub fn ensure_sentence_end(s: &str) -> String {
    let c = normalize(s); if ended(&c) { return c; }
    let c = c.trim_end_matches([' ', ',', ';', ':', '-', '–', '—', '，', '、', '；', '：']);
    if c.is_empty() || ended(c) { c.into() } else { format!("{c}.") }
}

/// "12.5", "12,5", "mm:ss.mmm", "h:mm:ss.mmm" → giây.
pub fn parse_time(t: &str) -> Result<f64, String> {
    let bad = || format!("Thời gian không hợp lệ: '{t}'"); let s = t.trim().replace(',', ".");
    if s.is_empty() { return Err("Thời gian đang để trống.".into()); }
    let p = s.split(':').map(|x| x.trim().parse::<f64>()).collect::<Result<Vec<_>, _>>().map_err(|_| bad())?;
    if p.len() > 3 || p.iter().any(|x| *x < 0.0 || !x.is_finite()) { return Err(bad()); }
    Ok(p.iter().fold(0.0, |a, x| a * 60.0 + x))
}
pub fn format_time(s: f64) -> String { crate::model::timecode(crate::round_i(s * 1000.0)) }

#[derive(Clone, Debug, PartialEq)]
pub struct Row { pub start: String, pub end: String, pub text: String, /** câu gốc, để đối chiếu */ pub src: String, /** thời gian chỉ là ước lượng */ pub risky: bool }
pub fn rows(vi: &[Value], src: &[Value]) -> Vec<Row> {
    let f = |v: &Value, k: &str| v.get(k).and_then(Value::as_f64).unwrap_or(0.0); let t = |v: &Value| v.get("text").and_then(Value::as_str).unwrap_or("").to_string();
    vi.iter().map(|v| {
        let (a, b) = (f(v, "start"), f(v, "end"));
        // bản dịch có thể gộp câu: gom mọi câu gốc có tâm nằm trong khoảng của dòng này
        let src = src.iter().filter(|s| { let m = (f(s, "start") + f(s, "end")) / 2.0; m >= a && m <= b }).map(t).collect::<Vec<_>>().join(" ");
        Row { start: format_time(a), end: format_time(b), text: t(v), src, risky: v.get("timing_source").and_then(Value::as_str) == Some("ratio_fallback") }
    }).collect()
}
/// Dòng đã sửa → phân đoạn, giữ mọi trường khác của bản gốc. Lỗi nêu số dòng.
pub fn to_segments(rows: &[Row], orig: &[Value]) -> Result<Vec<Value>, String> {
    if rows.len() != orig.len() { return Err(format!("Số dòng trong bảng ({}) khác số phân đoạn đã dịch ({}).", rows.len(), orig.len())); }
    rows.iter().zip(orig).enumerate().map(|(i, (r, o))| {
        let i = i + 1; let time = |s: &str, k: &str| -> Result<f64, String> {
            let x = parse_time(s).map_err(|e| format!("Dòng {i}: {e}"))?; let old = o.get(k).and_then(Value::as_f64).unwrap_or(x);
            Ok(if (x - old).abs() <= 0.0006 { old } else { x }) // ô chỉ hiện tới mili giây: không sửa thì giữ đúng số cũ
        };
        let (a, b) = (time(&r.start, "start")?, time(&r.end, "end")?);
        if b <= a { return Err(format!("Dòng {i}: thời gian kết thúc phải lớn hơn thời gian bắt đầu.")); }
        let t = ensure_sentence_end(&r.text); if t.is_empty() { return Err(format!("Dòng {i}: nội dung dịch đang để trống.")); }
        let mut s = o.clone(); s["start"] = json!(a); s["end"] = json!(b); s["text"] = json!(t); Ok(s)
    }).collect()
}
