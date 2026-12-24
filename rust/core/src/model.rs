//! Timeline lồng tiếng: `dub_timeline.json` v2 và chuyển đổi từ v1 (bản gốc: src/timeline/model.py).
use crate::{round_i, round_n};
use serde_json::{json, Map, Value};
use std::collections::HashSet;
use std::path::Path;

pub const SPEED_MIN_SAFE: f64 = 0.85;
pub const SPEED_MAX_SAFE: f64 = 1.30;
pub const SPEED_MIN_HARD: f64 = 0.25;
pub const SPEED_MAX_HARD: f64 = 4.0;
pub const MIN_CLIP_MS: i64 = 40;
pub const MIN_SUB_MS: i64 = 100;
pub const MAX_MUSIC_VOLUME: f64 = 4.0;

type R<T> = Result<T, String>;

/// `int(v)` của Python cho giá trị JSON; thiếu khoá thì lấy `d`.
fn int(v: Option<&Value>, d: i64) -> R<i64> {
    match v {
        None => Ok(d),
        Some(Value::Number(n)) => n.as_i64().or_else(|| n.as_f64().map(|f| f.trunc() as i64)).ok_or_else(|| format!("số không hợp lệ: {n}")),
        Some(Value::Bool(b)) => Ok(*b as i64),
        Some(Value::String(s)) => s.trim().parse().map_err(|_| format!("số không hợp lệ: {s:?}")),
        Some(o) => Err(format!("số không hợp lệ: {o}")),
    }
}
fn float(v: Option<&Value>, d: f64) -> R<f64> {
    match v {
        None => Ok(d),
        Some(Value::Number(n)) => n.as_f64().ok_or_else(|| format!("số không hợp lệ: {n}")),
        Some(Value::Bool(b)) => Ok(*b as i64 as f64),
        Some(Value::String(s)) => s.trim().parse().map_err(|_| format!("số không hợp lệ: {s:?}")),
        Some(o) => Err(format!("số không hợp lệ: {o}")),
    }
}
/// `bool(v)` của Python.
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64() != Some(0.0),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn text(v: Option<&Value>, d: &str) -> String {
    match v { None => d.into(), Some(Value::String(s)) => s.clone(), Some(Value::Null) => "None".into(), Some(o) => o.to_string() }
}
fn list<'a>(v: &'a Value, k: &str) -> &'a [Value] { v.get(k).and_then(Value::as_array).map_or(&[], |a| a.as_slice()) }

pub fn sec_to_ms(s: f64) -> i64 { round_i(s * 1000.0).max(0) }
pub fn timecode(ms: i64) -> String { let ms = ms.max(0); format!("{:02}:{:02}.{:03}", ms / 60_000, ms % 60_000 / 1000, ms % 1000) }
pub fn clamp_video_speed(v: f64) -> f64 { if !v.is_finite() || v <= 0.0 { 1.0 } else { round_n(v.clamp(0.5, 4.0), 2) } }

