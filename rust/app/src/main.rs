#![expect(deprecated, reason = "bộ thành phần của app 1 còn dùng Id::new")]
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
//! Xưởng lồng tiếng — giao diện Rust (egui) theo bộ thành phần của app Auto Insertion.
//! Việc nặng chạy ở tiến trình riêng `dub-engine.exe` (rust/engine).
mod edit_ui;
mod flow;
mod kinh;
mod play;
#[cfg(test)]
mod tests;
#[allow(dead_code, reason = "chép nguyên từ app 1 để dễ cập nhật, có phần app này không dùng")]
mod ui;
mod wave;
mod work;
use ui::Toast;

use dub_core::{config::Config, jobs};
use eframe::egui::{self, Color32, RichText};
use serde_json::Value;
use std::path::{Path, PathBuf};
use std::time::Instant;

pub const TITLE: &str = "Xưởng lồng tiếng";

#[derive(PartialEq, Clone, Copy)]
pub enum Tab { Flow, Edit, Films, Log }
const TABS: [(Tab, &str); 4] = [(Tab::Flow, "Làm phim"), (Tab::Edit, "Biên tập"), (Tab::Films, "Phim của tôi"), (Tab::Log, "Nhật ký")];

/// Việc dài đang chạy (làm phim hoặc xuất).
pub struct Job { pub kind: &'static str, pub work: work::Work, pub step: usize, pub pct: Option<f32>, pub line: String }

pub struct App {
    tab: Tab, tab_t: Instant, pub root: PathBuf, pub cfg: Config, saved: serde_json::Map<String, Value>, pub flow: flow::Flow, pub film: Option<edit_ui::Film>, pub films: Vec<jobs::Job>,
    pub run: Option<Job>, /** việc ngắn chạy bên cạnh: tải giọng, nghe thử, đọc lại câu */ pub side: Option<(&'static str, work::Work)>, /** câu đang đọc lại: phim, số câu, chữ */ pub regen: Option<(PathBuf, i64, String)>,
    /** kết quả lần chạy gần nhất */ pub last: Option<(bool, String)>, pub log: Vec<String>, toasts: Vec<Toast>, pub settings: bool, gear_rect: egui::Rect,
    /** mép trái, phải của cột nội dung */ col: (f32, f32), ctx: egui::Context, player: play::Player,
}

/// Thư mục dự án: chỗ có `main.py` phía trên file chạy, không thì chỗ đã build.
fn find_root() -> PathBuf {
    let up = std::env::current_exe().ok().and_then(|e| e.ancestors().find(|d| d.join("main.py").is_file() && d.join("rust/engine").is_dir()).map(Path::to_path_buf));
    std::env::var_os("DUB_ROOT").map(PathBuf::from).or(up).unwrap_or_else(|| { let p = Path::new(env!("CARGO_MANIFEST_DIR")); p.ancestors().nth(2).unwrap_or(p).to_path_buf() })
}

impl App {
    pub fn new(root: PathBuf, ctx: &egui::Context) -> App {
        let cfg = Config::load(&root.join("config.json")); ui::set_theme(cfg.f("ui_theme") as usize); ui::set_mode(cfg.f("ui_mode") as usize); ui::set_clear(cfg.f("ui_clear") as usize);
        App { tab: Tab::Flow, tab_t: Instant::now(), saved: cfg.v.clone(), cfg, flow: Default::default(), film: None, films: jobs::list(&root.join("output")), run: None, side: None, regen: None, last: None, log: vec![], toasts: vec![], settings: false,
            gear_rect: egui::Rect::NOTHING, col: (0.0, 0.0), ctx: ctx.clone(), player: play::Player::new(&root), root }
    }
    pub fn toast_err(&mut self, t: &str) { self.toasts.push(Toast::new(t, None, true)); }
    pub fn toast_ok(&mut self, t: &str) { self.toasts.push(Toast::new(t, None, false)); }
    /// Báo xong việc dài, kèm nút mở thư mục: để lâu hơn thông báo thường.
    fn toast_file(&mut self, t: &str, p: PathBuf) { let mut t = Toast::new(t, Some(p), false); t.left = 20.0; self.toasts.push(t); }
    pub fn go(&mut self, t: Tab) { if t == Tab::Films { self.films = jobs::list(&self.root.join("output")); } self.tab = t; self.tab_t = Instant::now(); let now = self.ctx.input(|i| i.time); self.ctx.data_mut(|d| d.insert_temp(egui::Id::new("tab_t"), now)); }
    /// Lưu thiết lập nếu có đổi; false = lưu không được (đã báo).
    pub fn save_cfg(&mut self) -> bool {
        if self.cfg.v == self.saved { return true; }
        match self.cfg.save() { Ok(_) => { self.saved = self.cfg.v.clone(); true } Err(e) => { self.toast_err(&e); false } }
    }
    pub fn run(&mut self, kind: &'static str, cmd: Value) {
        if self.run.is_some() { return; }
        match work::Work::start(&self.root, &cmd, &self.ctx) { Ok(work) => { self.last = None; self.run = Some(Job { kind, work, step: 1, pct: None, line: "Đang khởi động…".into() }); } Err(e) => self.toast_err(&e) }
    }
    pub fn side(&mut self, kind: &'static str, cmd: Value) {
        if self.side.is_some() { self.toast_err("Đang có một việc khác chạy, đợi xong đã."); return; } if !self.save_cfg() { return; }
        match work::Work::start(&self.root, &cmd, &self.ctx) { Ok(w) => self.side = Some((kind, w)), Err(e) => self.toast_err(&e) }
    }
    pub fn open_film(&mut self, dir: &Path) {
        if let Some(f) = &mut self.film { if let Err(e) = f.save() { self.toast_err(&e); return; } if f.dir == dir { self.go(Tab::Edit); return; } }
        match edit_ui::Film::open(&self.root, dir, &self.ctx) { Ok(f) => { self.film = Some(f); self.go(Tab::Edit); } Err(e) => self.toast_err(&e) }
    }
    fn poll(&mut self) {
        let ctx = self.ctx.clone();
        for e in self.run.as_mut().map(|r| r.work.poll(&ctx)).unwrap_or_default() { self.on_run(&e); }
        for e in self.side.as_mut().map(|s| s.1.poll(&ctx)).unwrap_or_default() { self.on_side(&e); }
    }
    pub fn on_run(&mut self, e: &Value) {
        let text = e["text"].as_str().unwrap_or("");
        match e["ev"].as_str() {
            Some("log") => for l in text.lines().map(str::trim_end).filter(|l| !l.trim().is_empty()) {
                if let Some(r) = &mut self.run {
                    let (step, pct) = read_line(l); if let Some(s) = step { r.step = s; r.pct = None; } if pct.is_some() { r.pct = pct; }
                    if !l.trim_matches(['=', ' ']).is_empty() && step.is_none() { r.line = l.trim_start_matches(['-', '>', ' ']).chars().take(160).collect(); }
                    // dòng tiến độ thay dòng tiến độ ngay trước nó, nhật ký không dài vô ích
                    if pct.is_some() && self.log.last().is_some_and(|p| read_line(p).1.is_some() && p.chars().take(8).eq(l.chars().take(8))) { self.log.pop(); }
                }
                self.log.push(l.to_string());
            },
            Some("partial") => if let (Some(r), Some(d), Some(t)) = (&mut self.run, e["done"].as_f64(), e["total"].as_f64()) { if t > 0.0 { r.pct = Some((d / t * 100.0) as f32); r.line = format!("Đã tạo {d}/{t} câu giọng"); } },
            Some("failed") => { self.run = None; self.log.push(format!("[LỖI] {text}")); let stop = e["stopped"].as_bool() == Some(true); self.last = Some((stop, text.into())); if !stop { self.toast_err(text); } self.films = jobs::list(&self.root.join("output")); }
            Some("done") => {
                let kind = self.run.take().map_or("", |r| r.kind); let dir = PathBuf::from(e["dir"].as_str().unwrap_or("")); self.films = jobs::list(&self.root.join("output"));
                if kind == "export" { let f = PathBuf::from(e["file"].as_str().unwrap_or("")); self.last = Some((true, "Đã xuất video".into())); self.toast_file(&format!("Đã xuất {}", f.file_name().unwrap_or_default().to_string_lossy()), f); }
                else if flow::load_review(self, dir.clone()) { self.last = Some((true, "Dịch xong".into())); self.go(Tab::Flow); }
                else { self.last = Some((true, "Làm xong".into())); if dir.join(jobs::TIMELINE).exists() { self.open_film(&dir); self.toast_ok("Đã tạo xong giọng. Nghe lại rồi bấm Xuất video."); } else { self.toast_file("Đã làm xong phim.", dir.join(jobs::CHECKPOINT)); } }
            }
            _ => {}
        }
    }
    fn on_side(&mut self, e: &Value) {
        match e["ev"].as_str() {
            Some("log") => self.log.push(e["text"].as_str().unwrap_or("").to_string()),
            Some("failed") => { self.side = None; self.regen = None; self.toast_err(e["text"].as_str().unwrap_or("Lỗi không rõ")); }
            Some("done") => match self.side.take().map_or("", |s| s.0) {
                "voices" => { self.flow.voices = e["voices"].as_array().into_iter().flatten().filter_map(|v| v.as_str().map(String::from)).collect(); let n = self.flow.voices.len(); if n == 0 { self.toast_err("VoiceStudio chưa có giọng nào."); } else { self.toast_ok(&format!("Có {n} giọng.")); } }
                "preview" => self.player.listen(Path::new(e["path"].as_str().unwrap_or(""))),
                "to_ai" => { if let Ok(t) = std::fs::read_to_string(e["prompt"].as_str().unwrap_or("")) { self.ctx.copy_text(t); } reveal(Path::new(e["path"].as_str().unwrap_or(""))); self.toast_ok("Đã chép câu lệnh. Dán vào Gemini kèm tệp vừa mở, xong thì bấm Nhập bản dịch từ tệp."); }
                "import" => { let src = self.cfg.s("source_input").to_string(); self.films = jobs::list(&self.root.join("output")); if let Some(d) = self.films.iter().find(|j| j.source == src).map(|j| j.dir.clone()) { flow::load_review(self, d); } self.toast_ok(&format!("Đã nhập {} câu.", e["count"])); }
                "regen" => if let (Some((dir, id, text)), Some(p), Some(ms)) = (self.regen.take(), e["path"].as_str(), e["ms"].as_i64()) { let n = Path::new(p).file_name().unwrap_or_default().to_string_lossy().into_owned();
                    match &mut self.film { Some(f) if f.dir == dir => { f.voice_done(id, n, ms, text); self.toast_ok(&format!("Câu {id} đã có giọng mới.")); } _ => self.toast_err("Phim đã đóng nên giọng mới chưa được gắn vào câu.") } },
                _ => {}
            },
            _ => {}
        }
    }

