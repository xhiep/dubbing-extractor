//! Tab "Biên tập": khung hình + câu đang chọn ở trên, dòng thời gian ở dưới.
use crate::{play::Player, ui, wave, App};
use dub_core::{edit::{self, History}, jobs, model::{self, Project, timecode}};
use eframe::egui::{self, Color32, RichText};
use serde_json::json;
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::time::Instant;

#[derive(Clone, Copy, PartialEq, Debug)]
enum Grab { Move, Left, Right, /** Alt + kéo mép: co giãn tốc độ đọc */ SpeedLeft, SpeedRight, Volume }
#[derive(Clone, Copy, PartialEq, Debug)]
enum Item { Clip(i64), Sub(i64) }
#[derive(Clone, Copy, PartialEq, Debug)]
enum Act { /** `off` = chuột cách mép đầu bao nhiêu mili giây */ Item { item: Item, grab: Grab, off: i64 }, /** kéo vạch thời gian */ Scrub, Map, /** quét chọn nhiều câu, từ (mili giây, y) */ Box(i64, f32) }

pub struct Film {
    pub dir: PathBuf, pub p: Project, video: PathBuf, dims: Option<(u32, u32)>, hist: History, sel: Option<Item>, /** các câu đang chọn */ many: HashSet<i64>, head: i64, view: f64, /** pixel mỗi mili giây */ zoom: f64,
    /** đang kéo gì, và dự án lúc bắt đầu kéo */ drag: Option<(Act, Project)>, guide: Option<i64>, dirty: Option<Instant>, player: Player, waves: wave::Waves, /** mức cũ của tiếng gốc, nhạc khi bấm tắt */ was: [f64; 2], bad: Vec<i64>, stale_bad: bool,
}

impl Film {
    pub fn open(root: &Path, dir: &Path, ctx: &egui::Context) -> Result<Film, String> {
        let p = Project::load(&dir.join(jobs::TIMELINE))?; let mut player = Player::new(root);
        let video = ["video_nen_da_che.mp4", p.video.as_str()].iter().map(|f| dir.join(f)).find(|f| f.is_file()).ok_or("Không thấy tệp video của phim này trong thư mục.")?;
        let dims = player.dims(&video); if let Some(d) = dims { player.seek(&video, d, 0, ctx); }
        let waves = wave::Waves::load(player.ffmpeg.clone(), &root.join("output/_preview_cache"), dir, p.dub().clips.iter().map(|c| c.raw_audio.clone()).collect(), ctx); let first = p.dub().clips.first().map(|c| c.id);
        Ok(Film { dir: dir.into(), video, dims, hist: Default::default(), sel: first.map(Item::Clip), many: first.into_iter().collect(), waves, was: [p.source_volume, p.music_volume], head: 0, view: 0.0, zoom: 0.06, drag: None, guide: None, dirty: None, player, bad: vec![], stale_bad: true, p })
    }
    pub fn save(&mut self) -> Result<(), String> { if self.dirty.is_some() { self.p.save(&self.dir.join(jobs::TIMELINE))?; self.dirty = None; } Ok(()) }
    fn touch(&mut self) { self.dirty = Some(Instant::now()); self.stale_bad = true; }
    /// Ghi một bước hoàn tác rồi sửa.
    fn change(&mut self, group: Option<String>, f: impl FnOnce(&mut Project)) { self.hist.record(&self.p, group); f(&mut self.p); self.touch(); }
    fn go(&mut self, ms: i64, ctx: &egui::Context) { self.head = ms.clamp(0, self.p.duration_ms(0)); if let Some(d) = self.dims { let v = self.video.clone(); self.player.seek(&v, d, self.head, ctx); } }
    fn select(&mut self, id: i64, ctx: &egui::Context) { self.pick(id); if let Some(s) = self.p.dub().clip(id).map(|c| c.start_ms) { self.view = (s as f64 - 3000.0).max(0.0); self.go(s, ctx); } }
    fn pick(&mut self, id: i64) { self.sel = Some(Item::Clip(id)); self.many = HashSet::from([id]); }
    /// Sửa mọi câu đang chọn trong một bước hoàn tác.
    fn each(&mut self, f: impl Fn(&mut model::Clip)) { let ids = self.many.clone(); if !ids.is_empty() { self.change(None, |p| for c in p.dub_mut().clips.iter_mut().filter(|c| ids.contains(&c.id)) { f(c); }); } }
    fn delete(&mut self) { let ids = std::mem::take(&mut self.many); if !ids.is_empty() { self.change(None, |p| p.dub_mut().clips.retain(|c| !ids.contains(&c.id))); self.sel = None; } }
    fn fit(&mut self) { self.each(|c| { c.start_ms = c.target_start_ms; c.speed = (c.trimmed_raw_ms() as f64 / (c.target_end_ms - c.target_start_ms) as f64).clamp(1.0, model::SPEED_MAX_SAFE); }); }
    /// Các câu cần xem: đè nhau, tràn khỏi phụ đề, quá nhanh / quá chậm, giọng chưa đọc chữ mới.
    fn bad(&mut self) -> &[i64] {
        if self.stale_bad { self.stale_bad = false; let c = &self.p.dub().clips; let o = model::overlapping(c); let mut v: Vec<_> = c.iter().filter(|c| o.contains(&c.id) || c.overflows_target() && c.end_ms() - c.target_end_ms > 300 || c.speed_warning() || c.voice_stale()).map(|c| (c.start_ms, c.id)).collect(); v.sort_unstable(); self.bad = v.into_iter().map(|x| x.1).collect(); }
        &self.bad
    }
    pub fn voice_done(&mut self, id: i64, file: String, ms: i64, text: String) {
        self.waves.add(&file);
        self.change(None, |p| if let Some(c) = p.dub_mut().clip_mut(id) { c.raw_audio = file; c.raw_duration_ms = ms.max(1); c.trim_in_ms = 0; c.trim_out_ms = 0; c.voice_text = text; c.speed = (ms as f64 / (c.target_end_ms - c.target_start_ms) as f64).clamp(1.0, model::SPEED_MAX_SAFE); });
    }
}

