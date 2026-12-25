//! Dịch bằng AI (bản gốc: transcription/translator.py). Bản Rust không có Google Dịch: luật kênh cấm dùng.
use crate::{net, proc::*};
use dub_core::config::Config;
use dub_core::review::{ensure_sentence_end, normalize};
use serde_json::{json, Value};
use std::time::Duration;

const PROMPT: &str = include_str!("../prompts/dich.txt");
const BATCH: usize = 50;
const BATCH_CHARS: usize = 8000;
const SEPARATOR: usize = 29; // độ dài dấu ngăn của bản Python: giữ nguyên cách chia nhóm
const SPLIT_DEPTH: u32 = 3;

pub fn cjk(s: &str) -> bool { s.chars().any(|c| matches!(c, '\u{3400}'..='\u{9fff}' | '\u{f900}'..='\u{faff}')) }
pub fn has_words(v: &Value) -> bool { v["text"].as_str().is_some_and(|t| t.chars().any(char::is_alphanumeric)) }
pub fn txt(v: &Value) -> &str { v["text"].as_str().unwrap_or("").trim() }
fn n(v: &Value, k: &str) -> f64 { v[k].as_f64().unwrap_or(0.0) }

/// Lý do dịch vụ AI từ chối, để người dùng biết phải sửa gì.
fn why(r: &net::Reply) -> String { r.json().ok().and_then(|v| v["error"]["message"].as_str().map(String::from)).unwrap_or_else(|| r.text()).chars().take(300).collect() }

pub struct Ai { url: String, key: String, model: String }
impl Ai {
    pub fn load(c: &Config) -> R<Ai> {
        if !c.b("ai_translation_enabled") { return Err("Chưa bật dịch AI. Vào Cài đặt điền địa chỉ, khoá và model, hoặc lấy tệp gửi Gemini để dịch ngoài.".into()); }
        let g = |k: &str, e: &str| Some(c.s(k).trim().to_string()).filter(|s| !s.is_empty()).or_else(|| std::env::var(e).ok()).unwrap_or_default().trim().to_string();
        let a = Ai { url: g("ai_translation_base_url", "AI_TRANSLATION_BASE_URL").trim_end_matches('/').into(), key: g("ai_translation_api_key", "AI_TRANSLATION_API_KEY"), model: g("ai_translation_model", "AI_TRANSLATION_MODEL") };
        if a.url.is_empty() || a.key.is_empty() || a.model.is_empty() { return Err("Bật dịch AI cần Endpoint, API key và Model.".into()); } Ok(a)
    }
    fn once(&self, system: &str, user: &str) -> Result<String, (String, f64)> {
        let body = json!({"model": self.model, "temperature": 0.2, "stream": false, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]});
        let r = net::request(&format!("{}/chat/completions", self.url), Some(&body), &self.key, 180).map_err(|e| (e, 0.0))?;
        if r.status >= 400 { return Err((format!("HTTP {}: {}", r.status, why(&r)), if matches!(r.status, 429 | 503) { r.retry.unwrap_or(0.0) } else { 0.0 })); }
        if r.kind.to_lowercase().contains("text/event-stream") { return Err(("dịch vụ AI trả về dạng luồng thay vì JSON".into(), 0.0)); }
        let v = r.json().map_err(|e| (e, 0.0))?; let c = &v["choices"][0];
        if c["finish_reason"] == "length" { log("! AI trả lời bị cắt vì chạm giới hạn độ dài."); }
        c["message"]["content"].as_str().map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).ok_or(("AI trả lời không có chữ".into(), 0.0))
    }
    fn chat(&self, system: &str, user: &str, retries: u32) -> R<String> {
        let mut k = 0;
        loop { match self.once(system, user) { Ok(s) => return Ok(s), Err((e, _)) if k == retries => return Err(e), Err((_, ask)) => std::thread::sleep(Duration::from_secs_f64((2f64.powi(k as i32)).max(ask).min(60.0))) } k += 1; }
    }
}