    fn films_ui(&mut self, ui: &mut egui::Ui) {
        let mut act: Option<(usize, u8)> = None; let films = &self.films; let busy = self.run.is_some();
        ui::card(ui, |ui| {
            ui.horizontal(|ui| { ui::h2(ui, "Phim của tôi"); ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| if ui::btn(ui, "Mở thư mục").clicked() { let _ = std::process::Command::new("explorer").arg(self.root.join("output")).spawn(); }); });
            if films.is_empty() { ui::sub(ui, "Chưa có phim nào. Bắt đầu ở tab Làm phim."); return; }
            let h = (ui.ctx().content_rect().height() - 210.0).max(200.0);
            egui::ScrollArea::vertical().id_salt("phim").max_height(h).auto_shrink([false, true]).show_rows(ui, 52.0, films.len(), |ui, range| for i in range {
                let j = &films[i]; let (r, _) = ui.allocate_exact_size(egui::vec2(ui.available_width(), 52.0), egui::Sense::hover()); if i % 2 == 0 { ui.painter().add(ui::tile(r, 14.0, ui::soft(), Color32::TRANSPARENT)); }
                let mut u = ui.new_child(egui::UiBuilder::new().id_salt(i).max_rect(r.shrink2(egui::vec2(12.0, 8.0))).layout(egui::Layout::right_to_left(egui::Align::Center)));
                use jobs::Stage::*; let (t, c) = match j.stage { Done => ("Đã xuất".to_string(), ui::GREEN), Voiced => ("Chờ xuất".into(), ui::accent()), Review => ("Chờ xem bản dịch".into(), ui::ORANGE), Partial(n) => (format!("Dở ở bước {}", n + 1), ui::gray(120)) };
                if ui::btn(&mut u, "Thư mục").clicked() { act = Some((i, 0)); }
                if j.final_video.is_some() && ui::btn(&mut u, "Xem phim").clicked() { act = Some((i, 1)); }
                match j.stage { Done | Voiced => if j.dir.join(jobs::TIMELINE).exists() && ui::tinted(&mut u, "Biên tập").clicked() { act = Some((i, 2)); }, Review => if ui::tinted(&mut u, "Xem bản dịch").clicked() { act = Some((i, 3)); }, Partial(_) => if !busy && ui::tinted(&mut u, "Làm tiếp").clicked() { act = Some((i, 4)); } }
                ui::chip(&mut u, &t, c); let w = u.min_rect().left() - r.left() - 24.0; let g = ui::one_line(ui, &nice_name(&j.name), egui::FontId::proportional(14.5), ui::ink(), w); ui.painter().galley(egui::pos2(r.left() + 14.0, r.center().y - g.size().y / 2.0), g, ui::ink());
            });
        });
        let Some((i, a)) = act else { return }; let j = self.films[i].clone();
        match a {
            0 => { let _ = std::process::Command::new("explorer").arg(&j.dir).spawn(); }
            1 => if let Some(v) = &j.final_video { let _ = std::process::Command::new("explorer").arg(v).spawn(); },
            2 => self.open_film(&j.dir),
            _ => { if !j.source.is_empty() { self.cfg.set("source_input", j.source); } if a == 3 { if !flow::load_review(self, j.dir) { self.toast_err("Không đọc được bản dịch của phim này."); } } self.go(Tab::Flow); }
        }
    }
    fn log_ui(&mut self, ui: &mut egui::Ui) {
        ui::card(ui, |ui| {
            ui.horizontal(|ui| { ui::h2(ui, "Nhật ký"); ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| { if ui::btn(ui, "Chép tất cả").clicked() { ui.ctx().copy_text(self.log.join("\n")); } if ui::btn(ui, "Mở tệp nhật ký").clicked() { reveal(&self.root.join("output/app.log")); } }); });
            if self.log.is_empty() { ui::sub(ui, "Chưa có gì. Khi chạy, từng bước hiện ở đây."); }
            let h = (ui.ctx().content_rect().height() - 210.0).max(200.0);
            egui::ScrollArea::both().id_salt("nk").max_height(h).auto_shrink([false, true]).stick_to_bottom(true).show_rows(ui, 18.0, self.log.len(), |ui, range| for l in &self.log[range] {
                let c = if l.contains("[LỖI]") || l.contains("[ERR") { ui::RED } else if l.contains("[WARN") { ui::ORANGE } else { ui::gray(50) }; ui.add(egui::Label::new(RichText::new(l).monospace().size(12.5).color(c)).extend());
            });
        });
    }