pub fn ui(app: &mut App, ui: &mut egui::Ui) {
    let ctx = ui.ctx().clone(); let locked = app.run.is_some(); let voicing = app.side.is_some();
    if app.film.is_none() {
        ui::card(ui, |ui| { ui::h2(ui, "Chưa mở phim nào"); ui::sub(ui, "Làm xong một phim ở tab Làm phim thì phim tự mở ở đây, hoặc chọn một phim đã làm."); ui.add_space(6.0); if ui::primary(ui, "Chọn phim").clicked() { app.go(crate::Tab::Films); } });
        return;
    }
    let (mut say, mut errs) = (None, vec![]);
    if let Some(f) = &mut app.film {
        let (at, e) = f.player.poll(&ctx); if let Some(t) = at { f.head = t; } errs.extend(e);
        if f.drag.is_none() && f.dirty.is_some_and(|t| t.elapsed().as_secs_f32() > 1.0) { if let Err(e) = f.save() { f.dirty = Some(Instant::now() + std::time::Duration::from_secs(20)); errs.push(e); } }
        if f.dirty.is_some() { ctx.request_repaint_after(std::time::Duration::from_millis(1100)); }
        keys(f, &ctx, locked);
        ui.add_enabled_ui(!locked, |ui| {
            let w = ui.available_width(); let side = (w * 0.4).clamp(320.0, 480.0); let h = ((ctx.content_rect().height() - 590.0).max(284.0)).min((w - side) * 0.6);
            ui.horizontal_top(|ui| {
                ui.spacing_mut().item_spacing.x = ui::GAP; let col = egui::Layout::top_down(egui::Align::Min);
                ui.allocate_ui_with_layout(egui::vec2(w - side - ui::GAP, h + 60.0), col, |ui| ui::card(ui, |ui| screen(f, ui, h)));
                ui.allocate_ui_with_layout(egui::vec2(side, h + 60.0), col, |ui| ui::card(ui, |ui| { ui.set_min_height(h + 26.0); say = inspector(f, ui, voicing); }));
            });
            ui::card(ui, |ui| { tools(f, ui); ui.add_space(6.0); if let Some(x) = timeline(f, ui, voicing) { say = Some(x); } });
        });
    }
    for e in errs { app.toast_err(&e); }
    if let Some((id, text)) = say {
        let Some(f) = &app.film else { return }; let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs());
        let path = f.dir.join("dub_segments").join(format!("seg_{id:04}_raw_{t}.wav")); app.regen = Some((f.dir.clone(), id, text.clone()));
        app.side("regen", json!({"cmd": "say", "text": text, "path": path, "key": true}));
    }
    ui.add_space(70.0);
}

fn keys(f: &mut Film, ctx: &egui::Context, locked: bool) {
    if locked || ctx.egui_wants_keyboard_input() { return; }
    use egui::{Key, Modifiers as M}; let k = |m, k| ctx.input_mut(|i| i.consume_key(m, k));
    if k(M::CTRL | M::SHIFT, Key::Z) || k(M::CTRL, Key::Y) { if f.hist.redo(&mut f.p) { f.touch(); } }
    else if k(M::CTRL, Key::Z) { if f.hist.undo(&mut f.p) { f.touch(); } }
    if k(M::NONE, Key::Space) { toggle(f, ctx); }
    if k(M::NONE, Key::S) { cut(f); }
    if k(M::NONE, Key::Delete) { f.delete(); }
    if k(M::CTRL, Key::A) { f.many = f.p.dub().clips.iter().map(|c| c.id).collect(); }
    let step = (1000.0 / f.p.fps) as i64; for (key, d) in [(Key::ArrowLeft, -step), (Key::ArrowRight, step)] { if k(M::SHIFT, key) { f.go(f.head + d.signum() * 1000, ctx); } else if k(M::NONE, key) { f.go(f.head + d, ctx); } }
}
fn toggle(f: &mut Film, ctx: &egui::Context) { if f.player.playing.is_some() { f.player.stop(); } else if let Some(d) = f.dims { let (dir, v, at) = (f.dir.clone(), f.video.clone(), f.head); f.player.play(&dir, &v, d, &f.p, at, ctx); } }
fn cut(f: &mut Film) { let Some(Item::Clip(id)) = f.sel else { return }; let at = f.head; let mut p = f.p.clone(); if edit::split(p.dub_mut(), id, at) { f.change(None, |x| *x = p); } }