/// Rút gọn những câu đọc không kịp: (chữ hiện tại, khoảng trống ms). Trả số câu đã ngắn lại; mẻ nào AI lỗi thì giữ câu cũ.
pub fn shorten(ai: &Ai, segs: &mut [Value], late: &[(String, i64)]) -> usize {
    let words = |s: &str| s.split(|c: char| !c.is_alphanumeric() && c != '_').filter(|w| !w.is_empty()).count();
    let rules = &PROMPT[PROMPT.find("XƯNG HÔ").unwrap_or(0)..PROMPT.find("Quy tắc bắt buộc").unwrap_or(PROMPT.len())];
    let system = format!("Bạn rút gọn câu lồng tiếng tiếng Việt cho vừa thời lượng. {rules}\nMỗi mục có: câu gốc, bản dịch hiện tại, và 'toi_da' là số tiếng (âm tiết) tối đa. Viết lại bản dịch NGẮN HƠN, không vượt toi_da, giữ ý chính và đúng xưng hô của bản hiện tại, câu phải trọn ngữ pháp, kết thúc bằng . ! hoặc ?, không dùng dấu ba chấm. Chỉ trả JSON: {{\"items\":[{{\"id\":0,\"text\":\"...\"}}]}}");
    let todo: Vec<(usize, usize)> = late.iter().filter_map(|(t, room)| {
        let i = segs.iter().position(|s| txt(s).split_whitespace().eq(t.split_whitespace()))?; let max = (*room as f64 / 1000.0 * 4.6) as usize; let now = words(t); Some((i, if now <= max { now.saturating_sub(2) } else { max }.max(2)))
    }).collect();
    let mut n = 0;
    for part in todo.chunks(40) {
        let ask: Vec<Value> = part.iter().enumerate().map(|(k, (i, max))| json!({"id": k, "goc": segs[*i]["original"], "hien_tai": txt(&segs[*i]), "toi_da": max})).collect();
        let got = ai.chat(&system, &json!(ask).to_string(), 2).and_then(|r| serde_json::from_str::<Value>(r.find('{').zip(r.rfind('}')).filter(|(a, b)| a < b).map_or("", |(a, b)| &r[a..=b])).map_err(|e| format!("AI trả lời hỏng: {e}")));
        let got = match got { Ok(v) => v, Err(e) => { log(format!("! Rút gọn một mẻ {} câu lỗi: {e}", part.len())); continue; } };
        for x in got["items"].as_array().into_iter().flatten() {
            let (Some((i, _)), Some(t)) = (x["id"].as_u64().and_then(|k| part.get(k as usize)), x["text"].as_str().map(str::trim)) else { continue };
            if words(t) > 0 && !t.contains("...") && !t.contains('…') && !cjk(t) && words(t) < words(txt(&segs[*i])) { segs[*i]["text"] = json!(ensure_sentence_end(t)); n += 1; }
        }
    }
    n
}

/// Lời nhắc cho AI: mỗi câu một khối, từ gốc được đánh số, kèm số tiếng tối đa để máy đọc kịp.
fn source(segs: &[Value]) -> String {
    segs.iter().enumerate().map(|(i, s)| {
        let d = n(s, "end") - n(s, "start"); let label = if d > 0.0 { format!(" | {d:.1}s | tối đa ~{} tiếng", ((d * 5.0) as i64).max(2)) } else { String::new() };
        let w = s["words"].as_array().into_iter().flatten().enumerate().map(|(i, w)| format!("[{i}]{}", w["word"].as_str().unwrap_or("").trim())).collect::<Vec<_>>().join(" ");
        format!("### SEGMENT {i}{label}\n{}", if w.is_empty() { txt(s) } else { &w })
    }).collect::<Vec<_>>().join("\n")
}
/// Câu trả lời của AI → danh sách câu cho từng đoạn; đoạn AI bỏ qua là None.
fn parse(content: &str, count: usize) -> R<Vec<Option<Value>>> {
    let (a, b) = (content.find('{').ok_or("không có JSON")?, content.rfind('}').ok_or("không có JSON")?);
    let v: Value = serde_json::from_str(content.get(a..=b).unwrap_or("")).map_err(|e| e.to_string())?;
    let mut out = vec![None; count];
    for e in v["segments"].as_array().ok_or("thiếu 'segments'")? {
        let Some(slot) = e["id"].as_u64().and_then(|i| out.get_mut(i as usize)) else { continue };
        let s: Vec<Value> = e["sentences"].as_array().into_iter().flatten().filter_map(|x| { let t = ensure_sentence_end(x["text"].as_str()?); (!t.is_empty()).then(|| json!({"text": t, "src_word_start": x["src_word_start"], "src_word_end": x["src_word_end"]})) }).collect();
        if !s.is_empty() { *slot = Some(json!(s)); }
    }
    Ok(out)
}
fn joined(v: &Value) -> String { match v { Value::String(s) => s.clone(), v => v.as_array().into_iter().flatten().filter_map(|s| s["text"].as_str()).collect::<Vec<_>>().join(" ") } }