    /// Thông báo kiểu Dynamic Island ở giữa phía trên (`ui::island`).
    fn toasts_ui(&mut self, ctx: &egui::Context) { if let Some(p) = ui::island(ctx, &mut self.toasts, 66.0) { reveal(&p); } }

    /// Thanh tab nổi kiểu iOS 26: viên kính lỏng chứa các tab, viên trắng trượt như chất lỏng. `ws` = chiều rộng từng tab.
    fn tabs_ui(&mut self, ui: &mut egui::Ui, center: egui::Pos2, ws: &[f32]) {
        let font = egui::FontId::proportional(14.5);
        let rect = egui::Rect::from_center_size(center, egui::vec2(ws.iter().sum::<f32>() + 10.0, 44.0));
        let sel = TABS.iter().position(|(t, _)| *t == self.tab).unwrap_or(0);
        let x_of = |i: usize| rect.left() + 5.0 + ws[..i].iter().sum::<f32>();
        let (l, r) = ui::liquid_span(ui.ctx(), egui::Id::new("tabs_pill"), rect.left(), x_of(sel), x_of(sel) + ws[sel]);
        let p = ui.painter();
        p.add(ui::liquid(ui.ctx(), rect, 22.0, ui::Kind::Bar, 1.0));
        // viên chọn vẽ như mọi viên chọn khác trong app; lúc trượt mới hoá thành giọt thấu kính
        ui::paint_pill(p, l, r, ws[sel], rect.top() + 4.0, rect.height() - 8.0);
        let mut held = false;
        for (i, (t, n)) in TABS.iter().enumerate() {
            let r = egui::Rect::from_min_size(egui::pos2(x_of(i), rect.top()), egui::vec2(ws[i], rect.height()));
            let resp = ui.interact(r, egui::Id::new(("tab", i)), egui::Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand);
            resp.widget_info(|| egui::WidgetInfo::selected(egui::Role::Tab, true, i == sel, n));
            let col = if i == sel { ui::lc(ui::accent(), Color32::WHITE) } else if resp.hovered() { ui::gray(30) } else { ui::gray(80) };
            let f = if i == sel { egui::FontId::new(14.5, egui::FontFamily::Name("bold".into())) } else { font.clone() };
            ui.painter().text(r.center(), egui::Align2::CENTER_CENTER, *n, f, col);
            held |= i == sel && resp.is_pointer_button_down_on();
            if resp.clicked() && *t != self.tab { self.go(*t); }
        }
        ui::lens(ui.painter(), egui::Id::new("tabs_lens"), l, r, (x_of(sel), x_of(sel) + ws[sel]), rect.top() + 4.0, rect.height() - 8.0, held);
    }