fn screen(f: &mut Film, ui: &mut egui::Ui, h: f32) {
    let ctx = ui.ctx().clone(); let (r, resp) = ui.allocate_exact_size(egui::vec2(ui.available_width(), h), egui::Sense::click());
    resp.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, true, "Khung hình, bấm để phát hoặc dừng"));
    ui.painter().rect_filled(r, 12.0, Color32::BLACK);
    if let (Some(t), Some((w, h))) = (&f.player.tex, f.dims) {
        let k = (r.width() / w as f32).min(r.height() / h as f32); let v = egui::Rect::from_center_size(r.center(), egui::vec2(w as f32, h as f32) * k);
        ui.painter().image(t.id(), v, egui::Rect::from_min_max(egui::pos2(0.0, 0.0), egui::pos2(1.0, 1.0)), Color32::WHITE);
        if let Some(s) = f.p.subtitles.iter().find(|s| s.start_ms <= f.head && f.head < s.end_ms) {
            let font = egui::FontId::new((v.height() * 0.05).max(12.0), ui::bold());
            let line = |c| ui.painter().layout(s.text.clone(), font.clone(), c, v.width() * 0.9); let g = line(Color32::WHITE); let b = line(Color32::BLACK);
            let at = egui::pos2(v.center().x - g.size().x / 2.0, v.bottom() - v.height() * 0.07 - g.size().y);
            for d in [(-1.5, 0.0), (1.5, 0.0), (0.0, -1.5), (0.0, 1.5)] { ui.painter().galley(at + egui::vec2(d.0, d.1), b.clone(), Color32::BLACK); }
            ui.painter().galley(at, g, Color32::WHITE);
        }
    } else { ui.painter().text(r.center(), egui::Align2::CENTER_CENTER, "Đang lấy khung hình…", egui::FontId::proportional(14.0), Color32::from_gray(150)); }
    if resp.clicked() { toggle(f, &ctx); }
    ui.horizontal(|ui| {
        let wait = matches!(f.player.playing, Some((_, None, _)));
        if ui::primary(ui, if f.player.playing.is_some() { "⏸ Dừng" } else { "▶ Phát" }).on_hover_text("Phím cách").clicked() { toggle(f, &ctx); }
        ui.label(RichText::new(format!("{} / {}", timecode(f.head), timecode(f.p.duration_ms(0)))).monospace().color(ui::gray(70)));
        if wait { ui.add(egui::Spinner::new()); }
    });
}

/// Trả (câu, chữ) khi bấm đọc lại giọng.
fn inspector(f: &mut Film, ui: &mut egui::Ui, voicing: bool) -> Option<(i64, String)> {
    let ctx = ui.ctx().clone(); let mut say = None;
    let id = match f.sel { Some(Item::Clip(id)) => id, Some(Item::Sub(s)) => match f.p.subtitles.iter().find(|x| x.id == s).cloned() {
        Some(s) if s.clip_id.is_none_or(|c| f.p.dub().clip(c).is_none()) => {
            ui::h2(ui, "Phụ đề"); let mut t = s.text.clone();
            if ui::name(ui.add(egui::TextEdit::multiline(&mut t).desired_rows(3).desired_width(f32::INFINITY)), "Lời phụ đề").changed() { f.change(Some(format!("chu{}", s.id)), |p| if let Some(x) = p.subtitles.iter_mut().find(|x| x.id == s.id) { x.text = t; }); }
            ui::sub(ui, &format!("{} → {}", timecode(s.start_ms), timecode(s.end_ms))); return None;
        }
        Some(s) => s.clip_id?, None => return None }, None => { ui::h2(ui, "Chưa chọn câu nào"); ui::sub(ui, "Bấm vào một câu trên dòng thời gian."); return None } };
    let Some(c) = f.p.dub().clip(id).cloned() else { ui::sub(ui, "Bấm vào một câu trên dòng thời gian."); return None };
    ui.horizontal(|ui| {
        ui::h2(ui, &format!("Câu {id}"));
        if c.voice_stale() { ui::chip(ui, "Giọng chưa đọc chữ mới", ui::ORANGE); } else if c.speed_warning() { ui::chip(ui, "Đọc quá nhanh hoặc quá chậm", ui::ORANGE); } else if c.end_ms() - c.target_end_ms > 300 { ui::chip(ui, &format!("Dài hơn phụ đề {:.1} giây", (c.end_ms() - c.target_end_ms) as f64 / 1000.0), ui::RED); }
    });
    let mut t = c.text.clone();
    if ui::name(ui.add(egui::TextEdit::multiline(&mut t).id_salt(("loi", id)).desired_rows(3).desired_width(f32::INFINITY).margin(egui::vec2(10.0, 8.0))), "Lời đọc").changed() { f.change(Some(format!("loi{id}")), |p| edit::set_text(p, id, &t)); }
    ui.add_space(4.0);
    ui.horizontal(|ui| {
        if ui.add_enabled_ui(!voicing && !t.trim().is_empty(), |ui| ui::tinted(ui, "Đọc lại giọng")).inner.on_hover_text("Tạo giọng mới cho đúng chữ này").clicked() { say = Some((id, t.trim().to_string())); }
        if voicing { ui.add(egui::Spinner::new()); }
        if ui::btn(ui, "Nghe câu").clicked() { f.go(c.start_ms, &ctx); toggle(f, &ctx); }
    });
    ui.add_space(6.0);
    let mut n = c.clone();
    egui::Grid::new("so").num_columns(2).spacing([14.0, 8.0]).show(ui, |ui| {
        let l = ui.label("Tốc độ đọc").id; ui.add(egui::Slider::new(&mut n.speed, 0.7..=1.6).clamping(egui::SliderClamping::Edits).custom_formatter(|v, _| format!("{v:.2}x"))).labelled_by(l); ui.end_row();
        let l = ui.label("Âm lượng").id; ui.add(egui::Slider::new(&mut n.volume, 0.0..=3.0).custom_formatter(|v, _| format!("{v:.2}"))).labelled_by(l); ui.end_row();
        let l = ui.label("Bắt đầu").id; let mut s = n.start_ms as f64 / 1000.0; if ui.add(egui::DragValue::new(&mut s).speed(0.02).max_decimals(3).range(0.0..=1e6).suffix(" giây")).labelled_by(l).changed() { n.start_ms = (s * 1000.0).round() as i64; } ui.end_row();
    });
    ui::check(ui, &mut n.mute, "Tắt tiếng câu này");
    if n != c { f.change(Some(format!("so{id}")), |p| if let Some(x) = p.dub_mut().clip_mut(id) { *x = n; }); }
    say
}

