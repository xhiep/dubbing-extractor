//! Tab "Làm phim": nguồn → lời thoại & dịch → hình → giọng → xuất, một thanh thao tác ở đáy luôn cho biết bước kế tiếp.
use crate::{ui, App, Job as Run, Tab};
use dub_core::{config::Config, jobs, review};
use eframe::egui::{self, RichText};
use serde_json::{json, Value};
use std::path::PathBuf;

/// Bản dịch đang chờ xem.
pub struct Review { pub dir: PathBuf, orig: Vec<Value>, pub rows: Vec<review::Row>, dirty: bool }

#[derive(Default)]
pub struct Flow { pub review: Option<Review>, pub find: String, more: bool, pub voices: Vec<String> }

pub const STEPS: [&str; 7] = ["Tải video", "Nhận dạng lời", "Dịch", "Che chữ gốc", "Phụ đề", "Ghi phụ đề", "Tạo giọng"];

pub fn load_review(app: &mut App, dir: PathBuf) -> bool {
    let Some((vi, src)) = jobs::pending(&dir) else { return false };
    app.flow.review = Some(Review { rows: review::rows(&vi, &src), orig: vi, dir, dirty: false }); true
}

fn seg(ui: &mut egui::Ui, c: &mut Config, k: &str, label: &str, opts: &[(&str, &str)]) {
    ui.vertical(|ui| {
        ui::caption(ui, label);
        let mut v = c.s(k).to_string(); let o: Vec<(String, &str)> = opts.iter().map(|(a, b)| (a.to_string(), *b)).collect();
        if ui::seg(ui, k, &mut v, &o) { c.set(k, v); }
    });
}
fn check(ui: &mut egui::Ui, c: &mut Config, k: &str, t: &str) { let mut v = c.b(k); if ui::check(ui, &mut v, t).clicked() || v != c.b(k) { c.set(k, v); } }
/// Ô số kéo hoặc gõ được.
fn num(ui: &mut egui::Ui, c: &mut Config, k: &str, label: &str, r: std::ops::RangeInclusive<f64>, step: f64, unit: &str) {
    ui.vertical(|ui| {
        let l = ui::caption(ui, label).id; let int = c.v.get(k).is_some_and(|v| v.is_i64()); let mut v = c.f(k);
        if ui.add_sized([96.0, 32.0], egui::DragValue::new(&mut v).range(r).clamp_existing_to_range(false).speed(step).max_decimals(if int { 0 } else { 2 }).suffix(unit)).labelled_by(l).changed() { if int { c.set(k, v.round() as i64) } else { c.set(k, v) } }
    });
}

pub fn ui(app: &mut App, ui: &mut egui::Ui) {
    if app.run.as_ref().is_some_and(|r| r.kind == "process") { progress_card(app, ui); }
    if app.flow.review.is_some() { review_card(app, ui); ui.add_space(70.0); return; }
    source_card(app, ui);
    speech_card(app, ui);
    picture_card(app, ui);
    voice_card(app, ui);
    ui.add_space(70.0);
}

fn progress_card(app: &mut App, ui: &mut egui::Ui) {
    let Some(r) = &app.run else { return };
    ui::card(ui, |ui| {
        ui.horizontal(|ui| {
            ui::h2(ui, "Đang làm");
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| { let s = r.work.t0.elapsed().as_secs(); ui::sub(ui, &format!("{}:{:02}:{:02}", s / 3600, s / 60 % 60, s % 60)); });
        });
        // bước không chọn (ghi phụ đề, tạo giọng) thì không hiện
        let show: Vec<usize> = (1..=7).filter(|n| (*n != 6 || app.cfg.b("burn_sub") && !app.cfg.b("enable_dub")) && (*n != 7 || app.cfg.b("enable_dub"))).collect();
        ui.horizontal_wrapped(|ui| {
            ui.spacing_mut().item_spacing.x = 8.0;
            for (i, n) in show.iter().enumerate() {
                let (col, t) = if *n < r.step { (ui::GREEN, format!("✔ {}", STEPS[n - 1])) } else if *n == r.step { (ui::accent(), STEPS[n - 1].to_string()) } else { (ui::gray(140), STEPS[n - 1].to_string()) };
                ui::chip(ui, &format!("{}. {t}", i + 1), col);
            }
        });
        ui.add_space(6.0);
        ui::progress(ui, "chay", r.pct.unwrap_or(0.0) / 100.0, &r.line);
    });
    ui.ctx().request_repaint_after(std::time::Duration::from_secs(1));
}