#[derive(Clone, Debug, PartialEq)]
pub struct Clip {
    pub id: i64, pub raw_audio: String, pub start_ms: i64, pub raw_duration_ms: i64, pub speed: f64, pub volume: f64, pub mute: bool,
    pub trim_in_ms: i64, pub trim_out_ms: i64, pub target_start_ms: i64, pub target_end_ms: i64, pub text: String,
    /// Chữ đã dùng để tạo `raw_audio`; rỗng = không rõ (timeline cũ).
    pub voice_text: String,
}
impl Clip {
    fn normalized(mut self) -> Clip {
        self.start_ms = self.start_ms.max(0);
        self.raw_duration_ms = self.raw_duration_ms.max(1);
        self.speed = self.speed.clamp(SPEED_MIN_HARD, SPEED_MAX_HARD);
        self.volume = self.volume.clamp(0.0, 3.0);
        self.trim_in_ms = self.trim_in_ms.max(0);
        self.trim_out_ms = self.trim_out_ms.max(0);
        if self.trim_in_ms + self.trim_out_ms >= self.raw_duration_ms {
            self.trim_in_ms = self.trim_in_ms.min(self.raw_duration_ms - 1);
            self.trim_out_ms = self.trim_out_ms.min((self.raw_duration_ms - 1 - self.trim_in_ms).max(0));
        }
        self.target_start_ms = self.target_start_ms.max(0);
        self.target_end_ms = self.target_end_ms.max(self.target_start_ms + 1);
        self
    }
    pub fn trimmed_raw_ms(&self) -> i64 { (self.raw_duration_ms - self.trim_in_ms - self.trim_out_ms).max(1) }
    pub fn duration_ms(&self) -> i64 { round_i(self.trimmed_raw_ms() as f64 / self.speed).max(MIN_CLIP_MS) }
    pub fn end_ms(&self) -> i64 { self.start_ms + self.duration_ms() }
    pub fn overflows_target(&self) -> bool { self.end_ms() > self.target_end_ms || self.start_ms < self.target_start_ms }
    /// Chữ đã đổi so với chữ mà giọng đang đọc (bỏ qua khác biệt khoảng trắng).
    pub fn voice_stale(&self) -> bool { !self.voice_text.is_empty() && !self.voice_text.split_whitespace().eq(self.text.split_whitespace()) }
    pub fn speed_warning(&self) -> bool { !(SPEED_MIN_SAFE..=SPEED_MAX_SAFE).contains(&self.speed) }
    fn from_json(raw: &Value, default_id: i64) -> R<Clip> {
        let empty = json!({}); let t = raw.get("target").filter(|t| truthy(Some(t))).unwrap_or(&empty);
        let start_ms = int(raw.get("start_ms").or(t.get("start_ms")), 0)?;
        let target_start_ms = int(t.get("start_ms"), start_ms)?;
        let raw_duration_ms = int(raw.get("raw_duration_ms"), 1)?; let speed = float(raw.get("speed"), 1.0)?;
        let target_end_ms = match t.get("end_ms") {
            None | Some(Value::Null) => target_start_ms + round_i(raw_duration_ms as f64 / speed.max(SPEED_MIN_HARD)).max(MIN_CLIP_MS),
            v => int(v, 0)?,
        };
        Ok(Clip {
            id: int(raw.get("id"), default_id)?, raw_audio: text(raw.get("raw_audio"), ""), start_ms, raw_duration_ms, speed, volume: float(raw.get("volume"), 1.0)?,
            mute: truthy(raw.get("mute")), trim_in_ms: int(raw.get("trim_in_ms"), 0)?, trim_out_ms: int(raw.get("trim_out_ms"), 0)?, target_start_ms, target_end_ms,
            text: text(raw.get("text"), ""), voice_text: text(raw.get("voice_text"), ""),
        }.normalized())
    }
    fn to_json(&self) -> Value {
        let mut v = json!({"id": self.id, "raw_audio": self.raw_audio, "start_ms": self.start_ms, "raw_duration_ms": self.raw_duration_ms, "speed": round_n(self.speed, 4),
            "volume": round_n(self.volume, 3), "mute": self.mute, "target": {"start_ms": self.target_start_ms, "end_ms": self.target_end_ms}, "text": self.text});
        if !self.voice_text.is_empty() { v["voice_text"] = json!(self.voice_text); }
        if self.trim_in_ms != 0 { v["trim_in_ms"] = json!(self.trim_in_ms); }
        if self.trim_out_ms != 0 { v["trim_out_ms"] = json!(self.trim_out_ms); }
        v
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Track { pub id: String, pub kind: String, pub clips: Vec<Clip>, pub mute: bool, pub solo: bool }
impl Track {
    pub fn clip(&self, id: i64) -> Option<&Clip> { self.clips.iter().find(|c| c.id == id) }
    pub fn clip_mut(&mut self, id: i64) -> Option<&mut Clip> { self.clips.iter_mut().find(|c| c.id == id) }
    pub fn next_clip_id(&self) -> i64 { self.clips.iter().map(|c| c.id).max().unwrap_or(0).max(0) + 1 }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Marker { pub time_ms: i64, pub label: String }

#[derive(Clone, Debug, PartialEq)]
pub struct Subtitle { pub id: i64, pub start_ms: i64, pub end_ms: i64, pub text: String, pub clip_id: Option<i64> }
impl Subtitle {
    pub fn duration_ms(&self) -> i64 { (self.end_ms - self.start_ms).max(MIN_SUB_MS) }
    fn from_json(raw: &Value, default_id: i64) -> R<Subtitle> {
        let start_ms = int(raw.get("start_ms"), 0)?.max(0);
        Ok(Subtitle { id: int(raw.get("id"), default_id)?, start_ms, end_ms: int(raw.get("end_ms"), start_ms + MIN_SUB_MS)?.max(start_ms + MIN_SUB_MS), text: text(raw.get("text"), ""),
            clip_id: match raw.get("clip_id") { None | Some(Value::Null) => None, v => Some(int(v, 0)?) } })
    }
    fn to_json(&self) -> Value {
        let mut v = json!({"id": self.id, "start_ms": self.start_ms, "end_ms": self.end_ms, "text": self.text});
        if let Some(c) = self.clip_id { v["clip_id"] = json!(c); }
        v
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Project {
    pub video: String, pub fps: f64, pub audio_track: String, pub source_volume: f64, pub music_volume: f64, pub dub_volume: f64, pub ducking: bool,
    pub tracks: Vec<Track>, pub subtitles: Vec<Subtitle>, pub markers: Vec<Marker>, pub scene_cuts: Vec<i64>,
    /// None = chưa chỉnh trong tab Biên tập: không ghi khoá này ra tệp.
    pub video_speed: Option<f64>,
}
impl Project {
    /// Track lồng tiếng đầu tiên (`from_json` luôn bảo đảm có).
    pub fn dub(&self) -> &Track { self.tracks.iter().find(|t| t.kind == "dub").unwrap_or(&self.tracks[0]) }
    pub fn dub_mut(&mut self) -> &mut Track { let i = self.tracks.iter().position(|t| t.kind == "dub").unwrap_or(0); &mut self.tracks[i] }
    pub fn duration_ms(&self, video_ms: i64) -> i64 {
        let c = self.tracks.iter().flat_map(|t| &t.clips).map(|c| c.end_ms().max(c.target_end_ms)).max().unwrap_or(0);
        1.max(video_ms).max(c).max(self.subtitles.iter().map(|s| s.end_ms).max().unwrap_or(0))
    }
    pub fn from_json(data: &Value) -> R<Project> {
        let v = migrate_v1(data)?; let v = &v;
        let mut tracks = vec![];
        for t in list(v, "tracks") {
            let clips = list(t, "clips").iter().enumerate().map(|(i, c)| Clip::from_json(c, i as i64 + 1)).collect::<R<Vec<_>>>()?;
            tracks.push(Track { id: text(t.get("id"), "A2"), kind: text(t.get("type"), "dub"), clips, mute: truthy(t.get("mute")), solo: truthy(t.get("solo")) });
        }
        if !tracks.iter().any(|t| t.kind == "dub") { tracks.push(Track { id: "A2".into(), kind: "dub".into(), clips: vec![], mute: false, solo: false }); }
        let subtitles = if v.get("subtitles").is_some_and(|s| !s.is_null()) {
            list(v, "subtitles").iter().enumerate().map(|(i, s)| Subtitle::from_json(s, i as i64 + 1)).collect::<R<Vec<_>>>()?
        } else {
            let mut c: Vec<&Clip> = tracks.iter().filter(|t| t.kind == "dub").flat_map(|t| &t.clips).collect();
            if c.is_empty() { c = tracks.iter().flat_map(|t| &t.clips).collect(); }
            subtitles_from_clips(&c)
        };
        let markers = list(v, "markers").iter().map(|m| Ok(Marker { time_ms: int(m.get("time_ms"), 0)?.max(0), label: text(m.get("label"), "") })).collect::<R<Vec<_>>>()?;
        let mut scene_cuts = list(v, "scene_cuts").iter().map(|c| Ok(int(Some(c), 0)?.max(0))).collect::<R<Vec<_>>>()?;
        scene_cuts.sort_unstable(); scene_cuts.dedup();
        Ok(Project {
            video: text(v.get("video"), ""), fps: float(v.get("fps"), 30.0)?.max(1.0), audio_track: text(v.get("audio_track"), ""), source_volume: float(v.get("source_volume"), 0.0)?.clamp(0.0, 1.0),
            music_volume: float(v.get("music_volume"), 0.0)?.clamp(0.0, MAX_MUSIC_VOLUME), dub_volume: float(v.get("dub_volume"), 1.0)?.clamp(0.0, 3.0), ducking: truthy(v.get("ducking")),
            tracks, subtitles, markers, scene_cuts,
            video_speed: v.get("video_speed").filter(|s| !s.is_null()).map(|s| clamp_video_speed(float(Some(s), 1.0).unwrap_or(1.0))),
        })
    }
    pub fn to_json(&self) -> Value {
        let mut v = json!({
            "version": 2, "video": self.video, "fps": self.fps, "audio_track": self.audio_track, "source_volume": round_n(self.source_volume, 3), "music_volume": round_n(self.music_volume, 3),
            "dub_volume": round_n(self.dub_volume, 3), "ducking": self.ducking,
            "tracks": self.tracks.iter().map(|t| json!({"id": t.id, "type": t.kind, "mute": t.mute, "solo": t.solo, "clips": t.clips.iter().map(Clip::to_json).collect::<Vec<_>>()})).collect::<Vec<_>>(),
            "subtitles": self.subtitles.iter().map(Subtitle::to_json).collect::<Vec<_>>(),
            "markers": self.markers.iter().map(|m| json!({"time_ms": m.time_ms, "label": m.label})).collect::<Vec<_>>(), "scene_cuts": self.scene_cuts,
        });
        if let Some(s) = self.video_speed { v["video_speed"] = json!(clamp_video_speed(s)); }
        v
    }
    /// Đọc `dub_timeline.json`; bản v1 được sao lưu `.bak` rồi ghi lại thành v2.
    pub fn load(path: &Path) -> R<Project> {
        let s = std::fs::read_to_string(path).map_err(|e| format!("Không đọc được {}: {e}", path.display()))?;
        let raw: Value = serde_json::from_str(s.trim_start_matches('\u{feff}')).map_err(|e| format!("{} hỏng: {e}", path.display()))?;
        let p = Project::from_json(&raw)?;
        if int(raw.get("version"), 1)? < 2 {
            let bak = path.with_extension("json.bak");
            if !bak.exists() { std::fs::copy(path, &bak).map_err(|e| format!("Không sao lưu được timeline cũ: {e}"))?; }
            p.save(path)?;
        }
        Ok(p)
    }
    pub fn save(&self, path: &Path) -> R<()> {
        crate::write_atomic(path, &serde_json::to_string_pretty(&self.to_json()).map_err(|e| e.to_string())?).map_err(|e| format!("Không lưu được timeline: {e}"))
    }
}

fn subtitles_from_clips(clips: &[&Clip]) -> Vec<Subtitle> {
    let mut o = clips.to_vec(); o.sort_by_key(|c| (c.target_start_ms, c.id));
    let (mut used, mut next, mut out) = (HashSet::new(), 1, vec![]);
    for c in o {
        let mut id = if c.id > 0 && !used.contains(&c.id) { c.id } else { next };
        while used.contains(&id) { id += 1; }
        used.insert(id); next = next.max(id + 1);
        out.push(Subtitle { id, start_ms: c.target_start_ms, end_ms: c.target_end_ms.max(c.target_start_ms + MIN_SUB_MS), text: c.text.clone(), clip_id: Some(c.id) });
    }
    out
}

fn migrate_v1(d: &Value) -> R<Value> {
    if int(d.get("version"), 1)? >= 2 || d.get("tracks").is_some() { return Ok(d.clone()); }
    let mut clips = vec![];
    for (i, e) in list(d, "entries").iter().enumerate() {
        let start = sec_to_ms(float(e.get("start"), 0.0)?); let end = sec_to_ms(float(e.get("end"), 0.0)?).max(start + MIN_CLIP_MS); let slot = end - start;
        let raw = sec_to_ms(float(e.get("raw_duration").or(e.get("duration")), slot as f64 / 1000.0)?).max(1);
        clips.push(json!({"id": int(e.get("id"), i as i64 + 1)?, "raw_audio": text(e.get("raw_audio").or(e.get("audio")), ""), "start_ms": start, "raw_duration_ms": raw,
            "speed": round_n(raw as f64 / slot as f64, 4).clamp(SPEED_MIN_HARD, SPEED_MAX_HARD), "volume": 1.0, "mute": false, "target": {"start_ms": start, "end_ms": end}, "text": text(e.get("text"), "")}));
    }
    let mut m = Map::new();
    for k in ["video", "fps", "audio_track", "source_volume", "dub_volume", "ducking"] { if let Some(v) = d.get(k) { m.insert(k.into(), v.clone()); } }
    m.insert("version".into(), json!(2)); m.insert("tracks".into(), json!([{"id": "A2", "type": "dub", "mute": false, "solo": false, "clips": clips}]));
    Ok(Value::Object(m))
}

/// Clip đè lên clip khác cùng track (cảnh báo vàng).
pub fn overlapping(clips: &[Clip]) -> HashSet<i64> {
    let mut o: Vec<&Clip> = clips.iter().collect(); o.sort_by_key(|c| (c.start_ms, c.id));
    o.windows(2).filter(|w| w[0].end_ms() > w[1].start_ms).flat_map(|w| [w[0].id, w[1].id]).collect()
}