fn tools(f: &mut Film, ui: &mut egui::Ui) {
    let ctx = ui.ctx().clone();
    ui.horizontal_wrapped(|ui| {
        ui.add_enabled_ui(f.hist.can_undo(), |ui| if ui::btn(ui, "↶ Hoàn tác").on_hover_text("Ctrl+Z").clicked() { f.hist.undo(&mut f.p); f.touch(); });
        ui.add_enabled_ui(f.hist.can_redo(), |ui| if ui::btn(ui, "↷ Làm lại").on_hover_text("Ctrl+Y").clicked() { f.hist.redo(&mut f.p); f.touch(); });
        if ui::btn(ui, "Tách câu").on_hover_text("Tách câu đang chọn tại vạch đỏ (phím S)").clicked() { cut(f); }
        if ui::btn(ui, "Tự khớp cả phim").on_hover_text("Chỉnh tốc độ và vị trí mọi câu cho vừa phụ đề").clicked() { f.change(None, |p| { edit::autofit(&mut p.dub_mut().clips, model::SPEED_MAX_SAFE, true, 40); }); }
        if ui::btn(ui, "Dồn sát phụ đề").on_hover_text("Kéo các câu bị trễ về gần phụ đề của chúng").clicked() { f.change(None, |p| { edit::pack_left(&mut p.dub_mut().clips, None, 40); }); }
        let (head, bad) = (f.sel, f.bad().to_vec());
        if bad.is_empty() { ui::chip(ui, "Không còn câu nào cần xem", ui::GREEN); }
        else if ui::tinted(ui, &format!("Câu cần xem tiếp ({})", bad.len())).clicked() { let cur = match head { Some(Item::Clip(i)) => bad.iter().position(|b| *b == i).map_or(0, |k| k + 1), _ => 0 }; f.select(bad[cur % bad.len()], &ctx); }
        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
            for (t, k, h) in [("+", 1.5, "Phóng to (Ctrl + lăn chuột)"), ("−", 1.0 / 1.5, "Thu nhỏ (Ctrl + lăn chuột)")] { if ui::btn(ui, t).on_hover_text(h).clicked() { let x = f.head as f64; f.view = (x - (x - f.view) / k).max(0.0); f.zoom = (f.zoom * k).clamp(0.0002, 0.6); } }
        });
    });
}

/// Vị trí đường âm lượng trong khung câu: 0 ở đáy, 3 ở đỉnh, mức 1 hơi trên giữa.
fn vol_y(q: egui::Rect, v: f64) -> f32 { q.bottom() - (v / 3.0).sqrt() as f32 * q.height() }
fn y_vol(q: egui::Rect, y: f32) -> f64 { let k = ((q.bottom() - y) / q.height()).clamp(0.0, 1.0) as f64; let v = k * k * 3.0; if (v - 1.0).abs() < 0.08 { 1.0 } else { v } }

/// Cột đầu mỗi track: tên, tắt/bật tiếng, âm lượng.
fn head(f: &mut Film, ui: &mut egui::Ui, r: egui::Rect, name: &str, which: Option<usize>) {
    let mut u = ui.new_child(egui::UiBuilder::new().id_salt(name).max_rect(r).layout(egui::Layout::top_down(egui::Align::Min))); u.spacing_mut().item_spacing = egui::vec2(4.0, 1.0); u.spacing_mut().button_padding = egui::vec2(5.0, 2.0); u.spacing_mut().interact_size.y = 24.0;
    let Some(k) = which else { u.label(RichText::new(name).size(12.5).color(ui::gray(70))); return };
    let old = [f.p.source_volume, f.p.music_volume, f.p.dub_volume][k]; let mut v = old; let off = if k == 2 { f.p.dub().mute } else { old == 0.0 };
    let l = u.label(RichText::new(name).size(12.5).color(if off { ui::gray(150) } else { ui::gray(50) })).id;
    u.horizontal(|ui| {
        let r = ui::nut(ui, true, None, egui::Button::new(RichText::new(if off { "🔇" } else { "🔊" }).size(13.0)).min_size(egui::vec2(26.0, 24.0))).on_hover_text(if off { "Bật tiếng" } else { "Tắt tiếng" });
        if ui::name(r, &format!("Tắt hoặc bật {name}")).clicked() { if k == 2 { f.change(None, |p| { let t = p.dub_mut(); t.mute = !t.mute; }); } else if off { v = if f.was[k] > 0.0 { f.was[k] } else { 0.5 }; } else { f.was[k] = old; v = 0.0; } }
        let mut pc = v * 100.0; if ui.add_sized([62.0, 24.0], egui::DragValue::new(&mut pc).speed(1.0).range(0.0..=[100.0, model::MAX_MUSIC_VOLUME * 100.0, 300.0][k]).max_decimals(0).suffix("%")).labelled_by(l).on_hover_text("Kéo ngang hoặc bấm để gõ").changed() { v = pc / 100.0; }
    });
    if v != old { f.change(Some(format!("muc{k}")), |p| *[&mut p.source_volume, &mut p.music_volume, &mut p.dub_volume][k] = v); }
}