fn source_card(app: &mut App, ui: &mut egui::Ui) {
    ui::card(ui, |ui| {
        ui::h2(ui, "1. Nguồn video");
        let busy = app.run.is_some();
        ui.add_enabled_ui(!busy, |ui| {
            ui.horizontal(|ui| {
                let mut s = app.cfg.s("source_input").to_string(); let w = ui.available_width() - 112.0;
                let r = ui.add_sized([w, 38.0], egui::TextEdit::singleline(&mut s).hint_text("Dán link YouTube, Bilibili, Douyin… hoặc kéo thả tệp video vào đây").margin(egui::vec2(12.0, 9.0)));
                r.widget_info(|| egui::WidgetInfo::labeled(egui::Role::TextInput, true, "Nguồn video"));
                if r.changed() { app.cfg.set("source_input", s.trim_matches(['"', ' '])); }
                if ui::btn(ui, "Chọn tệp…").clicked() { if let Some(p) = crate::pick("Chọn video", "Video", &["mp4", "mkv", "mov", "webm", "avi", "flv"]) { app.cfg.set("source_input", p.display().to_string()); } }
            });
        });
        if let Some(p) = ui.input(|i| i.raw.dropped_files.first().map(|f| f.path().to_path_buf())).filter(|_| !busy) { app.cfg.set("source_input", p.display().to_string()); }
        let src = app.cfg.s("source_input").to_string();
        if let Some(j) = app.films.iter().find(|j| !src.is_empty() && j.source == src).cloned() {
            ui.add_space(4.0);
            match j.stage {
                jobs::Stage::Review => if ui::note_btn(ui, "warn", "Phim này đã dịch xong, đang chờ bạn xem bản dịch.", "Xem bản dịch") { load_review(app, j.dir.clone()); },
                jobs::Stage::Partial(2) => {
                    ui::note(ui, "info", "Phim này đã nhận dạng xong lời, chưa dịch. Bấm Bắt đầu để AI dịch, hoặc tự dịch bằng Gemini trên web:");
                    ui.add_enabled_ui(!busy && app.side.is_none(), |ui| ui.horizontal(|ui| {
                        if ui::btn(ui, "Lấy tệp gửi Gemini").on_hover_text("Mở thư mục chứa tệp lời gốc và chép sẵn câu lệnh để dán vào Gemini").clicked() { app.side("to_ai", json!({"cmd": "export_file", "source": src})); }
                        if ui::btn(ui, "Nhập bản dịch từ tệp…").clicked() { import(app, &src); }
                    }));
                }
                jobs::Stage::Partial(n) if n > 0 => ui::note(ui, "info", &format!("Phim này đang dở: đã xong {n} bước, bấm Bắt đầu sẽ làm tiếp.")),
                jobs::Stage::Partial(_) => {}
                _ => if ui::note_btn(ui, "ok", "Phim này đã làm xong.", "Mở để biên tập") { app.open_film(&j.dir); },
            }
        }
    });
}

fn speech_card(app: &mut App, ui: &mut egui::Ui) {
    let mut settings = false;
    ui::card(ui, |ui| {
        ui::h2(ui, "2. Lời thoại và bản dịch"); let c = &mut app.cfg;
        ui::row(ui, |ui| {
            seg(ui, c, "subtitle_source", "Lấy lời từ", &[("both", "Cả tiếng và chữ"), ("whisper", "Chỉ tiếng nói"), ("ocr", "Chỉ chữ trên hình")]);
            if c.s("subtitle_source") != "ocr" {
                ui.vertical(|ui| {
                    let l = ui::caption(ui, "Độ kỹ khi nghe").id; let cur = c.s("whisper_model").to_string(); let mut v = cur.clone();
                    const M: [(&str, &str); 5] = [("tiny", "Rất nhanh"), ("base", "Nhanh"), ("small", "Vừa"), ("medium", "Kỹ"), ("large", "Kỹ nhất, chậm")];
                    ui::combo(ui, "whisper", 150.0, M.iter().find(|m| m.0 == cur).map_or(cur.as_str(), |m| m.1), |ui| { for (k, t) in M { if ui::item(ui, cur == k, t) { v = k.into(); } } }).labelled_by(l);
                    if v != cur { c.set("whisper_model", v); }
                });
            }
        });
        if c.s("subtitle_source") != "ocr" { check(ui, c, "isolate_vocals", "Tách nhạc nền trước khi nghe (chính xác hơn, và giữ được nhạc phim)"); }
        let ready = c.b("ai_translation_enabled") && !c.s("ai_translation_model").is_empty();
        let t = if ready { format!("Dịch bằng AI: {}", c.s("ai_translation_model")) } else { "Chưa cài đặt AI để dịch".into() };
        settings = ui::note_btn(ui, if ready { "ok" } else { "warn" }, &t, "Cài đặt dịch");
    });
    if settings { app.settings = true; }
}

