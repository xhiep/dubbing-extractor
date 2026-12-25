//! Điều phối cả phim: tải → nhận dạng → dịch → che → lồng tiếng, lưu điểm dừng sau mỗi bước (bản gốc: modules/workflow.py, manual_translation.py).
use crate::export::{burn, meta, write_srt, Seg, SubStyle};
use crate::{check, download, dub, listen, logo, media::*, proc::*, translate as tr, voice};
use dub_core::config::Config;
use dub_core::jobs::CHECKPOINT;
use dub_core::review::{ensure_sentence_end, format_time};
use dub_core::{model::Project, round_i, write_atomic};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

const PARTIAL: &str = "dub_timeline.partial.json";
const ASK_AI: &str = include_str!("../prompts/gui_ai.txt");
pub fn config() -> Config { Config::load(&root().join("config.json")) }
pub fn style(c: &Config) -> SubStyle { SubStyle { scale: c.f("subtitle_font_scale"), size: c.f("subtitle_font_size") as i64, margin: c.f("subtitle_margin_px") as i64 } }
fn title(n: usize, t: &str) { let l = "=".repeat(52); log(format!("\n{l}\n  BƯỚC {n}: {t}\n{l}")); }
fn output() -> PathBuf { root().join("output") }
fn path(v: &Value) -> PathBuf { v.as_str().unwrap_or("").into() }
fn put(p: &Path, s: &str) -> R<()> { write_atomic(p, s).map_err(|e| format!("Không ghi được {}: {e}", p.display())) }

fn is_file(s: &str) -> bool { !s.contains("://") && Path::new(s).exists() }
fn key(source: &str) -> String { let s = source.trim(); if is_file(s) { resolved(Path::new(s)) } else { s.into() } }
fn save(st: &Value) -> R<()> { put(&path(&st["out_dir"]).join(CHECKPOINT), &st.to_string()) }
/// Điểm dừng mới nhất còn làm tiếp được của nguồn này.
fn find(source: &str) -> Option<Value> {
    let k = key(source); let mut v: Vec<PathBuf> = std::fs::read_dir(output()).ok()?.flatten().map(|e| e.path().join(CHECKPOINT)).filter(|p| p.exists()).collect(); v.sort_by_key(|p| std::cmp::Reverse(p.metadata().and_then(|m| m.modified()).ok()));
    v.iter().filter_map(|p| serde_json::from_str::<Value>(&std::fs::read_to_string(p).ok()?).ok()).find(|s| s["source_input"] == k.as_str() && (1..5).contains(&step(s)))
}
fn step(s: &Value) -> i64 { s["current_step"].as_i64().unwrap_or(0) }
/// Tệp của lượt trước còn đủ không: thiếu thì lùi về bước làm lại được.
fn recheck(mut s: Value) -> Value {
    let has = |k: &str| s[k].as_str().is_some_and(|p| !p.is_empty() && Path::new(p).exists()); let n = step(&s); if n < 1 { return s; }
    for (k, t, need) in [("out_dir", "thư mục output", true), ("raw_video", "video gốc", true), ("raw_audio", "tệp tiếng", n < 2)] { if need && !has(k) { log(format!("⚠  Không còn {t} của lượt trước; xử lý lại từ đầu.")); return json!({}); } }
    if n >= 4 && !has("final_video") { if !s["segs_vi"].is_array() { return json!({}); } log("⚠  Không còn video nền của bước 4; giữ bản dịch, làm lại từ bước 4."); s["current_step"] = json!(3); }
    s
}

