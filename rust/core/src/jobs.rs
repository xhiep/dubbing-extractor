//! Các phim trong thư mục output và checkpoint của từng phim.
use serde_json::Value;
use std::path::{Path, PathBuf};
use std::time::SystemTime;

pub const CHECKPOINT: &str = "pipeline_checkpoint.json";
pub const TIMELINE: &str = "dub_timeline.json";
pub const FINAL: [&str; 5] = ["video_sub_viet_long_tieng_chinh_sua.mp4", "video_long_tieng_chinh_sua.mp4", "video_sub_viet_long_tieng.mp4", "video_long_tieng.mp4", "video_sub_viet.mp4"];

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Stage { /** dở: đã xong bước n */ Partial(i64), /** dịch xong, chờ người dùng xem */ Review, /** có giọng, chưa xuất */ Voiced, /** đã có video thành phẩm */ Done }
#[derive(Clone, Debug)]
pub struct Job { pub dir: PathBuf, pub name: String, pub stage: Stage, pub source: String, pub final_video: Option<PathBuf>, pub when: SystemTime }

fn state(dir: &Path) -> Option<Value> { serde_json::from_str(&std::fs::read_to_string(dir.join(CHECKPOINT)).ok()?).ok() }

pub fn list(output: &Path) -> Vec<Job> {
    let mut v: Vec<Job> = std::fs::read_dir(output).into_iter().flatten().flatten().filter(|e| e.path().is_dir()).filter_map(|e| job(&e.path())).collect();
    v.sort_by_key(|j| std::cmp::Reverse(j.when)); v
}
/// None = không phải thư mục phim.
pub fn job(dir: &Path) -> Option<Job> {
    let name = dir.file_name()?.to_string_lossy().into_owned(); if name.starts_with('_') { return None; }
    let st = state(dir); let has_tl = dir.join(TIMELINE).exists(); if st.is_none() && !has_tl { return None; }
    let step = st.as_ref().and_then(|s| s.get("current_step")).and_then(Value::as_i64).unwrap_or(0);
    let final_video = FINAL.iter().map(|f| dir.join(f)).find(|p| p.metadata().is_ok_and(|m| m.len() > 0));
    let stage = if final_video.is_some() { Stage::Done } else if has_tl { Stage::Voiced } else if step == 3 { Stage::Review } else { Stage::Partial(step) };
    let when = [CHECKPOINT, TIMELINE].iter().filter_map(|f| dir.join(f).metadata().ok()?.modified().ok()).max()?;
    let source = st.as_ref().and_then(|s| s.get("source_input")).and_then(Value::as_str).unwrap_or("").to_string();
    Some(Job { dir: dir.into(), name, stage, source, final_video, when })
}
/// Bản dịch đang chờ kiểm tra: (dịch, gốc). None nếu phim không dừng ở bước 3.
pub fn pending(dir: &Path) -> Option<(Vec<Value>, Vec<Value>)> {
    let s = state(dir)?; if s.get("current_step")?.as_i64()? != 3 { return None; }
    let a = |k: &str| s.get(k).and_then(Value::as_array).cloned();
    Some((a("segs_vi")?, a("segs").unwrap_or_default()))
}
pub fn save_reviewed(dir: &Path, segs: Vec<Value>) -> Result<(), String> {
    let mut s = state(dir).filter(|s| s.get("current_step").and_then(Value::as_i64) == Some(3)).ok_or("Không có bản dịch nào đang chờ kiểm tra cho phim này.")?;
    if segs.is_empty() { return Err("Danh sách phân đoạn trống.".into()); }
    s["segs_vi"] = Value::Array(segs);
    crate::write_atomic(&dir.join(CHECKPOINT), &s.to_string()).map_err(|e| format!("Không lưu được bản dịch: {e}"))
}