type Ctx = Vec<(String, String)>;
fn last4(mut c: Ctx) -> Ctx { let k = c.len().saturating_sub(4); c.drain(..k); c }
/// Dịch một nhóm; trả lời hỏng thì chia đôi nhóm để hỏi lại. Chia hết cỡ mà AI vẫn bỏ câu (thường là chữ rác) thì bỏ câu đó.
fn group(ai: &Ai, segs: &[Value], ctx: &Ctx, global: &str, depth: u32) -> R<Vec<Value>> {
    let mut user = String::new();
    if !global.is_empty() { user += &format!("[NGỮ CẢNH TOÀN VIDEO — CHỈ THAM KHẢO XƯNG HÔ & MẠCH CHUYỆN, KHÔNG DỊCH LẠI]\n{global}\n\n"); }
    if !ctx.is_empty() { user += &format!("[NGỮ CẢNH CÁC CÂU TRƯỚC — CHỈ THAM KHẢO XƯNG HÔ & MẠCH CHUYỆN, KHÔNG DỊCH LẠI]\n{}\n\n", ctx.iter().map(|(s, v)| format!("- Gốc: {s} => Đã dịch: {v}")).collect::<Vec<_>>().join("\n")); }
    if !user.is_empty() { user += "[NỘI DUNG CẦN DỊCH]\n"; } user += &source(segs);
    let got = parse(&ai.chat(PROMPT, &user, 2)?, segs.len());
    if let Ok(v) = &got { if v.iter().all(Option::is_some) { return Ok(v.iter().flatten().cloned().collect()); } }
    if let Ok(v) = &got {
        let miss: Vec<usize> = (0..v.len()).filter(|i| v[*i].is_none()).collect();
        if miss.len() < v.len() && depth < SPLIT_DEPTH {
            log(format!("! AI bỏ sót {}/{} câu; hỏi lại riêng các câu đó.", miss.len(), v.len()));
            let again = group(ai, &miss.iter().map(|i| segs[*i].clone()).collect::<Vec<_>>(), ctx, global, (depth + 1).max(SPLIT_DEPTH - 1))?;
            let mut out: Vec<Value> = v.iter().map(|x| x.clone().unwrap_or_default()).collect(); for (i, x) in miss.into_iter().zip(again) { out[i] = x; } return Ok(out);
        }
    }
    if segs.len() < 2 || depth >= SPLIT_DEPTH {
        return Ok(got.map_err(|e| format!("AI trả lời không dùng được: {e}"))?.into_iter().zip(segs).map(|(v, s)| v.unwrap_or_else(|| { log(format!("! AI bỏ qua câu: {} -> bỏ câu này", txt(s).chars().take(40).collect::<String>())); json!([]) })).collect());
    }
    log(format!("! AI trả về JSON lỗi/cắt với {} câu; chia đôi nhóm để thử lại.", segs.len()));
    let (a, b) = segs.split_at(segs.len() / 2); let mut out = group(ai, a, ctx, global, depth + 1)?;
    let ctx = last4(ctx.iter().cloned().chain(a.iter().zip(&out).map(|(s, v)| (txt(s).to_string(), joined(v)))).collect());
    out.append(&mut group(ai, b, &ctx, global, depth + 1)?); Ok(out)
}
/// Độ dài các nhóm: tối đa 50 câu và 8000 chữ một lần hỏi.
fn packs(t: &[&str]) -> Vec<usize> {
    let (mut out, mut cnt, mut size) = (vec![], 0, 0);
    for x in t { let l = x.chars().count(); let sep = if cnt > 0 { SEPARATOR } else { 0 }; if cnt > 0 && (cnt >= BATCH || size + sep + l > BATCH_CHARS) { out.push(cnt); cnt = 0; size = 0; } size += l + if cnt > 0 { SEPARATOR } else { 0 }; cnt += 1; }
    if cnt > 0 { out.push(cnt); } out
}
fn context(ai: &Ai, segs: &[Value]) -> String {
    let mut t = segs.iter().enumerate().map(|(i, s)| (i + 1, normalize(txt(s)))).filter(|x| !x.1.is_empty()).map(|(i, s)| format!("{i}: {s}")).collect::<Vec<_>>().join("\n"); if t.is_empty() { return t; }
    let c: Vec<char> = t.chars().collect(); if c.len() > 60_000 { let h = 29_980; t = format!("{}\n... (cắt bớt đoạn giữa) ...\n{}", c[..h].iter().collect::<String>().trim_end(), c[c.len() - h..].iter().collect::<String>().trim_start()); }
    let sys = "Bạn là trợ lý phân tích ngữ cảnh trước khi dịch phụ đề sang 'vi'.\nĐọc toàn bộ lời thoại được đánh số và tóm tắt NGẮN GỌN (tối đa 15 dòng gạch đầu dòng, không dịch lại từng câu, không giải thích dài):\n- Chủ đề, bối cảnh, sắc thái chung của video.\n- Các nhân vật / người nói và cặp xưng hô cố định giữa họ.\n- Tên riêng (viết âm Hán Việt nếu là tiếng Trung), thuật ngữ lặp lại cần dịch thống nhất.";
    match ai.chat(sys, &t, 1) { Ok(s) => { log("->  Đã rút trích ngữ cảnh cả video cho AI."); s } Err(e) => { log(format!("! Lấy ngữ cảnh cả video lỗi ({e}); vẫn dịch tiếp từng nhóm.")); String::new() } }
}