fn picture_card(app: &mut App, ui: &mut egui::Ui) {
    let more = &mut app.flow.more; let c = &mut app.cfg;
    ui::card(ui, |ui| {
        ui.horizontal(|ui| {
            ui::h2(ui, "3. Hình ảnh và phụ đề");
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| if ui::small(ui, if *more { "Thu gọn" } else { "Chỉnh chi tiết" }).clicked() { *more = !*more; });
        });
        ui::row(ui, |ui| { seg(ui, c, "cover_mode", "Phụ đề gốc trên hình", &[("blur", "Làm mờ"), ("blackbar", "Thanh đen"), ("none", "Để nguyên")]); });
        check(ui, c, "burn_sub", "Ghi phụ đề Việt lên hình");
        check(ui, c, "auto_logo_cover", "Tự tìm và xoá logo, tên kênh gốc");
        if c.b("auto_logo_cover") { ui.indent("logo", |ui| { check(ui, c, "logo_ai_inpaint", "Vẽ lại nền bằng AI (đẹp hơn làm mờ, chậm hơn)"); check(ui, c, "logo_remove_ai_label", "Xoá cả nhãn \"do AI tạo\" (nhớ tự khai báo nội dung AI khi đăng)"); }); }
        if *more {
            ui.add_space(6.0); let w = ui::col_w(ui, 2, 430.0);
            ui::row(ui, |ui| {
                ui::group(ui, w, "Dải che phụ đề gốc", |ui| { num(ui, c, "cover_band_bottom_pct", "Cách đáy", 0.0..=90.0, 0.1, " %"); num(ui, c, "cover_band_height_pct", "Cao", 1.0..=60.0, 0.1, " %"); num(ui, c, "blur_power", "Độ mờ", 1.0..=10.0, 0.05, ""); });
                ui::group(ui, w, "Phụ đề Việt", |ui| { num(ui, c, "subtitle_font_size", "Cỡ chữ (0 = tự)", 0.0..=200.0, 0.3, ""); num(ui, c, "subtitle_margin_px", "Dời lên / xuống", -500.0..=500.0, 0.5, " px"); num(ui, c, "srt_max_chars_per_line", "Ký tự mỗi dòng", 10.0..=120.0, 0.2, ""); });
                ui::group(ui, w, "Thời gian", |ui| { num(ui, c, "video_speed", "Tốc độ video", 0.5..=4.0, 0.01, "x"); num(ui, c, "subtitle_offset_sec", "Dời phụ đề", -60.0..=60.0, 0.05, " s"); num(ui, c, "subtitle_timing_scale", "Co giãn phụ đề", 0.5..=2.0, 0.005, "x"); });
                ui::group(ui, w, "Ô đen che mép trên", |ui| { let mut on = c.b("top_box_enabled"); ui.vertical(|ui| { ui::caption(ui, "Dùng"); if ui::check(ui, &mut on, "Bật").clicked() || on != c.b("top_box_enabled") { c.set("top_box_enabled", on); } });
                    if on { num(ui, c, "top_box_left_pct", "Cách trái", 0.0..=100.0, 0.2, " %"); num(ui, c, "top_box_width_pct", "Rộng", 1.0..=100.0, 0.2, " %"); num(ui, c, "top_box_height_pct", "Cao", 1.0..=50.0, 0.1, " %"); } });
            });
            if c.b("top_box_enabled") { let mut t = c.s("top_box_text").to_string(); if ui::field(ui, "Chữ trong ô đen", &mut t, 420.0).changed() { c.set("top_box_text", t); } }
        }
    });
}