/// Trả (câu, chữ) khi chọn đọc lại giọng trong menu chuột phải.
fn timeline(f: &mut Film, ui: &mut egui::Ui, voicing: bool) -> Option<(i64, String)> {
    const RULER: f32 = 24.0; const MAP: f32 = 14.0; const HEAD: f32 = 108.0; const GAP: f32 = 5.0; const SUB: f32 = 32.0; const DUB: f32 = 62.0; const STEM: f32 = 46.0;
    let ctx = ui.ctx().clone(); let total = f.p.duration_ms(0) as f64; let stems = wave::stems(&f.dir);
    let (all, _) = ui.allocate_exact_size(egui::vec2(ui.available_width(), RULER + SUB + DUB + stems.len() as f32 * (STEM + GAP) + 2.0 * GAP + MAP + GAP), egui::Sense::hover());
    let r = egui::Rect::from_min_max(egui::pos2(all.left() + HEAD, all.top()), all.max); let resp = ui.interact(r, ui.id().with("tl"), egui::Sense::click_and_drag());
    resp.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Slider, true, "Dòng thời gian"));
    let (y_sub, y_dub) = (r.top() + RULER, r.top() + RULER + SUB + GAP); let y_stem = |i: usize| y_dub + DUB + GAP + i as f32 * (STEM + GAP);
    let hr = |y: f32, h: f32| egui::Rect::from_min_size(egui::pos2(all.left(), y), egui::vec2(HEAD - 8.0, h));
    head(f, ui, hr(y_sub + 6.0, SUB), "Phụ đề", None); head(f, ui, hr(y_dub + 5.0, DUB), "Giọng Việt", Some(2));
    for (i, (n, _, music)) in stems.iter().enumerate() { head(f, ui, hr(y_stem(i), STEM), n, Some(*music as usize)); }

    f.zoom = f.zoom.max(r.width() as f64 / (total * 1.02)); let span = r.width() as f64 / f.zoom;
    if resp.hovered() {
        let (d, z) = ctx.input_mut(|i| { let v = (i.smooth_scroll_delta(), i.zoom_delta()); i.smooth_scroll_delta = egui::Vec2::ZERO; v });
        if z != 1.0 { let m = resp.hover_pos().map_or(0.0, |p| (p.x - r.left()) as f64); let t = f.view + m / f.zoom; f.zoom = (f.zoom * z as f64).clamp(0.0002, 0.6); f.view = t - m / f.zoom; } else { f.view -= (d.x + d.y) as f64 / f.zoom; }
    }
    if f.player.playing.is_some() && !(f.view..f.view + span * 0.9).contains(&(f.head as f64)) { f.view = f.head as f64 - span * 0.1; }
    // kéo câu tới sát mép thì dòng thời gian tự cuộn theo
    if let (Some((Act::Item { .. } | Act::Box(..) | Act::Scrub, _)), Some(m)) = (&f.drag, resp.interact_pointer_pos()) { let k = if m.x > r.right() - 24.0 { 1.0 } else if m.x < r.left() + 24.0 { -1.0 } else { 0.0 }; if k != 0.0 { f.view += k * span * ctx.input(|i| i.stable_dt.min(0.05)) as f64 * 0.8; ctx.request_repaint(); } }
    f.view = f.view.clamp(0.0, (total - span * 0.9).max(0.0));
    let (view, zoom) = (f.view, f.zoom); let x = |ms: i64| r.left() + ((ms as f64 - view) * zoom) as f32; let msf = |px: f32| view + (px - r.left()) as f64 / zoom; let ms = |px: f32| msf(px) as i64;
    let p = ui.painter().with_clip_rect(r); let small = egui::FontId::proportional(11.5);
    let map = egui::Rect::from_min_max(egui::pos2(r.left(), r.bottom() - MAP), r.right_bottom()); // thanh toàn phim ở đáy: chỗ có lỗi, và để cuộn
    let lane = |y: f32, h: f32| p.rect_filled(egui::Rect::from_min_max(egui::pos2(r.left(), y), egui::pos2(r.right(), y + h)), 8.0, ui::soft());
    lane(y_sub, SUB); lane(y_dub, DUB);
    // thước giờ: vạch cách nhau ít nhất 80 px
    let step = [500, 1000, 2000, 5000, 10_000, 30_000, 60_000, 300_000, 600_000].into_iter().find(|s| *s as f64 * zoom >= 80.0).unwrap_or(1_800_000);
    let mut t = view as i64 / step * step; while x(t) < r.right() { p.vline(x(t), r.top() + 8.0..=r.top() + RULER, (1.0, ui::gray(170))); let s = t / 1000; p.text(egui::pos2(x(t) + 4.0, r.top() + 4.0), egui::Align2::LEFT_TOP, format!("{}:{:02}{}", s / 60, s % 60, if t % 1000 != 0 { ".5" } else { "" }), small.clone(), ui::gray(110)); t += step; }
    for (i, (_, file, music)) in stems.iter().enumerate() {
        let q = egui::Rect::from_min_max(egui::pos2(r.left(), y_stem(i)), egui::pos2(r.right(), y_stem(i) + STEM)); lane(q.top(), STEM); let on = if *music { f.p.music_volume } else { f.p.source_volume } > 0.0;
        match f.waves.get(file) { Some(w) => wave::paint(&p, q.shrink2(egui::vec2(0.0, 3.0)), q, &w, 1.0, if !on { ui::gray(170) } else if *music { ui::GREEN } else { ui::gray(110) }, msf), None => { p.text(q.left_center() + egui::vec2(10.0, 0.0), egui::Align2::LEFT_CENTER, "Đang đọc sóng âm…", small.clone(), ui::gray(120)); } }
    }
    let bad: HashSet<i64> = f.bad().iter().copied().collect(); let mouse = resp.hover_pos().or(resp.interact_pointer_pos()); let alt = ctx.input(|i| i.modifiers.alt);
    let sub_r = |s: &model::Subtitle| egui::Rect::from_min_max(egui::pos2(x(s.start_ms), y_sub + 2.0), egui::pos2(x(s.end_ms).max(x(s.start_ms) + 2.0), y_sub + SUB - 2.0));
    let clip_r = |c: &model::Clip| egui::Rect::from_min_max(egui::pos2(x(c.start_ms), y_dub + 2.0), egui::pos2(x(c.end_ms()).max(x(c.start_ms) + 2.0), y_dub + DUB - 2.0));
    let seen = |a: i64, b: i64| b as f64 >= view && a as f64 <= view + span;
    let block = |q: egui::Rect, col: Color32, on: bool| { p.rect_filled(q, 6.0, col.gamma_multiply(if on { 0.42 } else { 0.24 })); if on { p.rect_stroke(q, 6.0, (2.0, col), egui::StrokeKind::Inside); } };
    let words = |q: egui::Rect, t: &str| if q.width() > 26.0 { let g = ui::one_line(ui, t, egui::FontId::proportional(12.0), ui::ink(), q.width() - 12.0); p.galley(egui::pos2(q.left() + 6.0, q.top() + 3.0), g, ui::ink()); };
    for s in f.p.subtitles.iter().filter(|s| seen(s.start_ms, s.end_ms)) { let q = sub_r(s); block(q, ui::gray(120), f.sel == Some(Item::Sub(s.id))); words(q.translate(egui::vec2(0.0, 3.0)), &s.text); }
    for c in f.p.dub().clips.iter().filter(|c| seen(c.start_ms, c.end_ms())) {
        let q = clip_r(c); let on = f.many.contains(&c.id); let col = if c.mute { ui::gray(160) } else if bad.contains(&c.id) { ui::ORANGE } else { ui::accent() }; block(q, col, on);
        let w = egui::Rect::from_min_max(egui::pos2(q.left(), q.top() + 18.0), q.max); // chữ ở trên, sóng ở dưới
        if q.width() > 3.0 { if let Some(k) = f.waves.get(&c.raw_audio) { wave::paint(&p, w, r, &k, c.volume as f32, col.gamma_multiply(0.85), |px| c.trim_in_ms as f64 + (msf(px) - c.start_ms as f64) * c.speed); } }
        words(q, &c.text);
        if on && q.width() > 24.0 { let y = vol_y(q, c.volume); p.hline(q.x_range(), y, (1.5, ui::ink())); p.circle_filled(egui::pos2(q.center().x, y), 3.5, ui::ink()); }
        if (c.speed - 1.0).abs() > 0.02 && q.width() > 60.0 { p.text(q.right_bottom() - egui::vec2(5.0, 2.0), egui::Align2::RIGHT_BOTTOM, format!("{:.2}x", c.speed), small.clone(), ui::ink()); }
    }
    // cái nằm dưới một điểm, và kéo từ đó thì làm gì
    let under = |f: &Film, m: egui::Pos2| -> Option<(Item, Grab, i64)> {
        let side = |q: egui::Rect| if q.width() < 20.0 { None } else if m.x < q.left() + 7.0 { Some(true) } else if m.x > q.right() - 7.0 { Some(false) } else { None };
        if let Some(c) = f.p.dub().clips.iter().rev().find(|c| clip_r(c).contains(m)) { let q = clip_r(c);
            let g = match side(q) { Some(true) => if alt { Grab::SpeedLeft } else { Grab::Left }, Some(false) => if alt { Grab::SpeedRight } else { Grab::Right }, None if f.many.contains(&c.id) && q.width() > 24.0 && (m.y - vol_y(q, c.volume)).abs() < 5.0 => Grab::Volume, None => Grab::Move }; return Some((Item::Clip(c.id), g, c.start_ms)); }
        f.p.subtitles.iter().rev().find(|s| sub_r(s).contains(m)).map(|s| (Item::Sub(s.id), match side(sub_r(s)) { Some(true) => Grab::Left, Some(false) => Grab::Right, None => Grab::Move }, s.start_ms))
    };
    let hit = mouse.and_then(|m| under(f, m));
    if f.drag.is_none() { if let Some((_, g, _)) = hit { ctx.set_cursor_icon(match g { Grab::Move => egui::CursorIcon::Grab, Grab::Volume => egui::CursorIcon::ResizeVertical, _ => egui::CursorIcon::ResizeHorizontal }); } }
    let multi = ctx.input(|i| i.modifiers.ctrl || i.modifiers.shift);
    if resp.drag_started_by(egui::PointerButton::Primary) { if let Some(o) = ctx.input(|i| i.pointer.press_origin()) { // chỗ bấm xuống, không phải chỗ chuột đã trượt tới
        f.hist.end_group(); f.player.stop();
        let act = if map.contains(o) { Act::Map } else if o.y < y_sub { Act::Scrub } else if let Some((item, grab, s)) = under(f, o) {
            match item { Item::Clip(id) if !f.many.contains(&id) => if multi { f.many.insert(id); f.sel = Some(item); } else { f.pick(id); }, Item::Sub(_) => { f.sel = Some(item); f.many.clear(); } _ => f.sel = Some(item) }
            Act::Item { item, grab, off: ms(o.x) - s }
        } else { Act::Box(ms(o.x), o.y) };
        f.drag = Some((act, f.p.clone()));
    } }
    let to_map = |f: &mut Film, m: egui::Pos2| f.view = (((m.x - r.left()) / r.width()) as f64 * total - span / 2.0).max(0.0);
    if let (Some(m), Some((act, _))) = (resp.interact_pointer_pos().filter(|_| resp.dragged_by(egui::PointerButton::Primary)), &f.drag) { match *act {
        Act::Item { .. } => { drag_to(f, ms(m.x), (8.0 / zoom) as i64, |c| y_vol(clip_r(c), m.y));
            if let Some((Act::Item { item: Item::Clip(id), grab, .. }, _)) = f.drag { if let Some(c) = f.p.dub().clip(id) { let t = match grab { Grab::Volume => format!("Âm lượng {:.0}%", c.volume * 100.0), Grab::SpeedLeft | Grab::SpeedRight => format!("Tốc độ {:.2}x", c.speed), Grab::Right => format!("Hết {}", timecode(c.end_ms())), _ => format!("Từ {}", timecode(c.start_ms)) };
                let g = p.layout_no_wrap(t, egui::FontId::new(12.5, ui::bold()), Color32::WHITE); let at = egui::pos2((m.x + 12.0).min(r.right() - g.size().x - 10.0), y_sub + 6.0); p.rect_filled(egui::Rect::from_min_size(at, g.size()).expand2(egui::vec2(7.0, 4.0)), 8.0, Color32::from_black_alpha(210)); p.galley(at, g, Color32::WHITE); } } }
        Act::Scrub => f.go(ms(m.x), &ctx), Act::Map => to_map(f, m),
        Act::Box(a, y) => { let b = egui::Rect::from_two_pos(egui::pos2(x(a), y), m); f.many = f.p.dub().clips.iter().filter(|c| clip_r(c).intersects(b)).map(|c| c.id).collect(); f.sel = f.p.dub().clips.iter().find(|c| f.many.contains(&c.id)).map(|c| Item::Clip(c.id)); p.rect(b, 4.0, ui::accent().gamma_multiply(0.12), (1.0, ui::accent()), egui::StrokeKind::Inside); }
    } }
    if resp.drag_stopped() { if let Some((Act::Item { .. }, _)) = f.drag.take() { f.hist.end_group(); f.touch(); } f.guide = None; }
    if resp.clicked() { if let Some(m) = resp.interact_pointer_pos() { if map.contains(m) { to_map(f, m); } else { match hit {
        Some((Item::Clip(id), ..)) if multi => { if !f.many.remove(&id) { f.many.insert(id); f.sel = Some(Item::Clip(id)); } }
        Some((Item::Clip(id), ..)) => { f.pick(id); f.go(ms(m.x), &ctx); } Some((i, ..)) => { f.sel = Some(i); f.many.clear(); f.go(ms(m.x), &ctx); } None => { f.many.clear(); f.go(ms(m.x), &ctx); } } } } }
    if resp.double_clicked() { if let Some((Item::Clip(id), ..)) = hit { if let Some(s) = f.p.dub().clip(id).map(|c| c.start_ms) { f.head = s; toggle(f, &ctx); } } }
    if resp.secondary_clicked() { if let Some((Item::Clip(id), ..)) = hit { if !f.many.contains(&id) { f.pick(id); } f.sel = Some(Item::Clip(id)); } if let Some(m) = resp.interact_pointer_pos() { f.go(ms(m.x), &ctx); ctx.data_mut(|d| d.insert_temp(resp.id, m)); } }
    let mut say = None;
    let pid = resp.id.with("menu");
    let at = ctx.data(|d| d.get_temp(resp.id)).unwrap_or(r.min);
    let menu = egui::Popup::context_menu(&resp).id(pid).at_position(at).frame(egui::Frame::new().inner_margin(6)).show(|ui| {
        ui.set_width(290.0); ui.spacing_mut().item_spacing.y = 1.0; let n = f.many.len(); let item = |ui: &mut egui::Ui, on: bool, t: &str| { ui.add_enabled_ui(on, |ui| ui::item(ui, false, t)).inner };
        if item(ui, true, "Phát từ đây") { toggle(f, &ctx); }
        if item(ui, n == 1, "Tách câu tại đây   S") { cut(f); }
        if item(ui, n == 1 && !voicing, "Đọc lại giọng") { if let Some(Item::Clip(id)) = f.sel { say = f.p.dub().clip(id).filter(|c| !c.text.trim().is_empty()).map(|c| (id, c.text.trim().to_string())); } }
        if item(ui, n > 0, "Khớp vào phụ đề") { f.fit(); }
        if item(ui, n > 0, "Tắt hoặc bật tiếng") { let to = f.p.dub().clips.iter().any(|c| f.many.contains(&c.id) && !c.mute); f.each(|c| c.mute = to); }
        if item(ui, n > 0, "Bỏ cắt, về tốc độ và âm lượng gốc") { f.each(|c| { c.trim_in_ms = 0; c.trim_out_ms = 0; c.speed = 1.0; c.volume = 1.0; }); }
        ui.separator(); if item(ui, n > 0, &if n > 1 { format!("Xoá {n} câu   Delete") } else { "Xoá câu   Delete".into() }) { f.delete(); }
    });
    if let Some(o) = menu { let to = o.response.rect; ui::morph(&ctx, egui::LayerId::new(egui::Order::Foreground, pid), to, Some(egui::Rect::from_center_size(at, egui::vec2(24.0, 24.0))), ui::Kind::Menu, 0.0); }
    p.rect_filled(map, 5.0, ui::soft()); let mx = |t: f64| r.left() + (t / total) as f32 * r.width();
    for c in f.p.dub().clips.iter().filter(|c| bad.contains(&c.id)) { p.vline(mx(c.start_ms as f64), map.y_range(), (1.5, ui::ORANGE)); }
    p.rect_filled(egui::Rect::from_min_max(egui::pos2(mx(view), map.top()), egui::pos2(mx(view + span).min(r.right()).max(mx(view) + 6.0), map.bottom())), 5.0, ui::gray(120).gamma_multiply(0.4));
    p.vline(mx(f.head as f64), map.y_range(), (2.0, ui::RED));
    if let Some(g) = f.guide { p.vline(x(g), y_sub..=map.top(), (1.5, ui::GREEN)); }
    let h = x(f.head); p.vline(h, r.top() + 6.0..=map.top(), (2.0, ui::RED)); p.add(egui::Shape::convex_polygon(vec![egui::pos2(h - 6.0, r.top()), egui::pos2(h + 6.0, r.top()), egui::pos2(h, r.top() + 9.0)], ui::RED, egui::Stroke::NONE));
    say
}