/// Khoảng thời gian của từng câu theo số thứ tự từ gốc; số không dùng được thì None.
fn word_spans(seg: &Value, s: &[Value]) -> Option<Vec<(f64, f64, String)>> {
    let w = seg["words"].as_array().filter(|w| !w.is_empty())?; let (a, b) = (seg["start"].as_f64()?, seg["end"].as_f64()?); let (mut out, mut last, mut prev) = (vec![], -1i64, a);
    for (i, x) in s.iter().enumerate() {
        let (f, l) = (x["src_word_start"].as_i64()?, x["src_word_end"].as_i64()?); if !(last < f && f <= l && (l as usize) < w.len()) { return None; } let (fu, lu) = (f as usize, l as usize);
        let p = if i == 0 { a } else { w[fu]["start"].as_f64()? }.max(a); let q = if i == s.len() - 1 { b } else { w[lu]["end"].as_f64()? }.min(b);
        if !(prev <= p && p < q) { return None; }
        out.push((p, q, w[fu..=lu].iter().map(|w| w["word"].as_str()).collect::<Option<String>>()?.trim().to_string())); last = l; prev = q;
    }
    Some(out)
}
fn timed(seg: &Value, s: &[Value]) -> Vec<Value> {
    let t: Vec<String> = s.iter().map(|x| ensure_sentence_end(x["text"].as_str().unwrap_or(""))).collect(); let spans = word_spans(seg, s); let src = if spans.is_some() { "word_map" } else { "ratio_fallback" };
    let spans = spans.unwrap_or_else(|| {
        // chia khung gốc theo tỉ lệ số ký tự của câu dịch
        let (a, d) = (n(seg, "start"), n(seg, "end") - n(seg, "start")); let total = t.iter().map(|x| x.chars().count()).sum::<usize>().max(1) as f64; let mut used = 0;
        t.iter().map(|x| { let p = a + d * used as f64 / total; used += x.chars().count(); (p, a + d * used as f64 / total, txt(seg).to_string()) }).collect()
    });
    spans.into_iter().zip(t).map(|((a, b, o), t)| json!({"start": a, "end": b, "original": o, "text": t, "timing_source": src})).collect()
}