fn safe_name(t: &str) -> String {
    let mut s = String::new(); for c in t.chars() { let c = if c.is_whitespace() || "<>:\"/\\|?*".contains(c) || c.is_control() { '_' } else { c }; if c != '_' || !s.ends_with('_') { s.push(c); } }
    let s: String = s.trim_matches(['.', '_']).chars().take(120).collect(); if s.is_empty() { "untitled".into() } else { s }
}
fn prepare(source: &str) -> R<Value> {
    title(1, "TẢI VIDEO & AUDIO"); let tmp = output().join("_temp"); let io = |e: std::io::Error| format!("Không ghi được vào output: {e}"); std::fs::create_dir_all(&tmp).map_err(io)?; let local = is_file(source.trim());
    let (mut video, audio, name) = if local {
        let v = PathBuf::from(source.trim()); let a = tmp.join("audio_goc.mp3"); log(format!("->  Tệp: {} ({:.1} MB)", v.display(), mb(&v))); log("->  Trích tiếng từ tệp...");
        let mut c = ffmpeg(); c.arg("-y").arg("-i").arg(&v).args(["-vn", "-ar", "16000", "-ac", "1", "-codec:a", "libmp3lame", "-qscale:a", "2"]).arg(&a); run(c, "Không trích được tiếng từ video")?; let n = v.file_stem().unwrap_or_default().to_string_lossy().into_owned(); (v, a, n)
    } else { download::download(source, &tmp)? };
    let d = voice::now(); let dir = output().join(format!("{}_{:04}{:02}{:02}_{:02}{:02}", safe_name(&name), d.0, d.1, d.2, d.3, d.4)); std::fs::create_dir_all(&dir).map_err(io)?; log(format!("✓  Output: {}", dir.display()));
    let mp3 = dir.join("audio_goc.mp3"); std::fs::copy(&audio, &mp3).map_err(io)?;
    if !local { let t = dir.join(format!("video_goc.{}", video.extension().map_or("mp4".into(), |e| e.to_string_lossy()))); std::fs::rename(&video, &t).map_err(io)?; video = t; }
    Ok(json!({"source_input": key(source), "raw_video": video, "raw_audio": mp3, "title": name, "out_dir": dir, "temp_dir": tmp, "current_step": 1}))
}
/// Giữ video gốc trong thư mục phim (liên kết cứng, không tốn thêm đĩa).
fn keep_original(raw: &Path, dir: &Path) -> R<PathBuf> {
    let t = dir.join(format!("video_goc.{}", raw.extension().map_or("mp4".into(), |e| e.to_string_lossy()))); if t.exists() && (resolved(&t) == resolved(raw) || (t.metadata().ok().map(|m| m.len()) == raw.metadata().ok().map(|m| m.len()))) { return Ok(t); }
    let _ = std::fs::remove_file(&t); if std::fs::hard_link(raw, &t).is_err() { std::fs::copy(raw, &t).map_err(|e| format!("Không chép được video gốc: {e}"))?; } Ok(t)
}