fn drag_to(f: &mut Film, at: i64, within: i64, vol: impl Fn(&model::Clip) -> f64) {
    let Some((Act::Item { item, grab, off }, from)) = &f.drag else { return }; let (item, grab, off, from) = (*item, *grab, *off, from.clone()); let mut p = from.clone(); f.guide = None;
    // luôn tính lại từ ảnh lúc bắt đầu kéo nên kéo qua kéo lại không tích sai số
    match item {
        Item::Clip(id) => {
            let Some(c) = p.dub().clip(id).cloned() else { return }; let group = if grab == Grab::Move { f.many.clone() } else { HashSet::from([id]) }; let pts = edit::snap_points(&p, f.head, &group, &HashSet::new());
            let t = edit::snap(at, &pts, within); if t != at && !matches!(grab, Grab::Move | Grab::Volume) { f.guide = Some(t); }
            if grab == Grab::Move {
                let (to, g) = edit::snap_move(at - off, c.duration_ms(), &pts, within); f.guide = g; let first = p.dub().clips.iter().filter(|c| group.contains(&c.id)).map(|c| c.start_ms).min().unwrap_or(0); let d = (to - c.start_ms).max(-first);
                for c in p.dub_mut().clips.iter_mut().filter(|c| group.contains(&c.id)) { c.start_ms += d; }
            } else if let Some(n) = p.dub_mut().clip_mut(id) {
                let speed = |len: i64| (c.trimmed_raw_ms() as f64 / len.max(model::MIN_CLIP_MS) as f64).clamp(model::SPEED_MIN_HARD, model::SPEED_MAX_HARD);
                match grab { Grab::Left => (n.start_ms, n.trim_in_ms, n.trim_out_ms) = edit::trim_left(&c, t), Grab::Right => (n.start_ms, n.trim_in_ms, n.trim_out_ms) = edit::trim_right(&c, t),
                    Grab::SpeedRight => n.speed = speed(t - c.start_ms), Grab::SpeedLeft => { n.speed = speed(c.end_ms() - t); n.start_ms = (c.end_ms() - n.duration_ms()).max(0); } _ => n.volume = vol(&c) }
            }
        }
        Item::Sub(id) => {
            let Some(s) = p.subtitles.iter().find(|s| s.id == id).cloned() else { return }; let ids = HashSet::from([id]); let pts = edit::snap_points(&p, f.head, &HashSet::new(), &ids);
            if grab == Grab::Move { let (to, g) = edit::snap_move(at - off, s.duration_ms(), &pts, within); f.guide = g; let b: HashMap<_, _> = p.subtitles.iter().map(|s| (s.id, (s.start_ms, s.end_ms))).collect(); edit::move_subs(&mut p, &ids, to - s.start_ms, &b); }
            else { let t = edit::snap(at, &pts, within); if t != at { f.guide = Some(t); } let (a, b) = edit::sub_trim(&p, &s, matches!(grab, Grab::Left | Grab::SpeedLeft), t); if let Some(x) = p.subtitles.iter_mut().find(|x| x.id == id) { (x.start_ms, x.end_ms) = (a, b); } }
        }
    }
    f.hist.record(&from, Some("keo".into())); f.p = p; f.touch();
}