/// Dịch mọi câu. `done` là phần lần trước đã dịch; `save` được gọi sau mỗi nhóm 50 câu.
pub fn translate(ai: &Ai, segs: &[Value], done: &Value, mut save: impl FnMut(&[Value]) -> R<()>) -> R<Vec<Value>> {
    let (total, texts) = (segs.len(), segs.iter().map(txt).collect::<Vec<_>>()); log(format!("->  Dịch {total} câu qua AI (tối đa {BATCH} câu mỗi lần hỏi)..."));
    let mut out: Vec<Value> = done.as_array().into_iter().flatten().take(total).enumerate().take_while(|(i, v)| v.as_str() != Some(texts[*i]) && !cjk(&joined(v))).map(|x| x.1.clone()).collect();
    if !out.is_empty() { log(format!("↻  Tiếp tục dịch từ câu {}/{total}...", out.len() + 1)); }
    let global = if out.len() < total && packs(&texts).len() > 1 { log(format!("->  Đọc lướt {total} câu để lấy ngữ cảnh cả video...")); context(ai, segs) } else { String::new() };
    while out.len() < total {
        let (from, to) = (out.len(), (out.len() + BATCH).min(total));
        for k in packs(&texts[from..to]) {
            let i = out.len(); let ctx: Ctx = (i.saturating_sub(4)..i).map(|j| (texts[j].to_string(), joined(&out[j]))).collect(); let mut waits = [30u64, 60, 120].iter().enumerate();
            let r = loop {
                match group(ai, &segs[i..i + k], &ctx, &global, 0) {
                    Ok(v) if v.iter().any(|x| cjk(&joined(x))) => break Err("AI trả về chữ Trung, không lưu nhóm này để giọng khỏi đọc sai".to_string()),
                    Ok(v) => break Ok(v),
                    Err(e) => match waits.next() { Some((n, w)) => { log(format!("! Dịch AI lỗi ({e}); chờ {w}s rồi thử lại (lần {}/3).", n + 1)); std::thread::sleep(Duration::from_secs(*w)); } None => break Err(e) },
                }
            };
            match r { Ok(mut v) => out.append(&mut v), Err(e) => { save(&out)?; return Err(format!("Dịch AI không được: {e}. Kiểm tra dịch vụ AI, hoặc lấy tệp gửi Gemini để dịch ngoài")); } }
            log(format!("-> Dịch {}/{total} câu...", out.len()));
        }
        save(&out)?;
    }
    let v: Vec<Value> = segs.iter().zip(&out).flat_map(|(s, v)| match v { Value::Array(a) => timed(s, a), v => vec![json!({"start": s["start"], "end": s["end"], "original": txt(s), "text": v.as_str().filter(|t| !t.is_empty()).unwrap_or(txt(s))})] }).collect();
    let k = v.iter().filter(|s| s["timing_source"] == "ratio_fallback").count(); if k > 0 { log(format!("! {k} câu chia thời gian theo tỉ lệ ký tự; nên kiểm tra lại.")); }
    log("✓  Dịch xong"); Ok(v)
}