    /// Header nổi: logo + tên bên trái, thanh tab giữa, nút cài đặt tròn bên phải; nội dung cuộn chui bên dưới, nhìn xuyên qua kính.
    fn header_ui(&mut self, ctx: &egui::Context) {
        let full = ctx.content_rect();
        egui::Area::new(egui::Id::new("hdr")).order(egui::Order::Middle).fixed_pos(full.min).constrain(false).show(ctx, |ui| {
            let p = ui.painter().clone();
            let (bar, _) = ui.allocate_exact_size(egui::vec2(full.width(), 70.0), egui::Sense::hover());
            let cy = bar.top() + 38.0;
            let (cl, cr) = self.col;
            // cửa sổ hẹp: ẩn tên app, rồi thu lề từng tab, để thanh tab không đè lên logo / nút cài đặt
            let tws: Vec<f32> = TABS.iter().map(|(_, n)| ui.fonts_mut(|f| f.layout_no_wrap(n.to_string(), egui::FontId::proportional(14.5), Color32::BLACK).size().x)).collect();
            let room = cr - cl - 38.0 - 44.0 - 32.0;
            let need = tws.iter().sum::<f32>() + 160.0;
            let pad = if room >= need { 30.0 } else { 18.0 };
            let ws: Vec<f32> = tws.iter().map(|w| w + pad).collect();
            let tw = ws.iter().sum::<f32>() + 10.0;
            let ic = egui::Rect::from_min_size(egui::pos2(cl + 3.0, cy - 19.0), egui::vec2(38.0, 38.0));
            // viên kính chứa logo + tên app: nội dung cuộn bên dưới không đè lên chữ mà cũng không cần lớp phủ che mép trên
            let g = (room >= tw + 124.0).then(|| p.layout_no_wrap(TITLE.into(), egui::FontId::new(15.5, ui::bold()), ui::gray(22)));
            let left = ic.right() + g.as_ref().map_or(3.0, |g| g.size().x + 27.0);
            p.add(ui::liquid(ctx, egui::Rect::from_min_max(egui::pos2(cl, cy - 22.0), egui::pos2(left, cy + 22.0)), 22.0, ui::Kind::Bar, 1.0));
            p.circle_filled(ic.center(), 18.0, ui::accent());
            p.text(ic.center(), egui::Align2::CENTER_CENTER, "LT", egui::FontId::new(13.5, ui::bold()), Color32::WHITE);
            if let Some(g) = g { p.galley(egui::pos2(ic.right() + 9.0, cy - g.size().y / 2.0), g, ui::gray(22)); }
            // nút cài đặt
            let g = egui::Rect::from_min_size(egui::pos2(cr - 44.0, cy - 22.0), egui::vec2(44.0, 44.0));
            self.gear_rect = g;
            let gr = ui.interact(g, egui::Id::new("gear"), egui::Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand).on_hover_text("Cài đặt");
            gr.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, true, "Cài đặt"));
            let s = ui::spring(ui.ctx(), egui::Id::new("gear_s"), if gr.is_pointer_button_down_on() { 0.88 } else if gr.hovered() { 1.06 } else { 1.0 });
            let gg = egui::Rect::from_center_size(g.center(), g.size() * s);
            // bảng Cài đặt nở ra từ chính nút này: bánh răng nằm trên mặt kính đang nở và tan dần, lúc thu về thì hiện lại
            let o = ui::opened("caidat");
            let mut q = p.clone(); q.set_opacity(1.0 - (o / 0.3).min(1.0));
            q.add(ui::liquid(ctx, gg, 22.0, ui::Kind::Bar, 1.0 - (o / 0.3).min(1.0)));
            if o > 0.0 { q.set_layer_id(egui::LayerId::new(egui::Order::Tooltip, egui::Id::new("gear_top"))); }
            let rot = ui::spring(ui.ctx(), egui::Id::new("gear_r"), if self.settings { 1.0 } else { 0.0 });
            gear_icon(&q, gg.center(), 10.5 * s * (1.0 + o), rot * 1.2, ui::gray(60));
            if gr.clicked() { self.settings = !self.settings; }
            // thanh tab: giữa cửa sổ, nhưng không đè lên tên app
            let cx = bar.center().x.max(left + 16.0 + tw / 2.0).min(g.left() - 16.0 - tw / 2.0);
            self.tabs_ui(ui, egui::pos2(cx, cy), &ws);
        });
        self.settings_ui(ctx);
    }

    /// Bảng cài đặt nở ra từ nút bánh răng; đóng thì lưu.
    fn settings_ui(&mut self, ctx: &egui::Context) {
        if !self.settings { return; }
        let g = self.gear_rect; let w = 440.0; let h = ctx.content_rect().height() - g.top() - 40.0; let c = &mut self.cfg;
        let (x, out) = ui::panel(ctx, "caidat", Some(g), 0.0, |a| a.fixed_pos(egui::pos2(g.right() + 8.0 - w, g.top() - 8.0)).constrain(false), 18, |ui| {
            ui.set_width(w - 36.0); ui.set_max_height(h); ui.label(RichText::new("Cài đặt").size(19.0).family(ui::bold())); let x = ui::close_x(ui, g.center()); ui.add_space(8.0);
            egui::ScrollArea::vertical().id_salt("cd").show(ui, |ui| {
                let head = |ui: &mut egui::Ui, t: &str| { ui.add_space(8.0); ui.label(RichText::new(t).size(11.5).color(ui::gray(120))); ui.add_space(2.0); };
                let text = |ui: &mut egui::Ui, c: &mut Config, k: &str, t: &str| { let mut v = c.s(k).to_string(); if ui::field(ui, t, &mut v, w - 50.0).changed() { c.set(k, v.trim()); } };
                let tick = |ui: &mut egui::Ui, c: &mut Config, k: &str, t: &str| { let mut v = c.b(k); if ui::check(ui, &mut v, t).clicked() || v != c.b(k) { c.set(k, v); } };
                head(ui, "DỊCH");
                tick(ui, c, "ai_translation_enabled", "Dịch bằng AI");
                if c.b("ai_translation_enabled") {
                    text(ui, c, "ai_translation_base_url", "Địa chỉ dịch vụ AI"); text(ui, c, "ai_translation_model", "Tên model");
                    let mut v = c.s("ai_translation_api_key").to_string(); let l = ui::caption(ui, "Khoá API").id;
                    if ui.add_sized([w - 50.0, 32.0], egui::TextEdit::singleline(&mut v).password(true).margin(egui::vec2(8.0, 6.0))).labelled_by(l).changed() { c.set("ai_translation_api_key", v.trim()); }
                }
                head(ui, "GIỌNG ĐỌC (VOICESTUDIO)");
                text(ui, c, "dub_remote_api_base", "Địa chỉ VoiceStudio"); tick(ui, c, "voicestudio_autostart", "Tự mở VoiceStudio khi cần");
                ui.horizontal(|ui| { if ui::btn(ui, "Chọn VoiceStudio.exe…").clicked() { if let Some(p) = pick("Chọn VoiceStudio", "Chương trình", &["exe"]) { c.set("voicestudio_path", p.display().to_string()); } } let p = c.s("voicestudio_path"); ui.label(RichText::new(if p.is_empty() { "Tự tìm" } else { p }).size(12.5).color(ui::gray(110))); });
                head(ui, "GIAO DIỆN");
                let mut m = ui::mode(); if ui::seg(ui, "uimode", &mut m, &[(0, "Theo Windows"), (1, "Sáng"), (2, "Tối")]) { ui::set_mode(m); c.set("ui_mode", m); }
                ui.add_space(8.0);
                ui.horizontal(|ui| {
                    ui.spacing_mut().item_spacing.x = 10.0;
                    for (i, t) in ui::THEMES.iter().enumerate() {
                        let (r, resp) = ui.allocate_exact_size(egui::vec2(34.0, 34.0), egui::Sense::click()); let resp = resp.on_hover_text(t.name).on_hover_cursor(egui::CursorIcon::PointingHand); let on = ui::theme_idx() == i;
                        resp.widget_info(|| egui::WidgetInfo::selected(egui::Role::RadioButton, true, on, t.name));
                        let col = Color32::from_rgb((t.accent >> 16) as u8, (t.accent >> 8) as u8, t.accent as u8); if on { ui.painter().circle_stroke(r.center(), 16.0, egui::Stroke::new(2.0, col)); }
                        ui.painter().add(ui::glass(egui::Rect::from_center_size(r.center(), egui::vec2(26.0, 26.0)), 13.0, col, 0.9, false));
                        if resp.clicked() { ui::set_theme(i); c.set("ui_theme", i); }
                    }
                });
                ui.add_space(8.0);
                if ui::clear_ui(ui) { c.set("ui_clear", ui::clear()); }
                ui.add_space(8.0);
            });
            x
        });
        if x || out { self.settings = false; self.save_cfg(); }
    }
}