pub fn bar(app: &mut App, ctx: &egui::Context) {
    let Some(f) = &app.film else { return }; let text = format!("{} · {}", f.dir.file_name().unwrap_or_default().to_string_lossy(), if f.dirty.is_some() { "đang lưu…" } else { "đã tự lưu" });
    let mut burn = app.cfg.b("burn_sub"); let mut go = false;
    ui::dock(ctx, "ok", &text, |ui| { go = ui::primary(ui, "Xuất video").clicked(); ui::check(ui, &mut burn, "Kèm phụ đề trên hình"); });
    if burn != app.cfg.b("burn_sub") { app.cfg.set("burn_sub", burn); }
    if go { let dir = f.dir.clone(); if let Some(f) = &mut app.film { f.player.stop(); if let Err(e) = f.save() { app.toast_err(&e); return; } } if app.save_cfg() { app.run("export", json!({"cmd": "export", "dir": dir, "burn_sub": burn})); } }
}

#[cfg(test)]
impl Film { pub fn picked(&self) -> usize { self.many.len() } pub fn view_all(&mut self) { self.zoom = 0.2; self.view = 0.0; } pub fn at(&mut self, ms: i64, zoom: f64, ctx: &egui::Context) { self.zoom = zoom; let c = self.p.dub().clips.iter().filter(|c| c.start_ms >= ms).min_by_key(|c| c.start_ms).map(|c| c.id); if let Some(c) = c { self.select(c, ctx); } } pub fn clean(&self) -> bool { self.dirty.is_none() && !self.hist.can_undo() } }
