//! Sửa timeline: hoàn tác, kéo, cắt, tách, tự khớp, dồn trái, hít nam châm (bản gốc: src/timeline/{commands,autofit,snapping}.py).
use crate::model::*;
use crate::{round_i, round_n};
use std::collections::{HashMap, HashSet};

/// Hoàn tác bằng ảnh chụp cả dự án (vài trăm clip, mỗi ảnh cỡ trăm KB). shortcut: tối đa 100 bước, đổi sang lệnh ngược nếu phim dài hơn nhiều.
#[derive(Default)]
pub struct History { undo: Vec<Project>, redo: Vec<Project>, /** kéo liên tục một thứ thì gộp thành một bước */ group: Option<String> }
impl History {
    pub fn record(&mut self, before: &Project, group: Option<String>) {
        if group.is_some() && group == self.group { return; }
        self.group = group; self.redo.clear(); self.undo.push(before.clone());
        if self.undo.len() > 100 { self.undo.remove(0); }
    }
    /// Kết thúc một lần kéo: thao tác sau là bước mới.
    pub fn end_group(&mut self) { self.group = None; }
    pub fn can_undo(&self) -> bool { !self.undo.is_empty() }
    pub fn can_redo(&self) -> bool { !self.redo.is_empty() }
    pub fn undo(&mut self, p: &mut Project) -> bool { self.group = None; let Some(b) = self.undo.pop() else { return false }; self.redo.push(std::mem::replace(p, b)); true }
    pub fn redo(&mut self, p: &mut Project) -> bool { self.group = None; let Some(b) = self.redo.pop() else { return false }; self.undo.push(std::mem::replace(p, b)); true }
}

/// Kéo mép trái → (start, trim_in, trim_out).
pub fn trim_left(c: &Clip, new_start: i64) -> (i64, i64, i64) {
    let d = round_i((new_start.max(0) - c.start_ms) as f64 * c.speed);
    let max_in = (c.raw_duration_ms - c.trim_out_ms - round_i(MIN_CLIP_MS as f64 * c.speed)).max(0);
    let t = (c.trim_in_ms + d).min(max_in).max(0);
    ((c.start_ms + round_i((t - c.trim_in_ms) as f64 / c.speed)).max(0), t, c.trim_out_ms)
}
/// Kéo mép phải → (start, trim_in, trim_out).
pub fn trim_right(c: &Clip, new_end: i64) -> (i64, i64, i64) {
    let want = round_i((new_end.max(c.start_ms + MIN_CLIP_MS) - c.start_ms) as f64 * c.speed);
    let raw = want.min((c.raw_duration_ms - c.trim_in_ms).max(1)).max(round_i(MIN_CLIP_MS as f64 * c.speed));
    (c.start_ms, c.trim_in_ms, (c.raw_duration_ms - c.trim_in_ms - raw).max(0))
}
/// Tách clip tại `at`; false = điểm tách quá sát mép.
pub fn split(t: &mut Track, id: i64, at: i64) -> bool {
    let Some(i) = t.clips.iter().position(|c| c.id == id) else { return false };
    let c = t.clips[i].clone();
    if at <= c.start_ms + MIN_CLIP_MS || at >= c.end_ms() - MIN_CLIP_MS { return false; }
    let r_in = c.trim_in_ms + round_i((at - c.start_ms) as f64 * c.speed).max(1); let l_out = c.raw_duration_ms - r_in;
    if r_in >= c.raw_duration_ms - c.trim_out_ms || l_out < 0 { return false; }
    let ts = c.target_start_ms.max(at);
    let right = Clip { id: t.next_clip_id(), start_ms: at, trim_in_ms: r_in, target_start_ms: ts, target_end_ms: c.target_end_ms.max(ts + 1), ..c.clone() };
    t.clips[i].trim_out_ms = l_out; t.clips[i].target_end_ms = c.target_end_ms.min(at).max(c.target_start_ms + 1);
    t.clips.insert(i + 1, right); true
}