/// Bánh răng vẽ tay (không phụ thuộc font): 8 răng + lỗ giữa, xoay được.
fn gear_icon(p: &egui::Painter, c: egui::Pos2, r: f32, rot: f32, col: Color32) {
    let mut pts = vec![];
    for i in 0..48 {
        let a = rot + i as f32 / 48.0 * std::f32::consts::TAU;
        let tooth = ((a - rot) * 8.0 / std::f32::consts::TAU * 2.0).rem_euclid(2.0) < 1.0;
        let rr = if tooth { r } else { r * 0.74 };
        pts.push(c + egui::vec2(a.cos(), a.sin()) * rr);
    }
    p.add(egui::Shape::convex_polygon(pts, col, egui::Stroke::NONE));
    p.circle_filled(c, r * 0.36, ui::lc(Color32::from_rgb(0xF4, 0xF4, 0xF8), Color32::from_rgb(0x3A, 0x3A, 0x42)));
}

/// `raw_arg`: Explorer chỉ hiểu dấu ngoặc kép quanh đường dẫn; `arg` bọc cả "/select,…" nên tên có dấu cách thì nó mở nhầm Documents.
pub fn reveal(p: &Path) { use std::os::windows::process::CommandExt; let _ = std::process::Command::new("explorer").raw_arg(format!("/select,\"{}\"", p.display())).spawn(); }
pub fn pick(title: &str, filter: &str, exts: &[&str]) -> Option<PathBuf> { rfd::FileDialog::new().set_title(title).add_filter(filter, exts).add_filter("Tất cả tệp", &["*"]).pick_file() }