fn voice_card(app: &mut App, ui: &mut egui::Ui) {
    let mut act = 0;
    let busy = app.side.is_some(); let c = &mut app.cfg; let voices = &app.flow.voices;
    ui::card(ui, |ui| {
        ui::h2(ui, "4. Lồng tiếng Việt");
        check(ui, c, "enable_dub", "Tạo giọng đọc tiếng Việt");
        if !c.b("enable_dub") { return; }
        check(ui, c, "review_before_dub", "Dừng lại cho tôi xem bản dịch trước khi tạo giọng (nên bật)");
        ui.add_space(4.0);
        ui.horizontal(|ui| {
            ui.vertical(|ui| {
                let l = ui::caption(ui, "Giọng").id; let cur = c.s("dub_preset_voice").to_string(); let mut v = cur.clone();
                ui::combo(ui, "giong", 260.0, if cur.is_empty() { "Chưa chọn giọng" } else { &cur }, |ui| {
                    if voices.is_empty() { ui.label("Bấm Tải danh sách giọng trước"); }
                    for x in voices { if ui::item(ui, cur == *x, x) { v = x.clone(); } }
                }).labelled_by(l);
                if v != cur { c.set("dub_preset_voice", v); }
            });
            ui.vertical(|ui| { ui::caption(ui, " "); ui.horizontal(|ui| ui.add_enabled_ui(!busy, |ui| {
                if ui::btn(ui, if voices.is_empty() { "Tải danh sách giọng" } else { "Tải lại" }).clicked() { act = 1; }
                if ui::btn(ui, "▶ Nghe thử").clicked() { act = 2; }
            })); });
            if busy { ui.add(egui::Spinner::new()); }
        });
        let mut t = c.s("tts_preview_text").to_string();
        if ui::field(ui, "Câu nghe thử", &mut t, 520.0).changed() { c.set("tts_preview_text", t); }
    });
    match act { 1 => app.side("voices", json!({"cmd": "voices"})), 2 => { let p = app.root.join("output/_preview_cache/rust_nghe_thu.wav"); let t = app.cfg.s("tts_preview_text").to_string(); app.side("preview", json!({"cmd": "say", "text": t, "path": p})) } _ => {} }
}

fn review_card(app: &mut App, ui: &mut egui::Ui) {
    let mut close = false;
    let Some(rv) = &mut app.flow.review else { return }; let find = &mut app.flow.find;
    ui::card(ui, |ui| {
        ui.horizontal(|ui| {
            ui::h2(ui, "Xem lại bản dịch");
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                close = ui::btn(ui, "Để sau").on_hover_text("Bản dịch đang sửa được lưu lại").clicked();
            });
        });
        let risky = rv.rows.iter().filter(|r| r.risky).count();
        ui::sub(ui, &format!("{} câu. Sửa thẳng vào ô, xong thì bấm Tạo giọng ở dưới.{}", rv.rows.len(), if risky > 0 { format!(" {risky} câu có thời gian ước lượng (số màu cam), nên xem kỹ.") } else { String::new() }));
        ui::name(ui.add(egui::TextEdit::singleline(find).hint_text("Tìm trong bản dịch hoặc câu gốc…").desired_width(320.0).margin(egui::vec2(10.0, 7.0))), "Tìm");
        ui.add_space(6.0);
        let q = find.to_lowercase(); let ids: Vec<usize> = (0..rv.rows.len()).filter(|&i| q.is_empty() || rv.rows[i].text.to_lowercase().contains(&q) || rv.rows[i].src.contains(find.as_str())).collect();
        if ids.is_empty() { ui::sub(ui, "Không có câu nào khớp."); }
        let h = (ui.ctx().content_rect().height() - 330.0).max(260.0);
        // chỉ vẽ dòng đang thấy: phim dài có hàng nghìn câu
        egui::ScrollArea::vertical().id_salt("dich").max_height(h).auto_shrink([false, true]).show_rows(ui, 58.0, ids.len(), |ui, range| for k in range {
            let i = ids[k]; let r = &mut rv.rows[i]; let w = ui.available_width();
            let (rect, _) = ui.allocate_exact_size(egui::vec2(w, 58.0), egui::Sense::hover());
            if k % 2 == 0 { ui.painter().add(ui::tile(rect, 12.0, ui::soft(), egui::Color32::TRANSPARENT)); }
            let mut u = ui.new_child(egui::UiBuilder::new().id_salt(("dong", i)).max_rect(rect.shrink2(egui::vec2(10.0, 6.0))).layout(egui::Layout::left_to_right(egui::Align::Center)));
            u.add_sized([40.0, 20.0], egui::Label::new(RichText::new((i + 1).to_string()).size(12.5).color(if r.risky { ui::ORANGE } else { ui::gray(120) })).selectable(false));
            let mut ch = ui::name(u.add_sized([84.0, 30.0], egui::TextEdit::singleline(&mut r.start).margin(egui::vec2(6.0, 6.0))), &format!("Câu {} bắt đầu", i + 1)).changed();
            ch |= ui::name(u.add_sized([84.0, 30.0], egui::TextEdit::singleline(&mut r.end).margin(egui::vec2(6.0, 6.0))), &format!("Câu {} kết thúc", i + 1)).changed();
            u.vertical(|ui| {
                ui.spacing_mut().item_spacing.y = 2.0;
                let g = ui::one_line(ui, &r.src, egui::FontId::proportional(12.0), ui::gray(125), ui.available_width()); let (s, _) = ui.allocate_exact_size(egui::vec2(ui.available_width(), 14.0), egui::Sense::hover()); ui.painter().galley(s.min, g, ui::gray(125));
                ch |= ui::name(ui.add_sized([ui.available_width(), 29.0], egui::TextEdit::singleline(&mut r.text).margin(egui::vec2(8.0, 5.0))), &format!("Câu {} lời dịch", i + 1)).changed();
            });
            rv.dirty |= ch;
        });
    });
    if close && save_review(app) { app.flow.review = None; }
}
fn import(app: &mut App, source: &str) {
    let Some(p) = crate::pick("Chọn tệp bản dịch", "Bản dịch", &["json", "txt"]) else { return };
    app.cfg.set("source_input", source); app.side("import", json!({"cmd": "import_file", "source": source, "path": p}));
}
/// Lưu bản dịch đang sửa vào checkpoint; false = còn dòng chưa hợp lệ.
pub fn save_review(app: &mut App) -> bool {
    let Some(r) = &mut app.flow.review else { return true }; if !r.dirty { return true; }
    match review::to_segments(&r.rows, &r.orig).and_then(|s| jobs::save_reviewed(&r.dir, s.clone()).map(|_| s)) { Ok(s) => { r.orig = s; r.dirty = false; true } Err(e) => { app.toast_err(&e); false } }
}