/// Điểm hít: 0, đầu phát, cửa sổ phụ đề, mép clip / phụ đề khác, mốc, chỗ chuyển cảnh.
pub fn snap_points(p: &Project, playhead: i64, no_clips: &HashSet<i64>, no_subs: &HashSet<i64>) -> Vec<i64> {
    let mut v = vec![0, playhead.max(0)];
    v.extend(p.markers.iter().map(|m| m.time_ms)); v.extend(&p.scene_cuts);
    for c in p.tracks.iter().flat_map(|t| &t.clips) { v.extend([c.target_start_ms, c.target_end_ms]); if !no_clips.contains(&c.id) { v.extend([c.start_ms, c.end_ms()]); } }
    for s in &p.subtitles { if !no_subs.contains(&s.id) { v.extend([s.start_ms, s.end_ms]); } }
    v.sort_unstable(); v.dedup(); v
}
fn nearest(points: &[i64], v: i64) -> Option<i64> { points.iter().copied().min_by_key(|p| (p - v).abs()) }
pub fn snap(v: i64, points: &[i64], within: i64) -> i64 { nearest(points, v).filter(|n| within > 0 && (n - v).abs() <= within).unwrap_or(v) }
/// Hít mép đầu hoặc mép cuối → (vị trí mới, vạch dẫn).
pub fn snap_move(start: i64, dur: i64, points: &[i64], within: i64) -> (i64, Option<i64>) {
    let start = start.max(0); let end = start + dur.max(1);
    let (Some(a), Some(b)) = (nearest(points, start), nearest(points, end)) else { return (start, None) };
    let (da, db) = ((a - start).abs(), (b - end).abs());
    if within <= 0 { (start, None) } else if da <= within && da <= db { (a.max(0), Some(a)) } else if db <= within { ((b - dur).max(0), Some(b)) } else { (start, None) }
}

#[derive(Default, Debug, PartialEq)]
pub struct Fit { pub fitted: usize, pub borrowed: usize, pub red: Vec<i64> }
/// Khớp mọi clip vào cửa sổ phụ đề; thiếu chỗ thì mượn khoảng trống trước câu sau; còn lại báo đỏ.
pub fn autofit(clips: &mut [Clip], max_speed: f64, borrow: bool, gap: i64) -> Fit {
    let mut r = Fit::default(); let mut o: Vec<usize> = (0..clips.len()).collect();
    // `target_start or start` của bản gốc: cửa sổ bắt đầu ở 0 thì xếp theo vị trí clip
    o.sort_by_key(|&i| (if clips[i].target_start_ms != 0 { clips[i].target_start_ms } else { clips[i].start_ms }, clips[i].id));
    let mut prev_end = 0;
    for (k, &i) in o.iter().enumerate() {
        let next = o.get(k + 1).map(|&j| clips[j].target_start_ms); let c = &mut clips[i];
        let (ts, te) = (c.target_start_ms.max(0), c.target_end_ms.max(c.target_start_ms.max(0) + 1)); let raw = c.trimmed_raw_ms();
        let start = if k > 0 { ts.max(prev_end + gap) } else { ts };
        c.start_ms = start;
        let need = raw as f64 / (te - ts) as f64;
        if raw <= te - ts { c.speed = 1.0; r.fitted += 1; }
        else if need <= max_speed {
            c.speed = round_n(need, 4);
            if c.end_ms() > te && c.speed + 0.001 <= max_speed { c.speed = round_n((c.speed + 0.001).min(max_speed), 4); }
            r.fitted += 1;
        } else {
            c.speed = round_n(max_speed, 3);
            let dur = round_i(raw as f64 / c.speed); let end = next.map_or(start + dur, |n| n - gap);
            let early = 0.max(if k > 0 { prev_end + gap } else { 0 }).max(ts - 150);
            if borrow && end >= start + dur { r.borrowed += 1; }
            else if borrow && early < start && end - early >= dur { c.start_ms = early.max(end - dur); r.borrowed += 1; }
            else { r.red.push(c.id); }
        }
        prev_end = c.end_ms();
    }
    r
}
#[derive(Default, Debug, PartialEq)]
pub struct Pack { pub moved: usize, pub recovered_ms: i64, pub max_lag_ms: i64 }
/// Dồn các clip sau `anchor` về trái, càng gần phụ đề của chúng càng tốt (None = cả track).
pub fn pack_left(clips: &mut [Clip], anchor: Option<i64>, gap: i64) -> Pack {
    let mut r = Pack::default(); let gap = gap.max(0); let mut o: Vec<usize> = (0..clips.len()).collect(); o.sort_by_key(|&i| (clips[i].start_ms, clips[i].id));
    let (from, mut cur) = match anchor { None => (0, 0), Some(a) => match o.iter().position(|&i| clips[i].id == a) { Some(k) => (k + 1, clips[o[k]].end_ms() + gap), None => return r } };
    for &i in &o[from..] {
        let c = &mut clips[i]; let n = c.target_start_ms.max(cur);
        if n < c.start_ms { r.moved += 1; r.recovered_ms += c.start_ms - n; c.start_ms = n; }
        r.max_lag_ms = r.max_lag_ms.max(c.start_ms - c.target_start_ms); cur = cur.max(c.end_ms() + gap);
    }
    r
}