/// Rà lỗi máy bắt được (chữ Hán, câu rỗng, ba chấm, quá dài so với khung) rồi ghi báo cáo.
pub fn review(segs: &[Value], dir: &std::path::Path) {
    let mut v: Vec<String> = vec![];
    for (i, s) in segs.iter().enumerate() {
        let t = txt(s); let mut add = |m: String| v.push(format!("#{} [{m}] {t}", i + 1)); if t.is_empty() { add("câu rỗng".into()); continue; }
        if cjk(t) { add(if s["original"].as_str().map(str::trim) == Some(t) { "chưa dịch (giữ nguyên bản gốc)" } else { "còn chữ Hán" }.into()); }
        if t.contains("...") || t.contains('…') { add("có dấu ba chấm (TTS đọc ngập ngừng)".into()); }
        let d = n(s, "end") - n(s, "start"); let c = t.split_whitespace().filter(|w| w.chars().any(|c| c.is_alphanumeric() || c == '_')).count() as i64; let b = ((5.0 * d) as i64).max(3) + 2;
        if d > 0.0 && c > b { add(format!("dài {c} tiếng / khung {d:.1}s (tối đa ~{b})")); }
    }
    let body = format!("KIỂM TRA BẢN DỊCH TỰ ĐỘNG\nTổng {} câu, {} vấn đề.\nSửa ở tab Biên tập trước khi lồng tiếng. Nghĩa/xưng hô vẫn phải đọc lại toàn bộ.\n\n{}\n", segs.len(), v.len(), v.join("\n"));
    if let Err(e) = std::fs::write(dir.join("kiem_tra_ban_dich.txt"), body) { log(format!("⚠  Không ghi được báo cáo kiểm tra bản dịch: {e}")); }
    if v.is_empty() { log(format!("✓  Rà bản dịch: {} câu, không thấy lỗi máy bắt được.", segs.len())); return; }
    log(format!("⚠  Rà bản dịch: {} vấn đề / {} câu, xem kiem_tra_ban_dich.txt. Sửa trước khi lồng tiếng:", v.len(), segs.len())); for l in v.iter().take(10) { log(format!("   {l}")); }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn chia_nhom() { let t = vec!["a"; 120]; assert_eq!(packs(&t), [50, 50, 20]); let l = "x".repeat(5000); assert_eq!(packs(&[&l, &l]), [1, 1]); }
    #[test] fn ly_do_tu_choi() {
        let r = |b: &str| net::Reply { status: 422, body: b.into(), kind: String::new(), retry: None, url: String::new() };
        assert_eq!(why(&r(r#"{"error":{"message":"Missing projectId"}}"#)), "Missing projectId"); assert_eq!(why(&r("hỏng")), "hỏng");
    }
    /// Dịch vụ AI giả: lần lượt trả các câu trả lời này, đếm số đoạn được hỏi mỗi lần.
    #[test] fn chi_hoi_lai_cau_sot() {
        use std::io::{BufRead, BufReader, Read, Write};
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap(); let url = format!("http://{}", l.local_addr().unwrap());
        let h = std::thread::spawn(move || [vec![(0, "Một"), (2, "Ba")], vec![(0, "Hai")]].into_iter().map(|a| {
            let (s, _) = l.accept().unwrap(); let mut r = BufReader::new(s); let mut n = 0; loop { let mut x = String::new(); r.read_line(&mut x).unwrap(); if x.trim().is_empty() { break; } if let Some(v) = x.to_lowercase().strip_prefix("content-length:") { n = v.trim().parse().unwrap(); } }
            let mut b = vec![0; n]; r.read_exact(&mut b).unwrap(); let q: Value = serde_json::from_slice(&b).unwrap();
            let c = json!({"segments": a.iter().map(|(i, t)| json!({"id": i, "sentences": [{"text": t}]})).collect::<Vec<_>>()}).to_string(); let o = json!({"choices": [{"message": {"content": c}}]}).to_string();
            write!(r.get_mut(), "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{o}", o.len()).unwrap();
            q["messages"][1]["content"].as_str().unwrap().matches("### SEGMENT").count()
        }).collect::<Vec<_>>());
        let segs: Vec<Value> = ["一", "二", "三"].iter().map(|t| json!({"text": t})).collect();
        let v = group(&Ai { url, key: "x".into(), model: "x".into() }, &segs, &vec![], "", 0).unwrap();
        assert_eq!(v.iter().map(joined).collect::<Vec<_>>(), ["Một.", "Hai.", "Ba."]); assert_eq!(h.join().unwrap(), [3, 1]);
    }
    #[test] fn doc_tra_loi_ai() {
        let v = parse("```json\n{\"segments\":[{\"id\":1,\"sentences\":[{\"text\":\"Chào em\",\"src_word_start\":0,\"src_word_end\":0},{\"text\":\" \"}]},{\"id\":9,\"sentences\":[]}]}\n```", 2).unwrap();
        assert!(v[0].is_none()); assert_eq!(v[1].as_ref().unwrap()[0]["text"], "Chào em."); assert!(parse("hỏng", 1).is_err());
    }
    #[test] fn moc_thoi_gian() {
        let seg = json!({"start": 1.0, "end": 3.0, "text": "你好 吗", "words": [{"word": "你好", "start": 1.1, "end": 1.6}, {"word": " 吗", "start": 1.8, "end": 2.9}]});
        let s = |a: i64, b: i64| json!({"text": "Chào.", "src_word_start": a, "src_word_end": b});
        let v = timed(&seg, &[s(0, 0), s(1, 1)]); assert_eq!((v[0]["end"].as_f64(), v[1]["start"].as_f64(), v[1]["end"].as_f64()), (Some(1.6), Some(1.8), Some(3.0)));
        let v = timed(&seg, &[s(1, 1), s(0, 0)]); assert_eq!((&v[0]["timing_source"], v[0]["end"].as_f64()), (&json!("ratio_fallback"), Some(2.0)));
    }
}