/// "ten_phim_20261223_1329" → "ten phim  ·  23/12/2026 13:29".
fn nice_name(n: &str) -> String {
    let p: Vec<&str> = n.rsplitn(3, '_').collect(); let num = |s: &str, k| s.len() == k && s.bytes().all(|b| b.is_ascii_digit());
    match p[..] { [t, d, name] if num(t, 4) && num(d, 8) => format!("{}  ·  {}/{}/{} {}:{}", name.replace('_', " "), &d[6..], &d[4..6], &d[..4], &t[..2], &t[2..]), _ => n.into() }
}

/// Dòng nhật ký → (bước 1–7 vừa bắt đầu, phần trăm).
fn read_line(l: &str) -> (Option<usize>, Option<f32>) {
    let step = l.trim().strip_prefix("BƯỚC ").and_then(|t| t.split(':').next()?.trim().parse().ok()).filter(|n| (1..=7).contains(n));
    let pct = l.find('%').and_then(|i| { let s = &l[..i]; let a = s.rfind(|c: char| !c.is_ascii_digit() && c != '.').map_or(0, |k| k + s[k..].chars().next().map_or(1, char::len_utf8)); s[a..].parse().ok() }).filter(|p| (0.0..=100.0).contains(p));
    (step, pct)
}

impl eframe::App for App {
    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        let ctx = ui.ctx().clone(); ui::backdrop(&ctx); ctx.data_mut(|d| d.insert_temp(egui::Id::new("card_i"), 0usize)); self.poll();
        egui::CentralPanel::default().frame(egui::Frame::new().inner_margin(egui::Margin::ZERO)).show(ui, |ui| {
            egui::ScrollArea::vertical().auto_shrink(false).show(ui, |ui| {
                ui.add_space(84.0); let a = ui.available_rect_before_wrap(); let w = (a.width() - 44.0).min(1240.0);
                let r = egui::Rect::from_min_size(egui::pos2(a.center().x - w / 2.0, a.top()), egui::vec2(w, a.height())); self.col = (r.left(), r.right());
                ui.scope_builder(egui::UiBuilder::new().max_rect(r), |ui| match self.tab { Tab::Flow => flow::ui(self, ui), Tab::Edit => edit_ui::ui(self, ui), Tab::Films => self.films_ui(ui), Tab::Log => self.log_ui(ui) });
                ui.add_space(24.0);
            });
        });
        if self.tab == Tab::Flow || self.run.is_some() { flow::bar(self, &ctx); } else if self.tab == Tab::Edit { edit_ui::bar(self, &ctx); }
        self.header_ui(&ctx); ui::morph_end(&ctx); self.toasts_ui(&ctx);
    }
    fn on_exit(&mut self, _gl: Option<&eframe::glow::Context>) { if let Some(f) = &mut self.film { let _ = f.save(); } flow::save_review(self); self.save_cfg(); }
}