fn start(app: &mut App, resume: bool) {
    let s = app.cfg.s("source_input").trim().to_string();
    if s.is_empty() { app.toast_err("Dán link hoặc chọn tệp video trước."); return; }
    if !s.contains("://") && !PathBuf::from(&s).is_file() { app.toast_err(&format!("Không thấy tệp này, hoặc link chưa đúng: {s}")); return; }
    if app.cfg.b("enable_dub") && app.cfg.s("dub_preset_voice").is_empty() { app.toast_err("Chọn giọng đọc ở mục 4 trước."); return; }
    if !app.save_cfg() { return; }
    app.log.clear(); app.run("process", json!({"cmd": "process", "source": s, "resume": resume}));
}

/// Thanh thao tác ở đáy: trạng thái bên trái, đúng một nút chính cho việc nên làm kế tiếp.
pub fn bar(app: &mut App, ctx: &egui::Context) {
    let (review, run) = (app.flow.review.is_some(), app.run.is_some());
    let (icon, text) = match &app.run {
        Some(Run { work, .. }) if work.stopping() => ("info", "Đang dừng…".to_string()),
        Some(r) => ("info", if r.kind == "export" { format!("Đang xuất video · {}", r.line) } else { format!("{} · {}", STEPS[r.step.clamp(1, 7) - 1], r.line) }),
        None if review => ("warn", "Xem bản dịch rồi tạo giọng".into()),
        None => match &app.last { Some((true, t)) => ("ok", t.clone()), Some((false, t)) => ("err", t.clone()), None => ("info", if app.cfg.s("source_input").is_empty() { "Dán link hoặc chọn tệp video để bắt đầu".into() } else { "Sẵn sàng".into() }) },
    };
    let mut act = 0;
    ui::dock(ctx, icon, &text, |ui| {
        if run { if ui::tinted(ui, "Dừng").clicked() { act = 1; } if ui::btn(ui, "Nhật ký").clicked() { act = 4; } }
        else if review { if ui::primary(ui, "Tạo giọng").clicked() { act = 2; } }
        else { if ui::primary(ui, "Bắt đầu").clicked() { act = 3; } if matches!(app.last, Some((false, _))) && ui::btn(ui, "Nhật ký").clicked() { act = 4; } }
    });
    match act {
        1 => if let Some(r) = &mut app.run { r.work.stop(); },
        2 => if save_review(app) { let src = app.flow.review.as_ref().and_then(|r| jobs::job(&r.dir)).map(|j| j.source).unwrap_or_default(); if !src.is_empty() { app.cfg.set("source_input", src); } app.flow.review = None; start(app, true); },
        3 => start(app, false),
        4 => app.go(Tab::Log),
        _ => {}
    }
}