fn retime(v: Vec<Value>, c: &Config) -> Vec<Value> {
    let pos = |x: f64| if x > 0.0 { x } else { 1.0 }; let (k, o) = (pos(c.f("subtitle_timing_scale")) / pos(c.f("video_speed")), c.f("subtitle_offset_sec"));
    v.into_iter().map(|mut s| { let f = |k: &str| s[k].as_f64().unwrap_or(0.0); let a = (f("start") * k + o).max(0.0); let b = (f("end") * k + o).max(a + 0.05); s["start"] = json!(a); s["end"] = json!(b); s }).collect()
}
fn arr(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn words(v: &Value) -> Vec<Value> { arr(v).into_iter().filter(tr::has_words).collect() }
/// Bản xem trước cho tab Biên tập: chỉ có hình và phụ đề. Lỗi ở đây không được làm hỏng lượt xử lý.
fn preview(dir: &Path, video: &Path, segs: &Value) {
    let ms = |s: &Value, k: &str| round_i(s[k].as_f64().unwrap_or(0.0) * 1000.0);
    let subs: Vec<Value> = arr(segs).iter().filter(|s| !tr::txt(s).is_empty() && ms(s, "end") > ms(s, "start")).enumerate().map(|(i, s)| json!({"id": i + 1, "start_ms": ms(s, "start"), "end_ms": ms(s, "end"), "text": tr::txt(s)})).collect();
    let v = video.strip_prefix(dir).unwrap_or(video); let p = dir.join(PARTIAL);
    if let Ok(x) = Project::from_json(&json!({"version": 2, "video": v, "tracks": [], "subtitles": subs})) { if x.save(&p).is_ok() { emit(json!({"ev": "partial", "path": p, "done": 0, "total": 0})); } }
}

/// Thông số che và phụ đề của lượt này, đúng khuôn render_meta.json.
fn look(c: &Config, video: &Path, boxes: Value, moving: bool, dubbed: bool) -> Value {
    let (w, h) = dims(video); let g = |k: &str| c.v.get(k).cloned().unwrap_or(Value::Null);
    let mut m = json!({"cover_mode": g("cover_mode"), "video_width": w, "video_height": h, "band_bottom_pct": g("cover_band_bottom_pct"), "band_height_pct": g("cover_band_height_pct"), "blur_power": g("blur_power"),
        "top_box_pct": if c.b("top_box_enabled") { json!([c.f("top_box_left_pct"), c.f("top_box_width_pct"), c.f("top_box_height_pct")]) } else { Value::Null }, "top_box_text": g("top_box_text"),
        "logo_boxes": boxes, "logo_ai": c.b("logo_ai_inpaint"), "moving_logo": moving, "cover_at_export": dubbed});
    for k in ["subtitle_offset_sec", "subtitle_timing_scale", "video_speed", "subtitle_font_scale", "subtitle_font_size", "subtitle_margin_px", "srt_max_chars_per_line"] { m[k] = g(k); }
    let b = Cover::from_meta(&m).band(h).map(|(t, b)| { let t = t.clamp(0, h - 2); (t, b.min(h - 1).max(t + 1)) }); for (k, v) in [("subtitle_top_y", b.map(|b| b.0)), ("subtitle_bottom_y", b.map(|b| b.1)), ("cover_top_y", b.map(|b| b.0)), ("cover_bottom_y", b.map(|b| b.1))] { m[k] = json!(v); } m
}
/// Câu dịch với mốc giờ đúng như trong tệp SRT (tới mili giây).
fn seg(s: &Value) -> Seg { let f = |k: &str| { let x = s[k].as_f64().unwrap_or(0.0); let t = x as i64 as f64; t + (((x - t) * 1000.0) as i64) as f64 / 1000.0 }; (f("start"), f("end"), tr::txt(s).into()) }
fn write_texts(dir: &Path, name: &str, v: &[Value], c: &Config) -> R<PathBuf> {
    title(5, "XUẤT FILE OUTPUT"); let srt = dir.join("file_sub_viet.srt"); let s: Vec<Seg> = v.iter().map(|s| (s["start"].as_f64().unwrap_or(0.0), s["end"].as_f64().unwrap_or(0.0), tr::txt(s).into())).collect(); write_srt(&s, &srt, c.f("srt_max_chars_per_line").max(1.0) as usize)?; let l = "=".repeat(60);
    put(&dir.join("kich_ban_dich.txt"), &format!("KICH BAN DICH: {name}\n{l}\n\n{}", v.iter().map(|s| format!("{}\n", tr::txt(s))).collect::<String>()))?;
    put(&dir.join("song_ngu_tham_chieu.txt"), &format!("SONG NGU THAM CHIEU: {name}\n{l}\n\n{}", v.iter().map(|s| format!("{}[VI] {}\n\n", s["original"].as_str().map_or(String::new(), |o| format!("[CN] {o}\n")), tr::txt(s))).collect::<String>()))?;
    log("✓  Đã ghi phụ đề, kịch bản và bản song ngữ"); Ok(srt)
}

/// Lồng tiếng, rút gọn câu đọc không kịp rồi lồng lại (tối đa 3 vòng), cuối cùng đặt mức trộn. `again`: đã có timeline, vào thẳng vòng sửa.
pub fn dub_fit(st: &mut Value, dir: &Path, video: &Path, c: &Config, again: bool) -> R<()> {
    let t = dir.join(check::TIMELINE); let go = |st: &Value| dub::dub(video, &arr(&st["segs_vi"]).iter().map(seg).collect::<Vec<_>>(), dir, c); if !again { go(st)?; }
    for k in 1..=3 {
        let late = check::late(&Project::load(&t)?); if late.is_empty() { break; }
        let ai = match tr::Ai::load(c) { Ok(a) => a, Err(e) => { log(format!("⚠  {} câu đọc không kịp nhưng không rút gọn được: {e}", late.len())); break } };
        log(format!("->  Vòng {k}: {} câu đọc không kịp, nhờ AI rút gọn...", late.len())); let mut v = arr(&st["segs_vi"]); let n = tr::shorten(&ai, &mut v, &late); log(format!("->  Đã rút gọn {n} câu")); if n == 0 { break; }
        st["segs_vi"] = json!(v); save(st)?; write_texts(dir, st["title"].as_str().unwrap_or(""), &v, c)?; go(st)?;
    }
    let mut p = Project::load(&t)?; let n = check::late(&p).len(); if n > 0 { log(format!("⚠  Còn {n} câu đọc không kịp, xem trong Biên tập.")); } check::levels(dir, &mut p); p.save(&t)
}
/// Sửa câu trễ của phim đã lồng tiếng xong.
pub fn refit(dir: &Path) -> R<()> {
    let s = std::fs::read_to_string(dir.join(CHECKPOINT)).map_err(|e| format!("Không đọc được {CHECKPOINT}: {e}"))?; let mut st: Value = serde_json::from_str(&s).map_err(|e| format!("{CHECKPOINT} hỏng: {e}"))?;
    let v = path(&st["final_video"]); dub_fit(&mut st, dir, &v, &config(), true)
}

pub fn process(source: &str, resume: bool) -> R<PathBuf> {
    let c = config(); let mut st = find(source).map_or(json!({}), recheck); let dubbed = |c: &Config| c.b("enable_dub");
    if step(&st) >= 4 && !dubbed(&c) && st["cover_meta"]["cover_at_export"] == true { log("⚠  Lượt trước để dành việc che sub gốc tới lúc Xuất; lượt này không lồng tiếng nên làm lại từ bước 4."); st["current_step"] = json!(3); }
    if step(&st) > 0 { log(format!("↻  Tiếp tục từ bước {}; giữ nguyên tệp đã xử lý.", step(&st) + 1)); } else { if c.b("ai_translation_enabled") { tr::Ai::load(&c)?; } st = prepare(source)?; save(&st)?; }
    let (dir, raw) = (path(&st["out_dir"]), path(&st["raw_video"])); if step(&st) < 4 { preview(&dir, &raw, if st["segs_vi"].is_array() { &st["segs_vi"] } else { &st["segs"] }); }

    if step(&st) < 2 {
        let v = listen::recognize(&config(), &st["raw_audio"], &raw, &dir)?;
        st["segs"] = json!(v); st["current_step"] = json!(2); save(&st)?; preview(&dir, &raw, &st["segs"]);
    }
    if step(&st) < 3 {
        let c = config(); let segs = words(&st["segs"]); let n = arr(&st["segs"]).len() - segs.len(); if n > 0 { log(format!("->  Bỏ qua {n} đoạn không có chữ.")); }
        if segs.is_empty() {
            // lùi về bước 1 để lần sau nhận dạng lại từ đầu với tuỳ chọn khác
            st["current_step"] = json!(1); if let Some(m) = st.as_object_mut() { for k in ["segs", "segs_vi", "translation_progress"] { m.remove(k); } } save(&st)?;
            return Err("Không nhận ra lời thoại nào. Kiểm tra video có tiếng nói hoặc phụ đề không, thử đổi cách lấy lời thoại".into());
        }
        title(3, "DỊCH SANG TIẾNG VIỆT"); let ai = tr::Ai::load(&c)?; let old = st["translation_progress"].clone(); let v = tr::translate(&ai, &segs, &old, |p| { st["translation_progress"] = json!(p); save(&st) })?;
        let v = retime(v, &c); tr::review(&v, &dir); st["segs_vi"] = json!(v); st["current_step"] = json!(3); if let Some(m) = st.as_object_mut() { m.remove("translation_progress"); } save(&st)?; preview(&dir, &raw, &st["segs_vi"]);
    }
    if step(&st) == 3 { let c = config(); if !resume && dubbed(&c) && c.b("review_before_dub") { log("⏸  Đã dịch xong, dừng để kiểm tra bản dịch trước khi che sub và lồng tiếng."); return Ok(dir); } }
    if step(&st) < 4 {
        let c = config(); if dubbed(&c) && c.s("dub_preset_voice").is_empty() { return Err("Đã bật lồng tiếng nhưng chưa chọn giọng.".into()); }
        title(4, if dubbed(&c) { "CHUẨN BỊ VIDEO NỀN (che sub gốc lúc Xuất)" } else { "CHE PHỤ ĐỀ GỐC" });
        // lỗi dò logo không chặn cả quy trình, chỉ nhắc người dùng tự xem
        let boxes = if c.b("auto_logo_cover") { logo::corners(&raw, &c).unwrap_or_else(|e| { log(format!("⚠  Không dò được logo ({e}); hãy tự xem video và bật ô che logo nếu cần.")); vec![] }) } else { vec![] };
        let moving = c.b("logo_ai_inpaint") && logo::find_moving(&raw).map(|m| !m.1.is_empty()).unwrap_or_else(|e| { log(format!("⚠  Không dò được chữ trôi ({e}); hãy tự xem video.")); false });
        let m = look(&c, &raw, json!(boxes), moving, dubbed(&c)); let speed = c.f("video_speed"); let speed = if speed > 0.0 { speed } else { 1.0 }; let orig = keep_original(&raw, &dir)?; let cover = Cover::from_meta(&m); let (w, h) = dims(&raw);
        let last = if !dubbed(&c) { let p = dir.join("video_ready.mp4"); clean(&raw, &p, &cover, cover.band(h), cover.top_box(w, h), cover.logo_px(w, h), speed)?; p }
            else if (speed - 1.0).abs() > 0.001 { let p = dir.join("video_nen.mp4"); clean(&orig, &p, &Cover::from_meta(&json!({"cover_mode": "none"})), None, None, vec![], speed)?; p } else { orig };
        let v = words(&st["segs_vi"]); let srt = write_texts(&dir, st["title"].as_str().unwrap_or(""), &v, &c)?; put(&dir.join("render_meta.json"), &serde_json::to_string_pretty(&m).map_err(|e| e.to_string())?)?;
        st["segs_vi"] = json!(v); st["final_video"] = json!(last); st["srt_path"] = json!(srt); st["cover_meta"] = m; st["current_step"] = json!(4); save(&st)?; preview(&dir, &last, &st["segs_vi"]);
    }
    let (c, last) = (config(), path(&st["final_video"]));
    if dubbed(&c) { title(7, "LỒNG TIẾNG TIẾNG VIỆT"); dub_fit(&mut st, &dir, &last, &c, false)?; log("→  Chưa tạo tệp video. Mở Biên tập nghe lại rồi bấm Xuất."); }
    else { if c.b("burn_sub") { title(6, "GHI PHỤ ĐỀ TIẾNG VIỆT VÀO VIDEO"); let m = meta(&dir); burn(&last, &path(&st["srt_path"]), &dir.join("video_sub_viet.mp4"), m["subtitle_top_y"].as_i64(), m["subtitle_bottom_y"].as_i64(), &style(&c))?; } let _ = std::fs::remove_file(dir.join(PARTIAL)); }
    st["current_step"] = json!(5); save(&st)?; let _ = std::fs::remove_dir_all(output().join("_temp")); log("✓  HOÀN TẤT!"); Ok(dir)
}

/// Phim đang dừng sau bước nhận dạng: (điểm dừng, câu gốc).
fn waiting(source: &str) -> R<(Value, Vec<Value>)> {
    find(source).filter(|s| step(s) == 2).map(|s| { let v = words(&s["segs"]); (s, v) }).filter(|x| !x.1.is_empty()).ok_or("Chưa có bản nhận dạng nào đang chờ dịch. Bấm Bắt đầu để chạy xong bước nhận dạng trước.".into())
}
/// Ghi tệp lời gốc và câu lệnh để dịch bằng AI ngoài. Trả (tệp json, tệp câu lệnh).
pub fn to_ai(source: &str) -> R<(PathBuf, PathBuf)> {
    let (st, v) = waiting(source)?; let dir = path(&st["out_dir"]); let (a, b) = (dir.join("ban_goc_can_dich.json"), dir.join("prompt_gemini_dich.txt"));
    let t = |s: &Value, k: &str| format_time(s[k].as_f64().unwrap_or(0.0)); let rows: Vec<Value> = v.iter().enumerate().map(|(i, s)| json!({"id": i + 1, "start": t(s, "start"), "end": t(s, "end"), "original": tr::txt(s), "text": ""})).collect();
    put(&a, &serde_json::to_string_pretty(&rows).map_err(|e| e.to_string())?)?; put(&b, &ASK_AI.replace("{count}", &rows.len().to_string()))?; Ok((a, b))
}
/// Đọc tệp AI ngoài trả về: đủ mọi dòng, đúng thứ tự, không còn chữ Hán. Mốc giờ luôn lấy từ bản gốc.
fn read_ai(text: &str, src: &[Value]) -> R<Vec<Value>> {
    let t = text.trim_start_matches('\u{feff}').trim(); let t = t.strip_prefix("```").and_then(|x| x.split_once('\n')).map_or(t, |x| x.1.trim_end().trim_end_matches("```"));
    let data: Value = serde_json::from_str(t).map_err(|e| format!("Tệp không phải JSON hợp lệ (dòng {}, cột {}).", e.line(), e.column()))?; let mut got = vec![None; src.len()];
    for (i, r) in data.as_array().ok_or("Tệp JSON phải là một danh sách các dòng [{...}, {...}].")?.iter().enumerate() {
        let id = r["id"].as_i64().ok_or(format!("Mục thứ {} trong tệp thiếu \"id\" dạng số nguyên.", i + 1))?; let s = usize::try_from(id - 1).ok().and_then(|k| got.get_mut(k)).ok_or(format!("Dòng {id}: id không có trong bản gốc (chỉ có 1 đến {}).", src.len()))?;
        if s.replace(r).is_some() { return Err(format!("Dòng {id}: id bị trùng.")); }
    }
    src.iter().zip(got).enumerate().map(|(i, (s, r))| {
        let i = i + 1; let t = r.ok_or(format!("Dòng {i}: bị thiếu (có thể bị gộp hoặc xoá)."))?["text"].as_str().ok_or(format!("Dòng {i}: thiếu \"text\" dạng chữ."))?.trim(); if t.is_empty() { return Err(format!("Dòng {i}: bản dịch đang trống.")); } if tr::cjk(t) { return Err(format!("Dòng {i}: vẫn còn chữ Hán, máy đọc tiếng Việt sẽ đọc sai.")); }
        Ok(json!({"start": s["start"], "end": s["end"], "original": tr::txt(s), "text": ensure_sentence_end(t), "timing_source": "manual"}))
    }).collect()
}
pub fn from_ai(source: &str, file: &Path) -> R<usize> {
    let (mut st, v) = waiting(source)?; let t = std::fs::read(file).map_err(|e| format!("Không đọc được tệp: {e}"))?; let t = String::from_utf8(t).map_err(|_| "Tệp không phải UTF-8. Hãy lưu lại với mã hoá UTF-8.")?;
    let v = retime(read_ai(&t, &v)?, &config()); tr::review(&v, &path(&st["out_dir"])); let n = v.len(); st["segs_vi"] = json!(v); st["current_step"] = json!(3); if let Some(m) = st.as_object_mut() { m.remove("translation_progress"); } save(&st)?; Ok(n)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn ten_thu_muc() { assert_eq!(safe_name("  a/b: \"c\"  d. "), "a_b_c_d"); assert_eq!(safe_name("..."), "untitled"); }
    #[test] fn nap_ban_dich() {
        let s = [json!({"start": 0.0, "end": 1.0, "text": "你好"}), json!({"start": 1.0, "end": 2.0, "text": "再见"})];
        let v = read_ai("```json\n[{\"id\":2,\"text\":\"Tạm biệt\"},{\"id\":1,\"text\":\"Chào!\"}]\n```", &s).unwrap(); assert_eq!((&v[0]["text"], &v[1]["text"]), (&json!("Chào!"), &json!("Tạm biệt.")));
        for bad in ["[]", "[{\"id\":1,\"text\":\"a\"},{\"id\":1,\"text\":\"b\"}]", "[{\"id\":1,\"text\":\"a\"},{\"id\":3,\"text\":\"b\"}]", "[{\"id\":1,\"text\":\"好\"},{\"id\":2,\"text\":\"b\"}]", "x"] { assert!(read_ai(bad, &s).is_err(), "{bad}"); }
    }
}