fn setup_fonts(ctx: &egui::Context) {
    let mut f = egui::FontDefinitions::default();
    let fonts = Path::new(&std::env::var("WINDIR").unwrap_or_else(|_| "C:\\Windows".into())).join("Fonts");
    for (key, file, fam) in [("segoe", "segoeui.ttf", egui::FontFamily::Proportional), ("consolas", "consola.ttf", egui::FontFamily::Monospace)] {
        if let Ok(b) = std::fs::read(fonts.join(file)) {
            f.font_data.insert(key.into(), std::sync::Arc::new(egui::FontData::from_owned(b)));
            f.families.entry(fam).or_default().insert(0, key.into());
        }
    }
    // Ký hiệu ↺ ▶ ✔ và chữ Trung, Hàn, Nhật (câu gốc của phim) không có trong Segoe UI → thêm font dự phòng.
    for (key, file) in [("sym", "seguisym.ttf"), ("emoji", "seguiemj.ttf"), ("hoa", "msyh.ttc"), ("han", "malgun.ttf"), ("nhat", "YuGothR.ttc")] {
        if let Ok(b) = std::fs::read(fonts.join(file)) {
            f.font_data.insert(key.into(), std::sync::Arc::new(egui::FontData::from_owned(b)));
            for fam in [egui::FontFamily::Proportional, egui::FontFamily::Monospace] { f.families.entry(fam).or_default().push(key.into()); }
        }
    }
    // Họ "bold" = Segoe UI Semibold cho tiêu đề (RichText::strong của egui chỉ đổi màu, không đậm).
    let bold = egui::FontFamily::Name("bold".into());
    let mut fam: Vec<String> = vec![];
    if let Ok(b) = std::fs::read(fonts.join("seguisb.ttf")) { f.font_data.insert("segoe_sb".into(), std::sync::Arc::new(egui::FontData::from_owned(b))); fam.push("segoe_sb".into()); }
    fam.extend(f.families.get(&egui::FontFamily::Proportional).cloned().unwrap_or_default());
    f.families.insert(bold, fam);
    ctx.set_fonts(f);
    ui::theme(ctx);
}

fn main() -> eframe::Result {
    let opts = |r| eframe::NativeOptions { viewport: egui::ViewportBuilder::default().with_title(TITLE).with_icon(eframe::icon_data::from_png_bytes(include_bytes!("../icon.png")).unwrap_or_default()).with_inner_size([1280.0, 840.0]).with_min_inner_size([900.0, 600.0]).with_maximized(true), renderer: r, ..Default::default() };
    let start = |cc: &eframe::CreationContext| -> Result<Box<dyn eframe::App>, Box<dyn std::error::Error + Send + Sync>> { kinh::init(cc.gl.as_ref()); setup_fonts(&cc.egui_ctx); Ok(Box::new(App::new(find_root(), &cc.egui_ctx))) };
    // máy không có OpenGL (điều khiển từ xa, driver cũ) thì dùng wgpu, kính lỏng tự hạ thành kính mờ
    eframe::run_native(TITLE, opts(eframe::Renderer::Glow), Box::new(start)).or_else(|_| eframe::run_native(TITLE, opts(eframe::Renderer::Wgpu), Box::new(start)))
}