/// Dời phụ đề, không cho đè nhau. `before` = vị trí lúc bắt đầu kéo.
pub fn move_subs(p: &mut Project, ids: &HashSet<i64>, delta: i64, before: &HashMap<i64, (i64, i64)>) {
    let min = ids.iter().filter_map(|i| before.get(i)).map(|b| b.0).min().unwrap_or(0); let d = delta.max(-min);
    for s in &mut p.subtitles { if let Some(&(a, b)) = before.get(&s.id) { (s.start_ms, s.end_ms) = if ids.contains(&s.id) { ((a + d).max(0), (a + d).max(0) + (b - a).max(MIN_SUB_MS)) } else { (a, b) }; } }
    let mut o: Vec<usize> = (0..p.subtitles.len()).collect(); o.sort_by_key(|&i| { let s = &p.subtitles[i]; (s.start_ms, !ids.contains(&s.id), s.id) });
    let mut cur = 0;
    for (k, &i) in o.iter().enumerate() { let s = &mut p.subtitles[i]; if k > 0 && s.start_ms < cur { let d = s.duration_ms(); s.start_ms = cur; s.end_ms = cur + d; } cur = s.end_ms; }
}
/// Mốc mới khi kéo mép trái / phải phụ đề, không lấn sang phụ đề bên cạnh.
pub fn sub_trim(p: &Project, s: &Subtitle, left: bool, to: i64) -> (i64, i64) {
    let others = || p.subtitles.iter().filter(|o| o.id != s.id);
    if left { let lo = others().filter(|o| o.end_ms <= s.start_ms).map(|o| o.end_ms).max().unwrap_or(0); (to.min(s.end_ms - MIN_SUB_MS).max(lo), s.end_ms) }
    else { let lo = s.start_ms + MIN_SUB_MS; let hi = others().filter(|o| o.start_ms >= s.end_ms).map(|o| o.start_ms).min().unwrap_or(i64::MAX).max(lo); (s.start_ms, to.max(lo).min(hi)) }
}
/// Đổi chữ của clip và phụ đề đi kèm.
pub fn set_text(p: &mut Project, clip: i64, text: &str) {
    for t in &mut p.tracks { if let Some(c) = t.clip_mut(clip) { c.text = text.into(); } }
    if let Some(s) = p.subtitles.iter_mut().find(|s| s.clip_id == Some(clip)) { s.text = text.into(); }
}
