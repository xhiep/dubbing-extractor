//! Giao diện dùng chung: màu kiểu iOS, thẻ (card), nút chính, ghi chú, ô chọn tệp, xem trước văn bản.
use eframe::egui::{self, Color32, RichText};

use crate::kinh;
use std::sync::atomic::{AtomicU32, AtomicUsize, Ordering::Relaxed};

/// Bộ màu chủ đề: màu nhấn + 4 góc nền + 4 đốm màu loang (kiểu hình nền iOS).
pub struct Theme { pub name: &'static str, pub accent: u32, pub corners: [u32; 4], pub blobs: [u32; 4] }
pub const THEMES: [Theme; 7] = [
    Theme { name: "Xanh dương", accent: 0x007AFF, corners: [0xEAF0FF, 0xF4ECFF, 0xE8F6F3, 0xFFF2E8], blobs: [0x9CC4FF, 0xD4B8FF, 0xFFCFB0, 0xA8E8D8] },
    Theme { name: "Tím", accent: 0x9F44D3, corners: [0xF1EAFF, 0xFFEAF6, 0xEAF0FF, 0xF6EEFF], blobs: [0xC9A8FF, 0xFFB8E0, 0xA8C8FF, 0xE0C0FF] },
    Theme { name: "Hồng", accent: 0xE8254B, corners: [0xFFEDF1, 0xFFF3EA, 0xF3ECFF, 0xFFEEF5], blobs: [0xFFB0C0, 0xFFD0A8, 0xD8B8FF, 0xFFC0DC] },
    Theme { name: "Cam", accent: 0xE07C00, corners: [0xFFF5E6, 0xFFEEE8, 0xFFF8E6, 0xFFF0EA], blobs: [0xFFD39A, 0xFFB8A0, 0xFFE49A, 0xF8C8B0] },
    Theme { name: "Xanh lá", accent: 0x1E9E48, corners: [0xEAF8EE, 0xF2FAE8, 0xE8F7F5, 0xF3FAEC], blobs: [0xA8E8B8, 0xC8F0A0, 0xA0E0D8, 0xD8F0B8] },
    Theme { name: "Xanh ngọc", accent: 0x0A97B0, corners: [0xE8F8FB, 0xEAF3FF, 0xEBFAF5, 0xEEF5FF], blobs: [0x9EE4F0, 0xA8D8FF, 0xB8F0E0, 0xC0E0FF] },
    Theme { name: "Than chì", accent: 0x56565E, corners: [0xF2F3F5, 0xF4F3F7, 0xF1F4F5, 0xF6F5F3], blobs: [0xC4C8D2, 0xD6D0E0, 0xCCD6DA, 0xE0DAD2] },
];
static THEME: AtomicUsize = AtomicUsize::new(0);
static MODE: AtomicUsize = AtomicUsize::new(0); // 0 theo Windows, 1 sáng, 2 tối
static DARK: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
pub fn mode() -> usize { MODE.load(Relaxed) }
pub fn set_mode(m: usize) { MODE.store(m.min(2), Relaxed); }
pub fn dark() -> bool { DARK.load(Relaxed) }
/// Chọn màu theo chế độ sáng / tối.
pub fn lc(light: Color32, dark_c: Color32) -> Color32 { if dark() { dark_c } else { light } }
/// Xám cho chữ: số nhỏ = đậm; ở chế độ tối tự đảo để vẫn đọc rõ.
pub fn gray(n: u8) -> Color32 { if dark() { Color32::from_gray((252.0 - n as f32 * 0.7) as u8) } else { Color32::from_gray(n) } }
pub fn ink() -> Color32 { gray(28) }
/// Mặt kính: trắng sữa (sáng) hoặc khói xám (tối) với độ đục a.
pub fn surf(a: u8) -> Color32 { if dark() { Color32::from_rgba_unmultiplied(34, 34, 40, a) } else { Color32::from_rgba_unmultiplied(255, 255, 255, a) } }
/// Độ trong suốt chọn trong Cài đặt: 0 = đặc, 50 = mặc định, 100 = trong nhất.
static CLEAR: AtomicUsize = AtomicUsize::new(50);
pub fn clear() -> usize { CLEAR.load(Relaxed) }
pub fn set_clear(v: usize) { CLEAR.store(v.min(100), Relaxed); }
/// Thanh "Độ trong suốt" chỉ chỉnh NÚT và PHẦN NỔI (thanh, bảng, menu, viên chọn); nền, thẻ, ô con, ô nhập cố định (người dùng yêu cầu 24/12).
/// Mức 0 = đặc hẳn (`dac`), 50 = đúng `mid`, 100 = trong hẳn, chỉ còn viền sáng, bóng và chữ. Mọi thứ đi qua đây để luôn đồng bộ.
fn trong(mid: Color32, dac: Color32) -> Color32 { let t = clear() as f32 / 50.0; if t < 1.0 { dac.lerp_to_gamma(mid, t) } else { mid.gamma_multiply(2.0 - t) } }
/// Như `trong` nhưng chỉ tính độ đục 0..1.
fn cloudy(a: f32) -> f32 { let t = clear() as f32 / 50.0; if t < 1.0 { 1.0 - (1.0 - a) * t } else { a * (2.0 - t) } }
/// Thân nút. `k`: 1 = nút thường, > 1 = đang rê / bấm, < 1 = nền rãnh, nút khoá.
pub fn btn_fill(k: f32) -> Color32 {
    let dac = lc(Color32::from_rgb(0xDF, 0xDF, 0xE6), Color32::from_rgb(0x44, 0x44, 0x4D));
    let dac = if k > 1.0 { dac.lerp_to_gamma(Color32::from_rgb(118, 118, 128), 0.3 * (k - 1.0)) } else { dac.lerp_to_gamma(lc(Color32::WHITE, Color32::from_rgb(0x1E, 0x1E, 0x22)), 1.0 - k) };
    trong(Color32::from_rgba_unmultiplied(118, 118, 128, (255.0 * k * if dark() { 0.21 } else { 0.09 }) as u8), dac)
}
fn solid_a() -> f32 { cloudy(if dark() { 0.78 } else { 0.92 }) }
/// Nút tô màu đậm (nút chính, nút Xoá).
pub fn solid(c: Color32) -> Color32 { c.gamma_multiply(solid_a()) }
/// Chữ trên nút `solid`: trắng; ở nền sáng khi thân đã nhạt thì đổi sang màu đậm cùng tông, chữ trắng sẽ chìm mất.
pub fn on_solid(c: Color32) -> Color32 { if !dark() && solid_a() < 0.75 { c.lerp_to_gamma(Color32::BLACK, 0.4) } else { Color32::WHITE } }
static ACC: AtomicU32 = AtomicU32::new(0x007AFF);
pub fn theme_idx() -> usize { THEME.load(Relaxed) }
pub fn set_theme(i: usize) { THEME.store(i.min(THEMES.len() - 1), Relaxed); }
const fn hex(c: u32) -> Color32 { Color32::from_rgb((c >> 16) as u8, (c >> 8) as u8, c as u8) }
/// Màu nhấn hiện tại (đang chuyển dần sang chủ đề mới nếu vừa đổi).
pub fn accent() -> Color32 { hex(ACC.load(Relaxed)) }
pub const GREEN: Color32 = Color32::from_rgb(0x24, 0xA1, 0x48);
pub const RED: Color32 = Color32::from_rgb(0xE0, 0x3A, 0x30);
pub const ORANGE: Color32 = Color32::from_rgb(0xD9, 0x7A, 0x00);
pub const BG: Color32 = Color32::from_rgb(0xF2, 0xF2, 0xF7);
pub const SEG_BG: Color32 = Color32::from_rgb(0xE3, 0xE3, 0xE8);

/// ease-out bậc 3 — đường cong chuyển động mặc định của iOS (nhanh lúc đầu, chậm dần).
pub fn ease(t: f32) -> f32 { egui::emath::easing::cubic_out(t.clamp(0.0, 1.0)) }

pub fn theme(ctx: &egui::Context) {
    ctx.set_theme(if dark() { egui::Theme::Dark } else { egui::Theme::Light });
    ctx.all_styles_mut(|s| {
        use egui::{FontFamily::Proportional, FontId, TextStyle::*};
        s.text_styles = [(Heading, FontId::new(22.0, Proportional)), (Body, FontId::new(15.0, Proportional)), (Button, FontId::new(15.0, Proportional)),
            (Small, FontId::new(12.5, Proportional)), (Monospace, FontId::new(13.5, egui::FontFamily::Monospace))].into();
        s.animation_time = 0.22;
        s.spacing.item_spacing = egui::vec2(10.0, 8.0);
        s.spacing.button_padding = egui::vec2(14.0, 6.0);
        s.spacing.interact_size.y = 32.0;
        s.spacing.text_edit_width = 160.0;
        s.spacing.menu_margin = egui::Margin::symmetric(13, 8); // ô chú thích
        let v = &mut s.visuals;
        v.panel_fill = lc(BG, Color32::from_rgb(0x12, 0x12, 0x16));
        v.window_fill = lc(Color32::WHITE, Color32::from_rgb(0x2C, 0x2C, 0x30));
        v.window_corner_radius = 16.0.into();
        v.window_stroke = egui::Stroke::new(1.0, lc(Color32::from_rgb(0xDD, 0xDD, 0xE4), Color32::from_rgb(0x48, 0x48, 0x50)));
        v.popup_shadow = egui::Shadow { offset: [0, 8], blur: 24, spread: 0, color: Color32::from_black_alpha(if dark() { 120 } else { 40 }) }; // menu, thông báo: bóng mềm
        v.extreme_bg_color = lc(Color32::WHITE, Color32::from_rgb(0x1E, 0x1E, 0x22)); // nền ô nhập
        v.text_edit_bg_color = Some(v.extreme_bg_color);
        v.faint_bg_color = Color32::from_rgba_unmultiplied(118, 118, 128, 24); // sọc dòng bảng thấy rõ trên nền kính
        v.hyperlink_color = accent();
        v.selection.bg_fill = accent().lerp_to_gamma(lc(Color32::WHITE, Color32::BLACK), if dark() { 0.45 } else { 0.78 });
        v.selection.stroke = egui::Stroke::new(2.0, lc(accent().lerp_to_gamma(Color32::BLACK, 0.15), accent().lerp_to_gamma(Color32::WHITE, 0.5))); // cũng là màu chữ của mục đang chọn; độ dày phải là số nguyên, không thì ô nhập co lại và nhích đi khi bấm vào
        v.widgets.noninteractive.fg_stroke = egui::Stroke::new(1.0, ink());
        v.widgets.noninteractive.bg_stroke = egui::Stroke::new(1.0, lc(Color32::from_rgb(0xE5, 0xE5, 0xEA), Color32::from_rgb(0x3A, 0x3A, 0x40)));
        let w = &mut v.widgets;
        for x in [&mut w.noninteractive, &mut w.inactive, &mut w.hovered, &mut w.active, &mut w.open] { x.corner_radius = 10.0.into(); }
        let line = lc(Color32::from_rgb(0xD1, 0xD1, 0xD6), Color32::from_rgb(0x48, 0x48, 0x50));
        w.inactive.weak_bg_fill = btn_fill(1.0); // nút phụ: nền xám trong, không viền
        w.inactive.bg_fill = lc(Color32::from_rgb(0xEF, 0xEF, 0xF4), Color32::from_rgb(0x2C, 0x2C, 0x32));
        w.inactive.bg_stroke = egui::Stroke::new(1.0, line);
        w.inactive.fg_stroke = egui::Stroke::new(1.0, ink());
        w.hovered.weak_bg_fill = btn_fill(1.45);
        w.hovered.bg_stroke = egui::Stroke::new(1.0, accent().lerp_to_gamma(Color32::WHITE, 0.55));
        w.hovered.fg_stroke = egui::Stroke::new(1.0, gray(0));
        w.hovered.expansion = 0.0;
        w.active.weak_bg_fill = btn_fill(1.8);
        w.active.bg_stroke = egui::Stroke::new(1.5, accent());
        w.active.fg_stroke = egui::Stroke::new(1.0, gray(0));
        w.active.expansion = -1.5; // bấm: nút co nhẹ như bị ấn
    });
}

/// Nút chính kiểu iOS: viên xanh, bấm co lại 0,95 rồi bật về bằng lò xo; rê chuột sáng lên.
pub fn primary(ui: &mut egui::Ui, text: &str) -> egui::Response {
    let font = egui::FontId::proportional(15.0);
    let g = ui.fonts_mut(|f| f.layout_no_wrap(text.to_string(), font, if ui.is_enabled() { on_solid(accent()) } else { gray(130) }));
    let size = g.size() + egui::vec2(32.0, 16.0);
    let (rect, resp) = ui.allocate_exact_size(egui::vec2(size.x, size.y.max(34.0)), egui::Sense::click());
    let on = ui.is_enabled();
    resp.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, on, text));
    let s = spring(ui.ctx(), resp.id.with("s"), if !on { 1.0 } else if resp.is_pointer_button_down_on() { 1.05 } else if resp.hovered() { 1.03 } else { 1.0 });
    let h = ui.ctx().animate_bool_with_time(resp.id.with("h"), resp.hovered() && on, 0.15);
    let r = egui::Rect::from_center_size(rect.center(), rect.size() * s);
    let p = ui.painter();
    if on { p.add(lift(r, r.height() / 2.0)); }
    // nút bị khoá: kính xám trung tính, chữ xám — không dùng màu nhấn nhạt (nhìn đục ở nền tối)
    let fill = if on { solid(accent().lerp_to_gamma(Color32::WHITE, 0.12 * h)) } else { btn_fill(0.7) };
    p.add(glass(r, r.height() / 2.0, fill, if on { 0.9 } else { 0.5 }, false));
    p.galley(r.center() - g.size() / 2.0, g, gray(130));
    if on { resp.on_hover_cursor(egui::CursorIcon::PointingHand) } else { resp }
}
/// Nút phụ nổi bật (kiểu "tinted" của iOS): nền màu nhấn nhạt, chữ màu nhấn.
pub fn tinted(ui: &mut egui::Ui, text: &str) -> egui::Response {
    let c = accent();
    nut(ui, true, Some(trong(c.gamma_multiply(if dark() { 0.24 } else { 0.10 }), lc(Color32::WHITE, Color32::from_rgb(0x1E, 0x1E, 0x22)).lerp_to_gamma(c, if dark() { 0.35 } else { 0.18 }))), egui::Button::new(RichText::new(text).family(bold()).size(14.0).color(lc(c.lerp_to_gamma(Color32::BLACK, 0.12), c.lerp_to_gamma(Color32::WHITE, 0.4)))).min_size(egui::vec2(0.0, 34.0)))
}
pub fn primary_en(ui: &mut egui::Ui, on: bool, text: &str) -> egui::Response { ui.add_enabled_ui(on, |ui| primary(ui, text)).inner }

/// Lò xo tắt dần (spring) như UIKit: độ cứng 260, tỉ số giảm chấn ~0,82 → vượt nhẹ rồi về đích. Trả giá trị hiện tại.
pub fn spring(ctx: &egui::Context, id: egui::Id, target: f32) -> f32 { spring_from(ctx, id, target, target) }
pub fn spring_from(ctx: &egui::Context, id: egui::Id, start: f32, target: f32) -> f32 {
    let dt = ctx.input(|i| i.stable_dt).clamp(0.0, 1.0 / 30.0);
    let (mut x, mut v) = ctx.data_mut(|d| *d.get_temp_mut_or(id, (start, 0.0f32)));
    let (k, c) = (260.0, 26.5);
    let h = dt / 4.0;
    for _ in 0..4 { let a = k * (target - x) - c * v; v += a * h; x += v * h; }
    if (target - x).abs() < 0.0005 && v.abs() < 0.002 { x = target; v = 0.0; } else { ctx.request_repaint(); }
    ctx.data_mut(|d| d.insert_temp(id, (x, v)));
    x
}

/// Lò xo với độ cứng k và giảm chấn c tuỳ chọn (spring_from dùng k=260).
pub fn spring_kc(ctx: &egui::Context, id: egui::Id, start: f32, target: f32, k: f32, c: f32) -> f32 {
    let dt = ctx.input(|i| i.stable_dt).clamp(0.0, 1.0 / 30.0);
    let (mut x, mut v) = ctx.data_mut(|d| *d.get_temp_mut_or(id, (start, 0.0f32)));
    let h = dt / 6.0;
    for _ in 0..6 { let a = k * (target - x) - c * v; v += a * h; x += v * h; }
    if (target - x).abs() < 0.05 && v.abs() < 0.5 { x = target; v = 0.0; } else { ctx.request_repaint(); }
    ctx.data_mut(|d| d.insert_temp(id, (x, v)));
    x
}

/// Viên trượt "chất lỏng": mép đi trước nhanh, mép sau kéo theo → viên dãn dài khi chạy rồi co về (như thanh chọn iOS 26).
/// `x0` = mép trái của thanh: lò xo tính theo mép này nên thanh dời chỗ thì viên đi theo ngay, chỉ trượt khi đổi lựa chọn.
pub fn liquid_span(ctx: &egui::Context, id: egui::Id, x0: f32, l_t: f32, r_t: f32) -> (f32, f32) {
    let (l_t, r_t) = (l_t - x0, r_t - x0);
    let cur = ctx.data_mut(|d| d.get_temp::<(f32, f32)>(id.with("l"))).map_or(l_t, |x| x.0);
    let (kl, kr) = if l_t > cur + 0.5 { (150.0, 420.0) } else if l_t < cur - 0.5 { (420.0, 150.0) } else { (300.0, 300.0) };
    let c = |k: f32| 1.6 * k.sqrt();
    (x0 + spring_kc(ctx, id.with("l"), l_t, l_t, kl, c(kl)), x0 + spring_kc(ctx, id.with("r"), r_t, r_t, kr, c(kr)))
}
/// Vẽ viên trắng của thanh chọn: dãn ngang thì dẹt lại (giữ "thể tích"), có bóng mềm và viền mảnh.
pub fn paint_pill(p: &egui::Painter, l: f32, r: f32, base_w: f32, top: f32, h: f32) {
    let stretch = ((r - l) / base_w.max(1.0)).max(0.5);
    let hh = (h / stretch.sqrt()).clamp(h * 0.78, h);
    let rect = egui::Rect::from_min_max(egui::pos2(l, top + (h - hh) / 2.0), egui::pos2(r, top + (h + hh) / 2.0));
    let cr = hh / 2.0;
    p.add(lift(rect, cr));
    p.add(glass(rect, cr, lc(Color32::from_white_alpha((255.0 * cloudy(0.92)) as u8), btn_fill(1.0)), 1.0, false));
}

/// Một thông báo. Hết `left` giây thì tự tắt; đồng hồ chỉ chạy lúc nó đang nằm trong đảo và chuột không ở trên.
pub struct Toast { pub text: String, pub path: Option<std::path::PathBuf>, pub err: bool, id: u64, pub left: f32 }
impl Toast {
    pub fn new(text: impl Into<String>, path: Option<std::path::PathBuf>, err: bool) -> Toast {
        static N: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(1);
        Toast { text: text.into(), path, err, id: N.fetch_add(1, std::sync::atomic::Ordering::Relaxed), left: if err { 12.0 } else { 7.0 } }
    }
}
/// `s` = lò xo (vị trí, vận tốc): rộng, cao, hiện, giọt phụ (0 = trong lòng đảo, 1 = đã tách ra). `txt` = chữ hiện tới đâu.
#[derive(Clone, Copy)]
pub struct Island { s: [(f32, f32); 4], txt: f32, cur: u64, last: std::time::Instant, hover: bool }
/// Cỡ viên đen lúc thu gọn: đảo mọc ra từ cỡ này và co về cỡ này rồi mới biến mất.
const PILL: egui::Vec2 = egui::vec2(112.0, 34.0);
/// Thông báo kiểu Dynamic Island (đo từng khung trong video của người dùng): viên đen ở giữa trên, mép trên đứng yên, nở đều hai bên; đóng thì chữ tắt ngay,
/// thân co lại ~270 ms. Có nhiều thông báo thì cái mới nhất nằm trong đảo, các cái còn lại dồn vào giọt tròn tách ra bên phải (bấm để đổi chỗ).
/// `top` = mép trên của đảo. Trả tệp cần mở thư mục nếu người dùng bấm "Mở thư mục".
pub fn island(ctx: &egui::Context, v: &mut Vec<Toast>, top: f32) -> Option<std::path::PathBuf> {
    // trùng hệt nhau thì chỉ giữ cái mới nhất: bấm lại một nút lỗi không được xếp hàng 12 giây mỗi lần
    for i in (0..v.len()).rev() { if v[i + 1..].iter().any(|n| (&n.text, &n.path, n.err) == (&v[i].text, &v[i].path, v[i].err)) { v.remove(i); } }
    let id = egui::Id::new("dao"); let now = std::time::Instant::now();
    let st = ctx.data(|d| d.get_temp::<Island>(id));
    if v.is_empty() && st.is_none() { return None; }
    let mut st = st.unwrap_or(Island { s: [(PILL.x, 0.0), (PILL.y, 0.0), (0.0, 0.0), (0.0, 0.0)], txt: 0.0, cur: 0, last: now, hover: false });
    if let Some(t) = v.last_mut().filter(|t| t.id == st.cur && !st.hover) { t.left -= (now - st.last).as_secs_f32(); if t.left <= 0.0 { v.pop(); } }
    st.last = now;
    let cur = v.last().map_or(0, |t| t.id); if cur != st.cur { st.cur = cur; st.txt = 0.0; }
    let (screen, white) = (ctx.content_rect(), Color32::WHITE); let c = |a: u8| Color32::from_white_alpha(a);
    let lay = |t: &str, z: f32, w: f32| ctx.fonts_mut(|f| f.layout(t.into(), egui::FontId::proportional(z), white, w));
    const OPEN: &str = "Mở thư mục";
    let open = v.last().filter(|t| t.path.is_some()).map(|_| lay(OPEN, 13.0, f32::INFINITY));
    let bw = open.as_ref().map_or(0.0, |g| g.size().x + 24.0 + 12.0);
    let text = v.last().map(|t| lay(&t.text, 14.5, (screen.width() - 260.0 - bw).clamp(160.0, 440.0)));
    let full = text.as_ref().map_or(PILL, |g| egui::vec2(16.0 + 24.0 + 12.0 + g.size().x + 14.0 + bw + 28.0 + 14.0, g.size().y.max(28.0) + 24.0));
    // lò xo: (đích, độ cứng, tỉ số giảm chấn)
    let shown = !v.is_empty() || st.s[0].0 > PILL.x + 12.0; let grow = full.x > st.s[0].0;
    let (k, z) = if grow { (340.0, 0.74) } else { (300.0, 0.80) };
    let dt = ctx.input(|i| i.stable_dt).min(1.0 / 30.0); let mut rest = true;
    for (x, (to, k, z)) in st.s.iter_mut().zip([(full.x, k, z), (full.y, k, z), (shown as u8 as f32, 500.0, 0.9), ((v.len() > 1) as u8 as f32, 240.0f32, 0.62f32)]) {
        for _ in 0..8 { x.1 += (k * (to - x.0) - 2.0 * z * k.sqrt() * x.1) * dt / 8.0; x.0 += x.1 * dt / 8.0; }
        let e = if to > 2.0 { 0.1 } else { 0.002 }; if (x.0 - to).abs() < e && x.1.abs() < e * 30.0 { *x = (to, 0.0); } else { rest = false; }
    }
    if text.is_some() && (st.s[0].0 - full.x).abs() < full.x * 0.2 { st.txt = (st.txt + dt / 0.16).min(1.0); }
    if !shown && st.s[2].0 < 0.02 { ctx.data_mut(|d| d.remove::<Island>(id)); return None; }
    if !rest || text.is_some() && st.txt < 1.0 { ctx.request_repaint(); } else if let Some(t) = v.last() { ctx.request_repaint_after(std::time::Duration::from_secs_f32(t.left.max(0.01))); }
    let (vis, b) = (st.s[2].0.clamp(0.0, 1.0), st.s[3].0.max(0.0));
    let z = 0.3 + 0.7 * vis; let r = egui::Rect::from_min_size(egui::pos2(screen.center().x - st.s[0].0 * z / 2.0, screen.top() + top - (1.0 - vis) * 14.0), egui::vec2(st.s[0].0, st.s[1].0) * z);
    let vis = (vis * 4.0).min(1.0); // gần như đen đặc ngay từ đầu, chỉ cỡ là thay đổi
    let d = PILL.y * (0.6 + 0.4 * b.min(1.0)); let dot = (b > 0.02).then(|| egui::Rect::from_center_size(egui::pos2(r.right() - PILL.y / 2.0 + b * (PILL.y + 8.0), r.center().y), egui::Vec2::splat(d)));
    let cr = (r.height() / 2.0).min(28.0);
    let (mut out, mut close, mut swap) = (None, false, false);
    let o = egui::Area::new(id).order(egui::Order::Foreground).fixed_pos(r.min).constrain(false).fade_in(false).show(ctx, |ui| {
        ui.allocate_rect(dot.map_or(r, |x| r.union(x)), egui::Sense::hover());
        let p = ui.painter().clone().with_clip_rect(screen);
        // thân luôn đen như trên iPhone ở cả hai chế độ; viền sáng rất mảnh để nổi trên nền tối
        if kinh::on() { p.add(kinh::Glass { mode: kinh::Mode::Lens, r, cr, b: dot, goo: 24.0 * (1.0 - ((b - 0.55) / 0.4).clamp(0.0, 1.0)), bend: 1.0, tint: [0.0, 0.0, 0.0, 1.0], lum: 0.3, shade: 0.35, dark: true, vis, ..Default::default() }.shape()); }
        else { for (r, cr) in dot.map(|x| (x, d / 2.0)).into_iter().chain([(r, cr)]) { p.add(egui::Shadow { offset: [0, 6], blur: 22, spread: 0, color: Color32::from_black_alpha((90.0 * vis) as u8) }.as_shape(r, cr)); p.add(tile(r, cr, Color32::from_black_alpha((255.0 * vis) as u8), c((34.0 * vis) as u8))); } }
        if let (Some(x), true) = (dot, v.len() > 1) {
            let rest = &v[..v.len() - 1]; let bad = rest.iter().any(|t| t.err); let col = if bad { RED } else { GREEN };
            let q = ui.interact(x, id.with("giot"), egui::Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand).on_hover_text("Xem thông báo còn lại");
            q.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, true, format!("Còn {} thông báo", rest.len())));
            let mut p = p.clone(); p.set_opacity(((b - 0.45) / 0.4).clamp(0.0, 1.0));
            if rest.len() == 1 { icon(&p, x.center(), 9.5, if bad { "err" } else { "ok" }, col, white); }
            else { p.circle_filled(x.center(), 11.0, col); p.text(x.center(), egui::Align2::CENTER_CENTER, rest.len(), egui::FontId::new(13.0, bold()), white); }
            swap = q.clicked();
        }
        let (Some(t), Some(g)) = (v.last(), text) else { return };
        if st.txt <= 0.0 { return; }
        // chữ đặt theo cỡ cuối, thân đang nở thì cắt theo thân
        let f = egui::Rect::from_center_size(egui::pos2(r.center().x, r.top() + full.y / 2.0), full);
        let mut p = p.with_clip_rect(r); p.set_opacity(st.txt);
        icon(&p, egui::pos2(f.left() + 28.0, f.center().y), 12.0, if t.err { "err" } else { "ok" }, if t.err { RED } else { GREEN }, white);
        let tr = egui::Rect::from_min_size(egui::pos2(f.left() + 52.0, f.center().y - g.size().y / 2.0), g.size());
        ui.interact(tr, id.with("chu"), egui::Sense::hover()).widget_info(|| egui::WidgetInfo::labeled(egui::Role::Label, true, &t.text));
        p.galley(tr.min, g, white);
        let btn = |r: egui::Rect, name: &str| { let q = ui.interact(r, id.with(name), egui::Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand); q.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, true, name));
            p.rect_filled(r, r.height() / 2.0, c(if q.is_pointer_button_down_on() { 90 } else if q.hovered() || q.has_focus() { 66 } else { 40 })); q.clicked() };
        let x = egui::Rect::from_center_size(egui::pos2(f.right() - 28.0, f.center().y), egui::Vec2::splat(28.0));
        close = btn(x, "✕"); for s in [1.0, -1.0] { p.line_segment([x.center() + egui::vec2(-4.5, -4.5 * s), x.center() + egui::vec2(4.5, 4.5 * s)], egui::Stroke::new(1.8, white)); }
        if let Some(g) = open {
            let m = egui::Rect::from_min_size(egui::pos2(x.left() - 12.0 - g.size().x - 24.0, f.center().y - 14.0), egui::vec2(g.size().x + 24.0, 28.0));
            if btn(m, OPEN) { out = t.path.clone(); }
            p.galley(m.center() - g.size() / 2.0, g, white);
        }
    });
    ctx.move_to_top(o.response.layer_id); // bảng mở sau không được che thông báo
    st.hover = ctx.input(|i| i.pointer.hover_pos()).is_some_and(|p| r.contains(p));
    if close { v.pop(); } else if swap { v.rotate_right(1); }
    if close || swap { ctx.request_repaint(); }
    ctx.data_mut(|d| d.insert_temp(id, st));
    out
}
/// Bảng nổi đang mở hoặc đang thu về, chạy như giọt kính lỏng của iOS (đo từng khung 33 ms trong video menu Wi-Fi):
/// mở: nút hoá thành giọt bầu dục trong veo, phình ra quá đích ~4 % rồi về, góc từ tròn vuông dần, chữ hiện sau;
/// đóng: kính hết đục ngay, rơi nhẹ xuống rồi co lại, chảy nhập vào nút đang phồng ra, còn đuôi giọt rút lên sau cùng.
/// `s` = lò xo (vị trí, vận tốc): tâm ngang, tâm dọc, rộng, cao, độ vuông của góc, nút (1 = hiện đủ), độ rơi (điểm).
struct Morph { src: egui::Rect, to: egui::Rect, kind: Kind, dim: f32, s: [(f32, f32); 7], den: f32, frame: u64, pass: u64, open: bool, shapes: Vec<egui::epaint::ClippedShape> }
const IN_BTN: [(f32, f32); 7] = [(0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (1.0, 0.0), (0.0, 0.0)];
thread_local! { static MORPH: std::cell::RefCell<std::collections::HashMap<egui::Id, Morph>> = Default::default(); }

impl Morph {
    fn p(&self) -> f32 { ((self.s[2].0 + self.s[3].0) / 2.0).clamp(0.0, 1.0) }
    /// Cỡ giọt lúc vừa rời nút: cùng diện tích với nút nhưng tròn hơn.
    fn drop0(&self) -> egui::Vec2 { let z = self.src.size(); let q = (z.y / z.x).powf(0.25); egui::vec2(z.x * q, z.y / q) }
    /// Khung của giọt / bảng lúc này.
    fn mask(&self) -> egui::Rect {
        let (a, b, d, s) = (self.src.center(), self.to.center(), self.drop0(), &self.s);
        egui::Rect::from_center_size(a + (b - a) * egui::vec2(s[0].0, s[1].0) + egui::vec2(0.0, s[6].0), (d + (self.to.size() - d) * egui::vec2(s[2].0, s[3].0)).max(egui::Vec2::splat(6.0)))
    }
    /// Nút còn dính vào giọt kính (đang tách ra hoặc đang nhập lại).
    /// Lúc còn nhỏ thì nằm trong lòng giọt, lớn dần mới về đúng chỗ, nên không lòi "tai" ra ngoài.
    fn btn(&self) -> Option<egui::Rect> { let k = self.s[5].0.clamp(0.0, 1.0); (k > 0.02).then(|| { let r = grown(self.src, k); r.translate((self.mask().center() - r.center()) * (1.0 - k * k * (3.0 - 2.0 * k))) }) }
    fn still(&self) -> bool { self.den == 1.0 && self.s[..5].iter().all(|x| *x == (1.0, 0.0)) }
    fn step(&mut self, ctx: &egui::Context, open: bool) {
        let f = ctx.cumulative_frame_nr();
        if std::mem::replace(&mut self.frame, f) == f { return; } // egui có thể vẽ một khung hai lượt
        if self.open && !open { self.s[6].1 = 45.0 * (self.to.height() * 0.14).min(16.0); } // vừa đóng: rơi xuống rồi mới bị hút lên
        self.open = open;
        // (độ cứng, tỉ số giảm chấn); bảng lớn đi chậm hơn và ít nảy hơn menu
        let kz: [(f32, f32); 7] = if open { [(1100.0, 0.8), (1100.0, 0.8), (484.0, 0.7), (484.0, 0.72), (if self.kind == Kind::Menu { 170.0 } else { 560.0 }, 1.0), /* bảng lớn: góc vuông sớm để chữ sát lề không bị cắt lâu */ (1600.0, 1.0), (280.0, 1.0)] } else { [(290.0, 0.88), (290.0, 0.9), (280.0, 0.85), (300.0, 0.88), (500.0, 1.0), (190.0, 0.88), (280.0, 1.0)] };
        let (v, less) = if self.kind == Kind::Menu { (1.0f32, 0.0) } else { (0.72, 0.12) };
        let d = self.drop0(); let small = |to: f32, d: f32, b: f32| if (to - d).abs() < 20.0 { 0.0 } else { ((0.6 * b - d) / (to - d)).min(0.0) }; // thu về nhỏ hơn nút để nút nuốt trọn giọt; không được dương: nút rộng và dẹt (dòng bảng) thì p() không về 0, lớp mờ nền nằm lại mãi
        let end = [0.0, 0.0, small(self.to.width(), d.x, self.src.width()), small(self.to.height(), d.y, self.src.height()), 0.0];
        let dt = ctx.input(|i| i.stable_dt).min(1.0 / 30.0); let mut rest = true;
        for (i, (x, (k, z))) in self.s.iter_mut().zip(kz).enumerate() {
            let to = match i { 5 => !open as u8 as f32, 6 => 0.0, _ => if open { 1.0 } else { end[i] } };
            let (k, c, h) = (k * v * v, 2.0 * (z + less).min(1.0) * k.sqrt() * v, dt / 8.0);
            for _ in 0..8 { x.1 += (k * (to - x.0) - c * x.1) * h; x.0 += x.1 * h; }
            let eps = if i == 6 { 0.1 } else { 0.001 }; if (x.0 - to).abs() < eps && x.1.abs() < eps * 30.0 { *x = (to, 0.0); } else { rest = false; }
        }
        let to = open as u8 as f32; self.den += (to - self.den) * (1.0 - (-dt / if open { 0.07 } else { 0.045 }).exp());
        if (self.den - to).abs() < 0.004 { self.den = to; } else { rest = false; }
        if !rest { ctx.request_repaint(); }
    }
    /// Vẽ lại `shapes` vào `list` từ vị trí `at`: hình đầu là mặt kính, còn lại lộ dần trong giọt kính.
    fn paint(&self, screen: egui::Rect, list: &mut egui::layers::PaintList, at: usize) {
        let (m, p, e, still) = (self.mask(), self.p(), self.den, self.still());
        let ease = |x: f32, a: f32, b: f32| { let t = ((x - a) / (b - a)).clamp(0.0, 1.0); t * t * (3.0 - 2.0 * t) };
        let text = ease(p, 0.5, 0.97) * e; let sq = self.s[4].0.clamp(0.0, 1.0); let btn = self.s[5].0.clamp(0.0, 1.0);
        let (cr0, cr1) = (m.width().min(m.height()) / 2.0, self.kind.cr());
        let g = kinh::Glass { oval: 1.0 - sq, b: self.btn(), ..mat(m, cr0 + (cr1 - cr0) * sq, self.kind) };
        let vis = if self.open { ease(e, 0.0, 0.3) } else { 1.0 - ease(btn, 0.7, 0.98) }; // giọt nhập xong thì kính tan vào nút
        let s = 0.8 + 0.2 * (self.s[2].0 + self.s[3].0) / 2.0;
        let t = egui::emath::TSTransform::new(m.center() - self.to.center().to_vec2() * s - egui::Pos2::ZERO, s);
        let clip = m.shrink2(m.size() * 0.146 * (1.0 - sq) + egui::Vec2::splat(0.27 * g.cr * sq)); // khung chữ nhật lớn nhất nằm lọt trong giọt: chữ không lòi ra bốn góc
        for (i, src) in self.shapes.iter().enumerate() {
            list.mutate_shape(egui::layers::ShapeIdx(at + i), |c| {
                if i == 0 {
                    let mut v = vec![];
                    // hộp thoại: cả màn hình phía sau mờ đi như lúc mở app trên iPhone; menu và bảng Cài đặt thì nền giữ nguyên
                    if self.dim > 0.0 && kinh::on() { let g = lc(Color32::from_rgb(150, 154, 168), Color32::from_rgb(4, 4, 8)).to_normalized_gamma_f32();
                        v.push(kinh::Glass { mode: kinh::Mode::Veil(0.0), r: screen, blur: 1.0 + 9.0 * p, tint: [g[0], g[1], g[2], self.dim / 255.0 * p], vis: (p * 5.0).min(1.0), dark: dark(), ..Default::default() }.shape()); }
                    else if self.dim > 0.0 { v.push(egui::Shape::rect_filled(screen, 0.0, Color32::from_rgba_unmultiplied(16, 18, 30, (self.dim * p) as u8))); }
                    // kính trong veo lúc còn là giọt, đục dần tới chất kính của bảng; giới hạn độ sáng cho chữ cũng chỉ siết khi có chữ
                    v.push(if kinh::on() { kinh::Glass { blur: g.blur * e + if self.open { 0.0 } else { 4.0 * (1.0 - btn) }, bend: if self.open { g.bend } else { g.bend * (1.0 - ease(btn, 0.4, 0.95)) }, tint: [g.tint[0], g.tint[1], g.tint[2], g.tint[3] * e], lum: if g.dark { 1.0 - (1.0 - g.lum) * e } else { g.lum * e }, vis, ..g }.shape() } else { liquid_flat(m, g.cr, self.kind, vis) });
                    *c = egui::epaint::ClippedShape::new(screen, egui::Shape::Vec(v));
                    return;
                }
                *c = src.clone();
                if still { return; } // mở xong: đứng yên, nét từng điểm ảnh
                c.clip_rect = (t * c.clip_rect).intersect(clip);
                c.transform_after_tessellation = t * c.transform_after_tessellation;
                fade(&mut c.shape, text);
            });
        }
        // chữ vừa hiện còn nằm dưới mặt kính: nhoè và cong ở mép, nét dần khi bảng đứng lại
        let q = 1.0 - text;
        if kinh::on() && !still && text > 0.02 && q > 0.02 { list.add(screen, kinh::Glass { mode: kinh::Mode::Lens, blur: 4.0 * q, bend: g.bend * q, lum: q, tint: [0.0; 4], shade: 0.0, vis, ..g }.shape()); }
    }
}
/// Nút phồng dần từ giọt: `k` = 0 nhỏ, 1 = đúng cỡ nút.
fn grown(r: egui::Rect, k: f32) -> egui::Rect { r.scale_from_center(0.45 + 0.55 * k) }
fn fade(s: &mut egui::Shape, a: f32) {
    match s {
        egui::Shape::Vec(v) => for x in v { fade(x, a) },
        egui::Shape::Text(t) => t.opacity_factor *= a,
        s => egui::epaint::shape_transform::adjust_colors(s, move |c| if *c != Color32::PLACEHOLDER { *c = c.gamma_multiply(a) }),
    }
}

/// Khung của nút vừa bấm (trong vài khung hình gần đây; `backdrop` ghi lại).
fn just_clicked(ctx: &egui::Context) -> Option<egui::Rect> { ctx.data(|d| d.get_temp::<(u64, egui::Rect)>(egui::Id::new("nut_bam"))).filter(|x| x.0 + 5 > ctx.cumulative_frame_nr()).map(|x| x.1) }

/// Mở như mở app trên iPhone: gọi ngay sau khi vẽ xong lớp nổi `layer` (khung thật `to`), mọi hình trong lớp hiện ra trong giọt kính đang nở từ nút `src` ra `to`.
/// Chỉ đổi hình vẽ, chỗ bắt chuột vẫn ở vị trí cuối nên bấm được ngay, không phải đợi. Hình đầu tiên của lớp là chỗ dành cho mặt kính.
pub fn morph(ctx: &egui::Context, layer: egui::LayerId, to: egui::Rect, src: Option<egui::Rect>, kind: Kind, dim: f32) {
    let shapes: Vec<_> = ctx.graphics_mut(|g| g.entry(layer).all_entries().cloned().collect());
    if shapes.iter().all(|s| matches!(s.shape, egui::Shape::Noop)) { return; } // khung đầu egui chỉ đo cỡ, chưa hiện gì
    MORPH.with_borrow_mut(|m| {
        let from = || src.or_else(|| just_clicked(ctx)).unwrap_or(to.scale_from_center(0.4));
        let e = m.entry(layer.id).or_insert_with(|| Morph { src: from(), to, kind, dim, s: IN_BTN, den: 0.0, frame: 0, pass: 0, open: true, shapes: vec![] });
        // đang thu về mà mở lại: cùng nút thì chạy tiếp từ chỗ đang dở, nút khác thì nở lại từ nút mới
        if let Some(r) = src { e.src = r; } else if !e.open { (e.src, e.s, e.den) = (from(), IN_BTN, 0.0); }
        (e.to, e.pass, e.shapes) = (to, ctx.cumulative_pass_nr(), shapes);
        e.step(ctx, true);
        let screen = ctx.content_rect();
        ctx.graphics_mut(|g| e.paint(screen, g.entry(layer), 0));
    });
}
/// Gọi cuối mỗi khung: bảng nào không còn được vẽ thì phát lại hình cuối của nó, chảy về đúng nút đã bấm rồi bỏ; ô chú thích thì đổi nền sang kính.
pub fn morph_end(ctx: &egui::Context) {
    let (pass, screen) = (ctx.cumulative_pass_nr(), ctx.content_rect());
    MORPH.with_borrow_mut(|m| m.retain(|id, e| {
        if e.pass >= pass { return true; }
        e.step(ctx, false);
        if e.s[5].0 > 0.995 && e.p() < 0.02 { return false; }
        ctx.graphics_mut(|g| {
            let l = g.entry(egui::LayerId::new(egui::Order::Foreground, id.with("dong"))); let at = l.next_idx().0;
            for _ in &e.shapes { l.add(screen, egui::Shape::Noop); }
            e.paint(screen, l, at);
        });
        true
    }));
    let tips: Vec<_> = ctx.memory(|m| m.layer_ids().filter(|l| l.order == egui::Order::Tooltip && m.areas().is_visible(l)).collect());
    ctx.graphics_mut(|g| for l in tips { let Some(p) = g.get_mut(l) else { continue }; if p.is_empty() { continue; }
        // khung mặc định của egui = [bóng, ô chữ nhật]; độ đậm của ô chính là độ hiện dần
        p.mutate_shape(egui::layers::ShapeIdx(0), |c| if let egui::Shape::Vec(v) = &c.shape { if let Some(egui::Shape::Rect(r)) = v.last() { c.shape = liquid_still(r.rect, 14.0, Kind::Menu, r.fill.a() as f32 / 255.0); } }); });
}
fn panel_id(name: &str) -> egui::Id { egui::Id::new(("bang", name)) }
fn away(id: egui::Id) -> f32 { MORPH.with_borrow(|m| m.get(&id).map_or(0.0, |e| 1.0 - e.s[5].0)).clamp(0.0, 1.0) }
/// Nút mở bảng `name` đã hoá thành kính tới đâu: 0 = nút còn nguyên, 1 = đã thành bảng.
pub fn opened(name: &str) -> f32 { away(panel_id(name)) }
#[cfg(test)]
pub fn mask_of(name: &str) -> Option<egui::Rect> { MORPH.with_borrow(|m| m.get(&panel_id(name)).map(|e| e.btn().map_or(e.mask(), |b| b.union(e.mask())))) }

/// Bảng nổi bằng kính, nở ra từ nút `src` (không cho thì lấy nút vừa bấm), chặn mọi thao tác phía sau. Trả (kết quả, có bấm ra ngoài hoặc Esc không).
pub fn panel<R>(ctx: &egui::Context, name: &str, src: Option<egui::Rect>, dim: f32, place: impl FnOnce(egui::Area) -> egui::Area, margin: i8, add: impl FnOnce(&mut egui::Ui) -> R) -> (R, bool) {
    let id = panel_id(name); let layer = egui::LayerId::new(egui::Order::Foreground, id);
    let ar = place(egui::Area::new(id).order(egui::Order::Foreground).fade_in(false)).show(ctx, |ui| {
        ui.painter().add(egui::Shape::Noop); // chỗ của mặt kính
        let out = ui.interact(ctx.content_rect(), id.with("ngoai"), egui::Sense::click_and_drag()).is_pointer_button_down_on();
        (egui::Frame::new().inner_margin(egui::Margin::same(margin)).show(ui, add).inner, out)
    });
    ctx.memory_mut(|m| m.set_modal_layer(layer));
    let to = ar.response.rect;
    morph(ctx, layer, to, src, Kind::Panel, dim);
    let out = ar.inner.1 && ctx.input(|i| i.pointer.press_origin()).is_some_and(|p| !to.contains(p));
    (ar.inner.0, out || ctx.input(|i| i.key_pressed(egui::Key::Escape)))
}
/// Hộp thoại nở ngay tại nút vừa bấm (đẩy vào trong cửa sổ nếu nút ở sát mép), phải chọn một nút mới đóng.
pub fn modal<R>(ctx: &egui::Context, name: &str, add: impl FnOnce(&mut egui::Ui) -> R) -> R {
    let sc = ctx.content_rect();
    let c = MORPH.with_borrow(|m| m.get(&panel_id(name)).filter(|e| e.open).map(|e| e.src)).or_else(|| just_clicked(ctx)).map_or(sc.center(), |r| r.center());
    panel(ctx, name, None, 70.0, |a| a.pivot(egui::Align2::CENTER_CENTER).fixed_pos(c).constrain_to(sc.shrink(16.0)), 24, |ui| { ui.set_min_width(300.0); ui.set_max_width(460.0); add(ui) }).0
}
/// Nút ✕ tròn đóng bảng, tâm ở `c`.
pub fn close_x(ui: &mut egui::Ui, c: egui::Pos2) -> bool {
    let r = ui.interact(egui::Rect::from_center_size(c, egui::vec2(40.0, 40.0)), ui.id().with("dong"), egui::Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand);
    r.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, true, "Đóng"));
    let s = spring(ui.ctx(), r.id.with("s"), if r.is_pointer_button_down_on() { 0.88 } else if r.hovered() { 1.08 } else { 1.0 });
    icon(ui.painter(), c, 15.0 * s, "x", btn_fill(if r.hovered() { 1.45 } else { 1.0 }), gray(70));
    r.clicked()
}
/// Ô chọn: viên thuốc như các nút, có dấu ⌃⌄; bấm thì chính nó chảy thành menu kính nằm đè lên chỗ cũ (như menu Wi-Fi của iOS). Mục trong menu dùng `item`.
pub fn combo<R>(ui: &mut egui::Ui, id: impl std::hash::Hash + std::fmt::Debug, w: f32, cur: &str, add: impl FnOnce(&mut egui::Ui) -> R) -> egui::Response {
    let id = ui.make_persistent_id(id); let pid = id.with("popup");
    let g = one_line(ui, cur, egui::FontId::proportional(14.5), ink(), if w > 0.0 { w - 34.0 } else { f32::INFINITY });
    let (rect, _) = ui.allocate_exact_size(egui::vec2(if w > 0.0 { w } else { g.size().x + 40.0 }, ui.spacing().interact_size.y), egui::Sense::hover());
    let r = ui.interact(rect, id, egui::Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand);
    r.widget_info(|| { let mut i = egui::WidgetInfo::new(egui::Role::ComboBox); i.enabled = ui.is_enabled(); i.current_text_value = Some(cur.into()); i });
    let k = 1.0 - away(pid); let b = grown(rect, k);
    let mut p = ui.painter().clone(); p.multiply_opacity(((k - 0.5) / 0.4).clamp(0.0, 1.0)); // chỉ hiện khi giọt đã phủ tới
    p.add(nut_shape(ui, &r, b, ui.is_enabled(), None));
    p.galley(egui::pos2(b.left() + 12.0, b.center().y - g.size().y / 2.0), g, ink());
    let c = egui::pos2(b.right() - 13.0, b.center().y); for d in [-1.0, 1.0] { p.add(egui::Shape::line([(-3.5, 2.5), (0.0, 6.0), (3.5, 2.5)].map(|(x, y)| c + egui::vec2(x, y * d)).to_vec(), egui::Stroke::new(1.5, gray(95)))); }
    // chưa nở xong thì chưa nhận chuột: bấm đúp vào ô sẽ đóng menu chứ không chọn nhầm mục đầu nằm ngay dưới con trỏ
    let at = |a| egui::RectAlign { parent: a, child: a }; let ready = MORPH.with_borrow(|m| m.get(&pid).is_some_and(|e| e.open && e.p() > 0.9));
    let o = egui::Popup::menu(&r).id(pid).align(at(egui::Align2::LEFT_TOP)).align_alternatives(&[at(egui::Align2::LEFT_BOTTOM)]).gap(0.0).width(rect.width()).interactable(ready).frame(egui::Frame::new().inner_margin(6))
        .show(|ui| { ui.spacing_mut().item_spacing.y = 1.0; egui::ScrollArea::vertical().max_height(330.0).show(ui, add).inner });
    if let Some(o) = o { morph(ui.ctx(), egui::LayerId::new(egui::Order::Foreground, pid), o.response.rect, Some(rect), Kind::Menu, 0.0); }
    r
}
/// Một mục của menu: ✓ đứng trước mục đang chọn, rê chuột thì cả dòng sáng lên. Trả true khi chọn sang mục này.
pub fn item(ui: &mut egui::Ui, on: bool, t: &str) -> bool {
    let g = ui.fonts_mut(|f| f.layout_no_wrap(t.into(), egui::FontId::proportional(15.0), ink()));
    let (r, e) = ui.allocate_exact_size(egui::vec2((g.size().x + 46.0).max(ui.available_width()), 32.0), egui::Sense::click());
    e.widget_info(|| egui::WidgetInfo::selected(egui::Role::MenuItemRadio, true, on, t));
    let h = ui.ctx().animate_bool_with_time(e.id, e.hovered() || e.has_focus(), 0.12) * if e.is_pointer_button_down_on() { 1.7 } else { 1.0 };
    let p = ui.painter(); p.rect_filled(r, 16.0, lc(Color32::from_black_alpha(20), Color32::from_white_alpha(32)).gamma_multiply(h));
    if on { p.add(egui::Shape::line([(12.0, 0.5), (15.5, 4.0), (22.0, -4.5)].map(|(x, y)| egui::pos2(r.left() + x, r.center().y + y)).to_vec(), egui::Stroke::new(1.8, ink()))); }
    p.galley(egui::pos2(r.left() + 30.0, r.center().y - g.size().y / 2.0), g, ink());
    e.clicked() && !on
}

/// Nền kính lỏng: gradient pastel loang + đốm màu mềm theo chủ đề; đổi chủ đề thì màu chảy dần sang (~0,4 s).
pub fn backdrop(ctx: &egui::Context) {
    let want = match mode() { 1 => false, 2 => true, _ => ctx.system_theme() == Some(egui::Theme::Dark) };
    // màu nền nút nằm trong style: đổi độ trong suốt (kéo thanh, hoặc mức đã lưu nạp lúc mở app) thì nạp lại
    if want != dark() || ctx.global_style().visuals.widgets.inactive.weak_bg_fill != btn_fill(1.0) { DARK.store(want, Relaxed); theme(ctx); }
    let th = &THEMES[theme_idx()];
    let dk = |c: u32, k: f32, base: f32| { let f = |x: u32| ((x & 255) as f32 * k + base) as u32; (f(c >> 16) << 16) | (f(c >> 8) << 8) | f(c) };
    let target: Vec<u32> = if dark() {
        // nền tối: góc gần đen, đốm màu trầm cùng tông màu nhấn (đốm pastel hạ sáng sẽ ngả nâu / xanh rêu)
        std::iter::once(dk(th.accent, 0.85, 38.0)).chain(th.corners.iter().map(|&c| dk(c, 0.06, 4.0))).chain([0.30, 0.20, 0.24, 0.16].map(|k| dk(th.accent, k, 26.0))).collect()
    } else { std::iter::once(th.accent).chain(th.corners).chain(th.blobs).collect() };
    let id = egui::Id::new("theme_cols");
    let mut cur: Vec<[f32; 3]> = ctx.data_mut(|d| d.get_temp(id)).unwrap_or_else(|| target.iter().map(|&c| [(c >> 16) as f32, ((c >> 8) & 255) as f32, (c & 255) as f32]).collect());
    let k = 1.0 - (-ctx.input(|i| i.stable_dt).min(0.1) * 9.0).exp();
    let mut moving = false;
    for (c, &t) in cur.iter_mut().zip(&target) {
        for (j, v) in c.iter_mut().enumerate() { let tv = ((t >> (16 - 8 * j)) & 255) as f32; if (tv - *v).abs() > 0.6 { moving = true; *v += (tv - *v) * k; } else { *v = tv; } }
    }
    ctx.data_mut(|d| d.insert_temp(id, cur.clone()));
    let col = |i: usize| Color32::from_rgb(cur[i][0] as u8, cur[i][1] as u8, cur[i][2] as u8);
    let acc = col(0);
    let old = ACC.swap(((acc.r() as u32) << 16) | ((acc.g() as u32) << 8) | acc.b() as u32, Relaxed);
    if moving { ctx.request_repaint(); }
    if moving || old != ACC.load(Relaxed) { theme(ctx); }
    PPP.store(ctx.pixels_per_point().to_bits(), Relaxed);
    // nhớ khung của nút vừa bấm (chuột, hoặc Enter / Space trên nút đang chọn) để bảng nổi biết nở ra từ đâu
    let id = ctx.interaction_snapshot(|s| s.clicked).or_else(|| ctx.input(|i| i.key_pressed(egui::Key::Enter) || i.key_pressed(egui::Key::Space)).then(|| ctx.memory(|m| m.focused())).flatten());
    if let Some(r) = id.and_then(|id| ctx.read_response(id)) { let f = ctx.cumulative_frame_nr(); ctx.data_mut(|d| d.insert_temp(egui::Id::new("nut_bam"), (f, r.rect))); }
    paint_bg(ctx, &ctx.layer_painter(egui::LayerId::background()));
}
fn paint_bg(ctx: &egui::Context, p: &egui::Painter) {
    let Some(cur) = ctx.data(|d| d.get_temp::<Vec<[f32; 3]>>(egui::Id::new("theme_cols"))) else { return };
    let col = |i: usize| Color32::from_rgb(cur[i][0] as u8, cur[i][1] as u8, cur[i][2] as u8);
    let r = ctx.content_rect();
    let mut m = egui::Mesh::default();
    m.colored_vertex(r.left_top(), col(1)); m.colored_vertex(r.right_top(), col(2)); m.colored_vertex(r.left_bottom(), col(3)); m.colored_vertex(r.right_bottom(), col(4));
    m.add_triangle(0, 1, 2); m.add_triangle(1, 3, 2);
    p.add(m);
    let t = ctx.input(|i| i.time) as f32 * 0.05; // trôi rất chậm cho cảm giác "sống", không gây chú ý
    for (n, (cx, cy, rad)) in [(0.15, 0.2, 0.45), (0.85, 0.15, 0.4), (0.7, 0.85, 0.5), (0.2, 0.9, 0.4)].into_iter().enumerate() {
        let c = egui::pos2(r.left() + r.width() * (cx + 0.03 * (t + cx * 9.0).sin()), r.top() + r.height() * (cy + 0.03 * (t * 1.3 + cy * 7.0).cos()));
        blob(p, c, r.width().max(r.height()) * rad, col(5 + n));
    }
}
/// Cỡ một điểm ảnh thật tính theo điểm giao diện (cập nhật mỗi khung ở `backdrop`), để làm mịn mép đúng 1 điểm ảnh.
static PPP: AtomicU32 = AtomicU32::new(0x3F80_0000);
fn px() -> f32 { 1.0 / f32::from_bits(PPP.load(Relaxed)) }
/// Đường viền bo góc liên tục kiểu Apple (cong dần từ cạnh vào góc, không gãy như nối thẳng với cung tròn); hình viên thuốc thì là cung tròn.
/// Trả (điểm, pháp tuyến hướng ra ngoài) theo chiều kim đồng hồ.
fn rr_path(r: egui::Rect, cr: f32) -> (Vec<(egui::Pos2, egui::Vec2)>, f32) {
    use egui::{pos2, vec2, Vec2};
    let half = r.width().min(r.height()) / 2.0;
    let cr = cr.min(half).max(0.5);
    let k = ((half / cr - 1.0) / 0.52866).clamp(0.0, 1.0); // 0 = cung tròn, 1 = cong liên tục trọn vẹn
    let n = ((2.5 * (cr / px()).sqrt()).ceil() as usize).clamp(8, 28);
    let bez = |p: [(f32, f32); 4], u: f32| { let v = 1.0 - u; p.iter().zip([v * v * v, 3.0 * v * v * u, 3.0 * v * u * u, u * u * u]).fold(Vec2::ZERO, |s, (q, w)| s + vec2(q.0, q.1) * w) };
    // góc trên-trái bán kính 1, đi từ cạnh trái lên cạnh trên
    let f = |t: f32| {
        let a = t * std::f32::consts::FRAC_PI_2; let arc = vec2(1.0 - a.cos(), 1.0 - a.sin());
        let c = if t < 0.3 { bez([(0.0, 1.52866), (0.0, 1.08849), (0.0, 0.86841), (0.07491, 0.63149)], t / 0.3) }
            else if t < 0.7 { bez([(0.07491, 0.63149), (0.16906, 0.37282), (0.37282, 0.16906), (0.63149, 0.07491)], (t - 0.3) / 0.4) }
            else { bez([(0.63149, 0.07491), (0.86841, 0.0), (1.08849, 0.0), (1.52866, 0.0)], (t - 0.7) / 0.3) };
        arc + (c - arc) * k
    };
    let q: Vec<(Vec2, Vec2)> = (0..=n).map(|i| { let t = i as f32 / n as f32; let d = f((t + 0.02).min(1.0)) - f((t - 0.02).max(0.0)); 
        // hai đầu lấy pháp tuyến đúng 90°: ở hình tròn, điểm cuối góc này trùng điểm đầu góc kia, lệch chút là lộ vệt sáng
        (f(t) * cr, if i == 0 { vec2(1.0, 0.0) } else if i == n { vec2(0.0, 1.0) } else { vec2(-d.y, d.x).normalized() }) }).collect();
    let mut out = Vec::with_capacity(4 * (n + 1));
    out.extend(q.iter().map(|(p, d)| (pos2(r.left() + p.x, r.top() + p.y), vec2(-d.x, -d.y))));
    out.extend(q.iter().map(|(p, d)| (pos2(r.right() - p.y, r.top() + p.x), vec2(d.y, -d.x))));
    out.extend(q.iter().map(|(p, d)| (pos2(r.right() - p.x, r.bottom() - p.y), *d)));
    out.extend(q.iter().map(|(p, d)| (pos2(r.left() + p.y, r.bottom() - p.x), vec2(-d.y, d.x))));
    (out, cr)
}
/// Tô kín đường viền, mép ngoài tan dần trong 1 điểm ảnh nên không bị răng cưa.
fn body(c: egui::Pos2, path: &[(egui::Pos2, egui::Vec2)], col: impl Fn(f32) -> Color32) -> egui::Shape {
    let (mut m, h, n) = (egui::Mesh::default(), px() / 2.0, path.len() as u32);
    m.colored_vertex(c, col(c.y));
    for &(p, d) in path { m.colored_vertex(p - d * h, col(p.y)); m.colored_vertex(p + d * h, Color32::TRANSPARENT); }
    for k in 0..n { let (a, b) = (1 + 2 * k, 1 + 2 * ((k + 1) % n)); m.add_triangle(0, a, b); m.add_triangle(a, a + 1, b); m.add_triangle(a + 1, b + 1, b); }
    egui::Shape::mesh(m)
}
/// Dải viền quanh `path`: mỗi vòng = (độ lệch vào trong, độ đậm 0..1), màu theo pháp tuyến.
fn ring(path: &[(egui::Pos2, egui::Vec2)], loops: &[(f32, f32)], col: impl Fn(egui::Vec2) -> Color32) -> egui::Shape {
    let mut m = egui::Mesh::default();
    for &(p, d) in path { let c = col(d); for &(o, a) in loops { m.colored_vertex(p - d * o, c.gamma_multiply(a)); } }
    let (n, w) = (path.len() as u32, loops.len() as u32);
    for k in 0..n { for j in 0..w - 1 { let (a, b) = (w * k + j, w * ((k + 1) % n) + j); m.add_triangle(a, a + 1, b); m.add_triangle(a + 1, b + 1, b); } }
    egui::Shape::mesh(m)
}
/// Ô phẳng bo góc liên tục: nền `fill`, viền `line` mảnh 1 điểm ảnh.
pub fn tile(r: egui::Rect, cr: f32, fill: Color32, line: Color32) -> egui::Shape {
    let (path, _) = rr_path(r, cr); let h = px() / 2.0;
    egui::Shape::Vec(vec![body(r.center(), &path, |_| fill), ring(&path, &[(-h, 0.0), (h, 1.0), (3.0 * h, 0.0)], |_| line)])
}
/// Khung con chứa nội dung, nền là `tile`.
pub fn tile_ui<R>(ui: &mut egui::Ui, cr: f32, fill: Color32, line: Color32, m: egui::Margin, add: impl FnOnce(&mut egui::Ui) -> R) -> R {
    let bg = ui.painter().add(egui::Shape::Noop);
    let r = egui::Frame::new().inner_margin(m).show(ui, add);
    ui.painter().set(bg, tile(r.response.rect, cr, fill, line));
    r.inner
}
/// Nền xám nhạt của khung con trong thẻ.
pub fn soft() -> Color32 { Color32::from_rgba_unmultiplied(118, 118, 128, 18) }
/// Nút phụ hình viên thuốc.
/// Mũi tên gập / mở kiểu iOS (›, xoay xuống khi mở) cho CollapsingHeader.
pub fn chevron(ui: &mut egui::Ui, open: f32, r: &egui::Response) {
    let (rot, c) = (egui::emath::Rot2::from_angle(open * std::f32::consts::FRAC_PI_2), r.rect.center());
    let p = [egui::vec2(-2.0, -4.5), egui::vec2(2.5, 0.0), egui::vec2(-2.0, 4.5)].map(|v| c + rot * v);
    ui.painter().add(egui::Shape::line(p.to_vec(), egui::Stroke::new(1.8, gray(110))));
}
/// Cuộn ngang trong trang: bảng còn nằm dưới mép cửa sổ thì không hiện thanh (egui kéo thanh đó lên đáy cửa sổ khi rê chuột tới).
pub fn hscroll(ui: &egui::Ui) -> egui::ScrollArea {
    use egui::scroll_area::ScrollBarVisibility as V;
    egui::ScrollArea::horizontal().scroll_bar_visibility(if ui.cursor().top() < ui.clip_rect().bottom() { V::VisibleWhenNeeded } else { V::AlwaysHidden })
}
pub fn btn<'a>(ui: &mut egui::Ui, t: impl egui::IntoAtoms<'a>) -> egui::Response { nut(ui, true, None, egui::Button::new(t)) }
/// Mọi nút phụ đi qua đây: kính trong mà nổi như nút Trung tâm điều khiển trong video Wi-Fi của người dùng. Thân xám trong, viền sáng mảnh ở góc đón sáng,
/// bóng mềm; bấm thì phồng ra, trong hơn và viền rực lên. `tint` = màu thân riêng (nút xanh nhạt, nút Xoá).
pub fn nut(ui: &mut egui::Ui, on: bool, tint: Option<Color32>, b: egui::Button) -> egui::Response {
    let bg = ui.painter().add(egui::Shape::Noop); let old = ui.visuals().widgets.clone();
    let w = &mut ui.visuals_mut().widgets; for x in [&mut w.noninteractive, &mut w.inactive, &mut w.hovered, &mut w.active, &mut w.open] { x.weak_bg_fill = Color32::TRANSPARENT; x.bg_stroke = egui::Stroke::NONE; x.expansion = 0.0; }
    let r = ui.add_enabled(on, b); ui.visuals_mut().widgets = old;
    if ui.is_rect_visible(r.rect) { ui.painter().set(bg, nut_shape(ui, &r, r.rect, on && ui.is_enabled(), tint)); }
    r.on_hover_cursor(egui::CursorIcon::PointingHand)
}
/// Bóng nâng nút lên, chỉ đổ ra ngoài mép: để cả dưới thân thì lọt qua kính, nút ở nền sáng bị xám đục.
fn lift(r: egui::Rect, cr: f32) -> egui::Shape {
    let a = if dark() { 60.0 } else { 34.0 };
    ring(&rr_path(r, cr).0, &[(-6.0, 0.0), (-2.5, 0.35), (0.0, 1.0)], |d| Color32::from_black_alpha((a * (0.45 + 0.55 * d.y)).max(0.0) as u8))
}
fn nut_shape(ui: &egui::Ui, r: &egui::Response, rect: egui::Rect, on: bool, tint: Option<Color32>) -> egui::Shape {
    let down = on && r.is_pointer_button_down_on(); let ctx = ui.ctx();
    let h = ctx.animate_bool_with_time(r.id.with("nut_h"), on && r.hovered(), 0.15); let k = spring(ctx, r.id.with("nut"), down as u8 as f32);
    let q = rect.expand(rect.height().min(40.0) * 0.07 * k); let cr = (q.height() / 2.0).min(17.0);
    let m = (1.0 + 0.45 * h) * (1.0 - 0.45 * k.clamp(0.0, 1.0)) * if on { 1.0 } else { 0.5 };
    let fill = tint.map_or_else(|| btn_fill(m), |c| c.gamma_multiply(m.min(1.0)));
    let mut v = vec![if on { lift(q, cr) } else { egui::Shape::Noop },
        glass(q, cr, fill, if on { 0.85 + 0.35 * h + 0.9 * k.clamp(0.0, 1.0) } else { 0.35 }, false)];
    if r.has_focus() { v.push(egui::Shape::rect_stroke(q, cr, egui::Stroke::new(1.5, accent()), egui::StrokeKind::Inside)); }
    egui::Shape::Vec(v)
}

/// Ánh sáng chiếu từ trên-trái: viền sáng mạnh ở góc trên-trái và phản xạ nhẹ ở góc dưới-phải (đặc trưng Liquid Glass).
fn light(d: egui::Vec2) -> f32 { let l = d.dot(egui::vec2(-0.55, -0.83)); l.max(0.0).powf(1.3) + 0.6 * (-l).max(0.0).powf(2.0) }
fn wa(a: f32) -> Color32 { Color32::from_white_alpha(a.clamp(0.0, 255.0) as u8) }

/// Vẽ một mảng kính lỏng: bóng mềm, thân trong mờ sáng dần lên trên, dải khúc xạ sáng ở mép, viền phản quang và đường viền mảnh.
/// `fill` là màu thân (không nhân sẵn alpha), `rim` 0..1 độ sáng viền.
pub fn glass(r: egui::Rect, cr: f32, fill: Color32, rim: f32, shadow: bool) -> egui::Shape {
    // (dải khúc xạ, viền phản quang) = nền + phần đón sáng; nền tối: viền mảnh, chỉ sáng ở góc đón sáng để không chói
    let (b0, b1, e0, e1) = if dark() { (0.0, 22.0, 20.0, 78.0) } else { (4.0, 34.0, 50.0, 120.0) };
    let (path, cr) = rr_path(r, cr);
    let mut v = vec![];
    if shadow { v.push(egui::Shape::Rect(egui::Shadow { offset: [0, 8], blur: 28, spread: 0, color: Color32::from_rgba_unmultiplied(30, 40, 80, 24) }.as_shape(r, cr))); }
    // thân: trên sáng hơn dưới
    let top = fill.lerp_to_gamma(Color32::from_white_alpha(fill.a().saturating_add(30)), if dark() { 0.08 } else { 0.14 });
    let h = px() / 2.0;
    v.push(body(r.center(), &path, |y| top.lerp_to_gamma(fill, ((y - r.top()) / r.height()).clamp(0.0, 1.0))));
    // dải khúc xạ: mép sáng mờ dần vào trong như mép thấu kính dày
    v.push(ring(&path, &[(-h, 0.0), (h, 1.0), ((cr * 0.55).clamp(3.0, 12.0), 0.0)], |d| wa((b0 + b1 * light(d)) * rim)));
    // viền phản quang sắc, rồi đường tối mảnh ngoài cùng để tách khỏi nền
    v.push(ring(&path, &[(-h, 0.0), (h, 1.0), (3.0 * h, 0.0)], |d| wa((e0 + e1 * light(d)) * rim)));
    v.push(ring(&path, &[(-3.0 * h, 0.0), (-h, 1.0), (h, 0.0)], |_| Color32::from_black_alpha((16.0 * rim) as u8)));
    egui::Shape::Vec(v)
}

/// Loại mặt kính nổi: thanh mảnh (trong hơn), bảng lớn (dày hơn, mờ hơn để đọc chữ), menu và ô chú thích (nhỏ, thấy rõ thứ phía sau).
#[derive(Clone, Copy, PartialEq)]
pub enum Kind { Bar, Panel, Menu }
impl Kind { fn cr(self) -> f32 { if self == Kind::Menu { 22.0 } else { 30.0 } } } // menu: lề trong 6 + mục bo 16
/// Chất kính: `lum` = trần độ sáng (nền tối) / sàn độ sáng (nền sáng) để chữ luôn đọc được, kể cả khi chỉnh trong suốt hết mức.
fn mat(r: egui::Rect, cr: f32, kind: Kind) -> kinh::Glass {
    let d = dark(); let i = !d as usize;
    // cùng một chất kính cho thanh, bảng, menu; chỉ khác độ dày mép và bóng theo cỡ
    let (bend, shade) = match kind { Kind::Bar => (16.0f32, [0.38, 0.17]), Kind::Panel => (26.0, [0.5, 0.24]), Kind::Menu => (22.0, [0.45, 0.24]) };
    let t = if d { 0.13 } else { 1.0 };
    // nửa sau của thanh kéo đi dần tới kính "Clear" đo trên iOS 27: mờ ~1,3 điểm, không pha màu, không chặn sáng tối, mép bẻ cong ~0,65 chiều cao.
    // người dùng muốn 100 % là nhìn xuyên hẳn, chỉ còn khúc xạ ở mép; chữ phía sau có thể chen vào chữ nút, muốn dễ đọc thì kéo bớt
    let k = clear() as f32 / 50.0; let q = (k - 1.0).max(0.0); let to = |a: f32, b: f32| a + (b - a) * q;
    let bend = to(bend, bend * 1.6);
    kinh::Glass { clr: q, r, cr, blur: to(5.0 * (1.4 - 0.4 * k.min(1.0)), 1.3), bend: bend.min(r.height() * to(0.4, 0.65)), tint: [t, t, if d { t + 0.015 } else { 1.0 }, cloudy([0.30, 0.28][i])], lum: [to(0.36, 1.0), to(0.78, 0.0)][i], shade: shade[i], dark: d, ..Default::default() }
}
/// Kính vẽ tay cho máy không chạy được kính GPU: không làm mờ được phía sau nên phải gần đặc.
fn liquid_flat(r: egui::Rect, cr: f32, kind: Kind, vis: f32) -> egui::Shape { glass(r, cr, surf((255.0 * cloudy(match kind { Kind::Bar => if dark() { 0.88 } else { 0.84 }, _ => 0.96 }).max(0.8)) as u8).gamma_multiply(vis), vis, true) }
/// Mặt kính không cần hỏi `ctx`: dùng khi đang giữ khoá đồ hoạ của egui (hỏi thêm là treo app).
fn liquid_still(r: egui::Rect, cr: f32, kind: Kind, vis: f32) -> egui::Shape { if kinh::on() { kinh::Glass { vis, ..mat(r, cr, kind) }.shape() } else { liquid_flat(r, cr, kind, vis) } }
/// Mặt kính lỏng của lớp nổi (thanh tab, thanh thao tác, thông báo): hình phía sau mờ đi và cong ở mép; giữ chuột thì loé sáng từ chỗ bấm.
/// Chỉ dùng cho lớp nổi, không đặt lên thẻ nội dung và không chồng kính lên kính.
pub fn liquid(ctx: &egui::Context, r: egui::Rect, cr: f32, kind: Kind, vis: f32) -> egui::Shape {
    if !kinh::on() || kind != Kind::Bar { return liquid_still(r, cr, kind, vis); }
    let pos = ctx.input(|i| i.pointer.latest_pos()).filter(|p| r.contains(*p));
    let to = if pos.is_none() { 0.0 } else if ctx.input(|i| i.pointer.primary_down()) { 1.0 } else { 0.3 };
    let (pos, g) = (pos.unwrap_or(r.center()), ctx.animate_value_with_time(egui::Id::new(("loe", r.left() as i32, r.top() as i32)), to, 0.18));
    kinh::Glass { vis, glow: [pos.x, pos.y, g * if dark() { 0.16 } else { 0.10 }], ..mat(r, cr, kind) }.shape()
}
/// Thanh chỉnh độ trong suốt trong bảng Cài đặt. Trả true khi cần lưu.
pub fn clear_ui(ui: &mut egui::Ui) -> bool {
    let mut v = clear();
    ui.horizontal(|ui| { ui.label(RichText::new("ĐỘ TRONG SUỐT").size(11.5).color(gray(120))); ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| ui.label(RichText::new(format!("{v}%")).size(12.5).color(gray(90)))); });
    let r = ui.scope(|ui| {
        let w = ui.available_width(); let s = ui.style_mut(); s.spacing.slider_width = w; s.spacing.slider_rail_height = 6.0; s.visuals.selection.bg_fill = accent();
        for x in [&mut s.visuals.widgets.inactive, &mut s.visuals.widgets.hovered, &mut s.visuals.widgets.active] { x.bg_fill = Color32::from_rgba_unmultiplied(118, 118, 128, if dark() { 90 } else { 60 }); x.fg_stroke = egui::Stroke::NONE; x.expansion = 0.0; }
        ui.add(egui::Slider::new(&mut v, 0..=100).step_by(5.0).show_value(false).trailing_fill(true).handle_shape(egui::style::HandleShape::Rect { aspect_ratio: 1.45 }))
    }).inner.on_hover_cursor(egui::CursorIcon::PointingHand);
    // núm trắng vẽ đè lên núm của egui (cùng chỗ, cùng cỡ)
    let h = r.rect.height() / 2.5; let k = egui::Rect::from_center_size(egui::pos2(egui::lerp(r.rect.shrink2(egui::vec2(h * 1.45, 0.0)).x_range(), v as f32 / 100.0), r.rect.center().y), egui::vec2(h * 1.45, h) * 2.0);
    ui.painter().add(egui::Shadow { offset: [0, 2], blur: 8, spread: 0, color: Color32::from_black_alpha(50) }.as_shape(k, h)); ui.painter().add(glass(k, h, Color32::WHITE, 0.8, false));
    lens(ui.painter(), r.id.with("lens"), k.left(), k.right(), (k.left(), k.right()), k.top(), k.height(), r.dragged());
    if r.has_focus() { ui.painter().rect_stroke(k.expand(2.0), h + 2.0, egui::Stroke::new(1.5, accent()), egui::StrokeKind::Outside); }
    if v != clear() { set_clear(v); }
    r.drag_stopped() || (r.changed() && !r.dragged())
}
/// Viên chọn đang trượt hoặc đang bị giữ hoá thành giọt thấu kính trong: phồng ra khỏi thanh, phóng to và bẻ cong chữ bên dưới. Vẽ SAU chữ.
pub fn lens(p: &egui::Painter, id: egui::Id, l: f32, rr: f32, to: (f32, f32), top: f32, h: f32, held: bool) {
    if !kinh::on() { return; }
    let moving = (l - to.0).abs() > 2.0 || (rr - to.1).abs() > 2.0;
    let m = p.ctx().animate_bool_with_time(id, moving || held, 0.16);
    if m <= 0.0 { return; }
    let r = egui::Rect::from_min_max(egui::pos2(l, top), egui::pos2(rr, top + h)).expand2(egui::vec2(5.0, 6.0) * ease(m));
    p.add(kinh::Glass { mode: kinh::Mode::Lens, r, cr: r.height() / 2.0, bend: 13.0 * m, tint: [1.0, 1.0, 1.0, if dark() { 0.05 } else { 0.12 } * m], lum: m, shade: 0.2 * m, dark: dark(), ..Default::default() }.shape());
}
fn blob(p: &egui::Painter, c: egui::Pos2, rad: f32, col: Color32) {
    let (mut m, n, k) = (egui::Mesh::default(), 64u32, 14u32);
    m.colored_vertex(c, col.gamma_multiply(0.5));
    // nhiều vòng theo đường chuông: một vòng duy nhất để lộ tâm nhọn và các vệt tia
    for j in 1..=k { let t = j as f32 / k as f32; let a = 0.5 * (1.0 - t * t).powi(2);
        for i in 0..n { let g = i as f32 / n as f32 * std::f32::consts::TAU; m.colored_vertex(c + egui::vec2(g.cos(), g.sin()) * rad * t, col.gamma_multiply(a)); } }
    for i in 0..n { let e = (i + 1) % n; m.add_triangle(0, 1 + i, 1 + e); for j in 0..k - 1 { let (a, b) = (1 + j * n, 1 + (j + 1) * n); m.add_triangle(a + i, b + i, a + e); m.add_triangle(a + e, b + i, b + e); } }
    p.add(m);
}

/// Thẻ nội dung: mặt phẳng đặc, không viền sáng, để lớp kính nổi bên trên tách hẳn ra (nguyên tắc của Apple: không làm kính ở lớp nội dung). Khi đổi tab các thẻ hiện lần lượt (trễ 50 ms/thẻ) bằng lò xo.
pub fn card(ui: &mut egui::Ui, add: impl FnOnce(&mut egui::Ui)) {
    let ctx = ui.ctx().clone();
    let i = ctx.data_mut(|d| { let v = d.get_temp_mut_or(egui::Id::new("card_i"), 0usize); *v += 1; *v - 1 });
    let t0 = ctx.data_mut(|d| d.get_temp::<f64>(egui::Id::new("tab_t"))).unwrap_or(0.0);
    let e = (ctx.input(|x| x.time) - t0) as f32 - i as f32 * 0.05;
    let k = if e < 0.0 { ctx.request_repaint(); 0.0 } else { spring_from(&ctx, egui::Id::new(("cardk", i)).with(t0.to_bits()), 0.0, 1.0) };
    ui.scope(|ui| {
        ui.multiply_opacity(k.clamp(0.0, 1.0));
        ui.add_space((1.0 - k) * 22.0);
        let bg = ui.painter().add(egui::Shape::Noop);
        let r = egui::Frame::new().inner_margin(egui::Margin::symmetric(24, 20)).show(ui, |ui| { ui.set_width(ui.available_width()); add(ui) }).response.rect;
        ui.painter().set(bg, tile(r, 26.0, lc(Color32::from_white_alpha(214), Color32::from_rgba_unmultiplied(30, 30, 34, 226)), lc(Color32::from_black_alpha(9), Color32::from_white_alpha(13))));
    });
    ui.add_space(16.0);
}
pub fn bold() -> egui::FontFamily { egui::FontFamily::Name("bold".into()) }
pub fn h2(ui: &mut egui::Ui, t: &str) { ui.label(RichText::new(t).family(bold()).size(19.0).color(ink())); ui.add_space(6.0); }
pub fn sub(ui: &mut egui::Ui, t: &str) { ui.label(RichText::new(t).color(gray(120))); }
fn cap(t: &str) -> RichText { RichText::new(t).size(13.0).color(gray(105)) }

/// Biểu tượng tròn vẽ tay (font hệ thống vẽ ký hiệu ℹ ✔ nhỏ và lệch): ok, err, warn, add, còn lại là chữ i.
pub fn icon(p: &egui::Painter, c: egui::Pos2, r: f32, kind: &str, bg: Color32, fg: Color32) {
    p.circle_filled(c, r, bg);
    let at = |x: f32, y: f32| c + egui::vec2(x, y) * r;
    let st = egui::Stroke::new(if kind == "x" { 1.8 } else { (r * 0.19).max(1.4) }, fg);
    let line = |v: Vec<egui::Pos2>| { p.add(egui::Shape::line(v, st)); };
    match kind {
        "ok" => line(vec![at(-0.42, 0.04), at(-0.12, 0.36), at(0.46, -0.32)]),
        "err" | "x" => { line(vec![at(-0.33, -0.33), at(0.33, 0.33)]); line(vec![at(-0.33, 0.33), at(0.33, -0.33)]); }
        "add" => { line(vec![at(-0.45, 0.0), at(0.45, 0.0)]); line(vec![at(0.0, -0.45), at(0.0, 0.45)]); }
        "warn" => { line(vec![at(0.0, -0.52), at(0.0, 0.14)]); p.circle_filled(at(0.0, 0.46), st.width * 0.62, fg); }
        _ => { p.circle_filled(at(0.0, -0.44), st.width * 0.62, fg); line(vec![at(0.0, -0.12), at(0.0, 0.52)]); }
    }
}
fn note_box(ui: &mut egui::Ui, kind: &str, lines: &[&str], boxed: bool) {
    let (fg, bg) = match kind {
        "err" => (lc(Color32::from_rgb(0xA0, 0x1C, 0x1C), Color32::from_rgb(0xFF, 0x9A, 0x92)), lc(Color32::from_rgb(0xFD, 0xEA, 0xE9), Color32::from_rgba_unmultiplied(255, 69, 58, 40))),
        "warn" => (lc(Color32::from_rgb(0x7A, 0x4B, 0x00), Color32::from_rgb(0xFF, 0xD0, 0x80)), lc(Color32::from_rgb(0xFF, 0xF4, 0xD9), Color32::from_rgba_unmultiplied(255, 159, 10, 36))),
        "ok" => (lc(Color32::from_rgb(0x0E, 0x63, 0x2C), Color32::from_rgb(0x8E, 0xE6, 0xA4)), lc(Color32::from_rgb(0xE3, 0xF6, 0xE8), Color32::from_rgba_unmultiplied(48, 209, 88, 34))),
        _ => (lc(Color32::from_rgb(0x1D, 0x3F, 0x73), Color32::from_rgb(0x9C, 0xC8, 0xFF)), lc(Color32::from_rgb(0xEA, 0xF2, 0xFE), Color32::from_rgba_unmultiplied(10, 132, 255, 36))),
    };
    let (bg, mg) = if boxed { (bg, egui::Margin::symmetric(13, 10)) } else { (Color32::TRANSPARENT, egui::Margin::symmetric(2, 1)) };
    tile_ui(ui, 14.0, bg, Color32::TRANSPARENT, mg, |ui| {
        ui.set_width(ui.available_width());
        ui.spacing_mut().item_spacing = egui::vec2(9.0, 5.0);
        for t in lines {
            ui.horizontal_top(|ui| {
                let (r, _) = ui.allocate_exact_size(egui::vec2(16.0, 19.0), egui::Sense::hover());
                icon(ui.painter(), r.center() + egui::vec2(0.0, 0.5), 7.5, kind, match kind { "err" => RED, "warn" => ORANGE, "ok" => GREEN, _ => accent() }, Color32::WHITE);
                ui.add(egui::Label::new(RichText::new(*t).size(14.0).color(if boxed { fg } else { gray(60) })).wrap());
            });
        }
    });
    ui.add_space(4.0);
}
pub fn note(ui: &mut egui::Ui, kind: &str, text: &str) { note_box(ui, kind, &[text], true); }
/// Nhiều ghi chú liền nhau: thông tin / đạt là dòng chữ gọn; cảnh báo và lỗi gom vào ô màu cho dễ thấy.
pub fn notes(ui: &mut egui::Ui, n: &[(&str, String)]) {
    for g in n.chunk_by(|a, b| a.0 == b.0) { note_box(ui, g[0].0, &g.iter().map(|x| x.1.as_str()).collect::<Vec<_>>(), matches!(g[0].0, "warn" | "err")); }
}

pub const GAP: f32 = 12.0;
/// Hàng các khối cách đều nhau, căn mép trên, tự xuống dòng khi hết chỗ.
pub fn row<R>(ui: &mut egui::Ui, add: impl FnOnce(&mut egui::Ui) -> R) -> R {
    ui.with_layout(egui::Layout::left_to_right(egui::Align::TOP).with_main_wrap(true), |ui| { ui.spacing_mut().item_spacing = egui::vec2(GAP, GAP); add(ui) }).inner
}
/// Chiều rộng mỗi khối khi chia đều `n` khối trên một hàng, mỗi khối không hẹp hơn `min`.
pub fn col_w(ui: &egui::Ui, n: usize, min: f32) -> f32 {
    let a = ui.available_width();
    let per = (((a + GAP) / (min + GAP)) as usize).clamp(1, n.max(1));
    ((a - GAP * (per - 1) as f32) / per as f32).floor()
}
/// Chữ một dòng, dài quá thì cắt bằng dấu …
pub fn one_line(ui: &egui::Ui, t: &str, font: egui::FontId, col: Color32, w: f32) -> std::sync::Arc<egui::Galley> {
    ui.fonts_mut(|f| { let mut j = egui::text::LayoutJob::simple_singleline(t.to_string(), font, col); j.wrap.max_width = w; j.wrap.max_rows = 1; j.wrap.break_anywhere = true; f.layout_job(j) })
}

/// Rút gọn giữa tên tệp cho vừa `w` ("RM3-78…SS01-AI-AV.NC"): phần đuôi mới cho biết tệp của máy nào.
fn mid(ui: &egui::Ui, t: &str, font: &egui::FontId, w: f32) -> String {
    let c: Vec<char> = t.chars().collect();
    (0..c.len()).map(|cut| { if cut == 0 { return t.to_string(); } let keep = c.len() - cut; let head = keep / 3; c[..head].iter().chain(&['…']).chain(&c[c.len() - (keep - head)..]).collect() })
        .find(|s: &String| ui.fonts_mut(|f| f.layout_no_wrap(s.clone(), font.clone(), ink()).size().x) <= w).unwrap_or_default()
}
/// Nút phụ nhỏ trong dòng danh sách.
pub fn small(ui: &mut egui::Ui, t: &str) -> egui::Response {
    ui.scope(|ui| { ui.spacing_mut().interact_size.y = 28.0; ui.spacing_mut().button_padding = egui::vec2(10.0, 3.0); nut(ui, true, None, egui::Button::new(RichText::new(t).size(13.0))) }).inner
}
/// Ô tick to dễ bấm, tô màu chủ đề khi chọn.
pub fn check(ui: &mut egui::Ui, on: &mut bool, t: &str) -> egui::Response {
    ui.scope(|ui| {
        let s = ui.spacing_mut(); s.icon_width = 20.0; s.icon_width_inner = 11.0; s.icon_spacing = if t.is_empty() { 0.0 } else { 8.0 };
        let (sel, w) = (*on, &mut ui.visuals_mut().widgets);
        for x in [&mut w.inactive, &mut w.hovered, &mut w.active] { x.corner_radius = 6.0.into(); if sel { x.bg_fill = accent(); x.fg_stroke = egui::Stroke::new(2.0, Color32::WHITE); } }
        ui.checkbox(on, RichText::new(t).color(ink()))
    }).inner
}

/// Một tệp kết quả: `k` = máy (mỗi máy một cột), `view` = xem trước được.
pub struct OutRow<'a> { pub k: &'a str, pub name: &'a str, pub info: &'a str, pub view: bool }
/// Danh sách tệp kết quả: mỗi máy một cột, mỗi tệp một dòng có nhãn loại, tên, thông tin, nút Xem / Tải. Trả (vị trí, true = tải).
pub fn files(ui: &mut egui::Ui, v: &[OutRow]) -> Option<(usize, bool)> {
    let mut ks: Vec<&str> = vec![]; for x in v { if !ks.contains(&x.k) { ks.push(x.k); } }
    let w = col_w(ui, 3, 300.0);
    let mut act = None;
    row(ui, |ui| for k in ks {
        let n = v.iter().filter(|x| x.k == k).count() as f32;
        ui.allocate_ui_with_layout(egui::vec2(w, n * 54.0 - 6.0), egui::Layout::top_down(egui::Align::Min), |ui| {
            ui.spacing_mut().item_spacing.y = 6.0;
            for (i, x) in v.iter().enumerate().filter(|(_, x)| x.k == k) { if let Some(d) = out_line(ui, w, x) { act = Some((i, d)); } }
        });
    });
    act
}
fn out_line(ui: &mut egui::Ui, w: f32, x: &OutRow) -> Option<bool> {
    let (r, resp) = ui.allocate_exact_size(egui::vec2(w, 48.0), egui::Sense::hover());
    let h = ui.ctx().animate_bool_with_time(resp.id, resp.contains_pointer(), 0.15);
    let ext = x.name.rsplit('.').next().unwrap_or("").to_uppercase();
    let c = match ext.as_str() { "NC" => Color32::from_rgb(0x0A, 0x84, 0xFF), "PF" => Color32::from_rgb(0xA4, 0x5C, 0xE8), "PD" => Color32::from_rgb(0xE8, 0x8A, 0x10), "CSV" => Color32::from_rgb(0x28, 0xA7, 0x4C), _ => Color32::from_rgb(0x18, 0x9C, 0xB4) };
    let p = ui.painter();
    p.add(tile(r, 14.0, lc(Color32::from_white_alpha(150), Color32::from_white_alpha(9)).lerp_to_gamma(lc(Color32::WHITE, Color32::from_white_alpha(20)), h), Color32::from_rgba_unmultiplied(118, 118, 128, 40)));
    let b = egui::Rect::from_min_size(r.min + egui::vec2(6.0, 6.0), egui::vec2(40.0, 36.0)); // cách mép 6 → bo 14 − 6 = 8, đồng tâm với ô
    p.add(tile(b, 8.0, c.gamma_multiply(0.17), Color32::TRANSPARENT));
    p.text(b.center(), egui::Align2::CENTER_CENTER, &ext, egui::FontId::new(11.0, bold()), lc(c.lerp_to_gamma(Color32::BLACK, 0.2), c.lerp_to_gamma(Color32::WHITE, 0.45)));
    let bw = if x.view { 108.0 } else { 56.0 };
    let (tx, tw) = (b.right() + 10.0, r.right() - b.right() - 10.0 - bw - 8.0);
    let f = egui::FontId::new(13.5, bold()); let name = mid(ui, x.name, &f, tw); let cut = name != x.name;
    ui.painter().text(egui::pos2(tx, r.top() + 7.0), egui::Align2::LEFT_TOP, name, f, ink());
    ui.painter().galley(egui::pos2(tx, r.top() + 26.0), one_line(ui, x.info, egui::FontId::proportional(12.0), gray(115), tw), gray(115));
    if cut { resp.on_hover_text(x.name); }
    let mut c = ui.new_child(egui::UiBuilder::new().max_rect(egui::Rect::from_min_max(egui::pos2(r.right() - bw, r.top()), egui::pos2(r.right() - 8.0, r.bottom()))).layout(egui::Layout::right_to_left(egui::Align::Center)));
    c.spacing_mut().item_spacing.x = 5.0;
    let mut act = None;
    if small(&mut c, "Tải").on_hover_text(format!("Tải {}", x.name)).clicked() { act = Some(true); }
    if x.view && small(&mut c, "Xem").on_hover_text(format!("Xem {}", x.name)).clicked() { act = Some(false); }
    act
}

/// Ô chọn tệp dạng thẻ lớn bấm được: `hint` khi trống, viền xanh lá + tên tệp khi đã chọn; nổi nhẹ khi rê chuột. Trả true khi bấm.
pub fn file_row(ui: &mut egui::Ui, w: f32, label: &str, hint: &str, cur: Option<&str>) -> bool {
    let (rect, resp) = ui.allocate_exact_size(egui::vec2(w, 64.0), egui::Sense::click());
    let h = ui.ctx().animate_bool_with_time(resp.id, resp.hovered(), 0.15);
    let done = cur.is_some();
    resp.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, true, label));
    let r = rect.translate(egui::vec2(0.0, -2.0 * h));
    let p = ui.painter();
    let (fill, stroke) = if done { (lc(Color32::from_rgb(0xEC, 0xF8, 0xEF), Color32::from_rgba_unmultiplied(48, 209, 88, 30)), lc(Color32::from_rgb(0x9E, 0xD9, 0xAE), Color32::from_rgb(0x2E, 0x7D, 0x46))) } else { (surf(200), lc(Color32::from_rgb(0xC9, 0xC9, 0xD1), Color32::from_rgb(0x4A, 0x4A, 0x52)).lerp_to_gamma(accent(), h)) };
    if h > 0.0 { p.add(tile(r.translate(egui::vec2(0.0, 3.0)), 16.0, Color32::from_black_alpha((16.0 * h) as u8), Color32::TRANSPARENT)); }
    p.add(tile(r, 16.0, fill, stroke));
    let c = egui::pos2(r.left() + 29.0, r.center().y);
    if done { icon(p, c, 14.0, "ok", GREEN, Color32::WHITE); } else { icon(p, c, 14.0, "add", accent().gamma_multiply(0.16), accent()); }
    let x = r.left() + 54.0; let tw = r.right() - x - 10.0;
    ui.painter().galley(egui::pos2(x, r.top() + 12.0), one_line(ui, label, egui::FontId::proportional(13.0), gray(95), tw), gray(95));
    let col = if done { ink() } else { accent() };
    let f = egui::FontId::proportional(14.5); let t = mid(ui, cur.unwrap_or(hint), &f, tw);
    ui.painter().text(egui::pos2(x, r.top() + 31.0), egui::Align2::LEFT_TOP, t, f, col);
    let resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand);
    if let Some(n) = cur { resp.clone().on_hover_text(n); }
    resp.clicked()
}
/// Ô nhập có nhãn trên; ô luôn rộng ít nhất bằng nhãn để cột thẳng hàng.
pub fn field(ui: &mut egui::Ui, label: &str, v: &mut String, w: f32) -> egui::Response {
    ui.vertical(|ui| {
        ui.visuals_mut().widgets.active.expansion = 0.0; // ô đang gõ không co lại như nút bị bấm
        let l = ui.label(cap(label));
        ui.add_sized([w.max(l.rect.width()), 32.0], egui::TextEdit::singleline(v).margin(egui::vec2(8.0, 6.0))).labelled_by(l.id)
    }).inner
}
/// Nhóm ô liên quan: tiêu đề nhỏ + nền xám nhạt bo tròn, các ô xếp ngang. `w` là chiều rộng cả nhóm (biết trước thì hàng mới tự xuống dòng đúng).
pub fn group(ui: &mut egui::Ui, w: f32, title: &str, add: impl FnOnce(&mut egui::Ui)) {
    ui.allocate_ui_with_layout(egui::vec2(w, 104.0), egui::Layout::top_down(egui::Align::Min), |ui| {
        tile_ui(ui, 16.0, soft(), Color32::TRANSPARENT, egui::Margin::symmetric(12, 10), |ui| {
            ui.set_width(w - 24.0);
            ui.label(RichText::new(title).size(13.0).family(bold()).color(gray(58)));
            ui.add_space(2.0);
            ui.horizontal(|ui| { ui.spacing_mut().item_spacing.x = 8.0; add(ui) });
        });
    });
}
/// Nhãn nhỏ phía trên một nhóm điều khiển.
pub fn caption(ui: &mut egui::Ui, t: &str) -> egui::Response { ui.label(cap(t)) }
/// Nhãn trạng thái nhỏ hình viên thuốc (Xong / Lỗi / ĐẠT). Tự vẽ: Frame trong hàng căn giữa bị kéo giãn thành cục tròn.
pub fn chip(ui: &mut egui::Ui, text: &str, col: Color32) {
    let fg = lc(col.lerp_to_gamma(Color32::BLACK, 0.22), col.lerp_to_gamma(Color32::WHITE, 0.45));
    let g = ui.fonts_mut(|f| f.layout_no_wrap(text.to_string(), egui::FontId::new(12.5, bold()), fg));
    let (r, resp) = ui.allocate_exact_size(egui::vec2(g.size().x + 20.0, 24.0), egui::Sense::hover());
    resp.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Label, true, text));
    ui.painter().rect_filled(r, 12.0, col.gamma_multiply(0.16));
    ui.painter().galley(r.center() - g.size() / 2.0, g, fg);
}
/// Thanh tiến độ bo tròn, chạy mượt tới giá trị đích.
pub fn progress(ui: &mut egui::Ui, id: impl std::hash::Hash + std::fmt::Debug, v: f32, text: &str) {
    let a = ui.ctx().animate_value_with_time(egui::Id::new(id), v.clamp(0.0, 1.0), 0.25);
    ui.add(egui::ProgressBar::new(a).desired_height(8.0).corner_radius(4.0).fill(accent()));
    if !text.is_empty() { ui.label(RichText::new(text).size(12.5).color(gray(110))); }
}

/// Bề rộng cột vừa chữ dài nhất (không quá `max`).
pub fn fit<S: AsRef<str>>(ui: &egui::Ui, head: &str, it: impl Iterator<Item = S>, max: f32) -> f32 {
    let w = |s: &str, f: egui::FontId| ui.fonts_mut(|x| x.layout_no_wrap(s.into(), f, Color32::BLACK).size().x);
    let t = it.max_by_key(|s| s.as_ref().chars().count()).map_or(0.0, |s| w(s.as_ref(), egui::TextStyle::Body.resolve(ui.style())) * 1.1 + 4.0); // nhiều chữ nhất chưa chắc rộng nhất: dư 10%
    t.max(w(head, egui::FontId::new(13.0, bold())) + 4.0).min(max)
}
/// Bảng dài: chỉ dựng những dòng đang nhìn thấy, nên 500 hay 50.000 dòng đều nhẹ như nhau. Chữ dài hơn cột thì cắt, rê chuột xem đủ.
pub fn table(ui: &mut egui::Ui, id: &str, cols: &[(&str, f32)], n: usize, mut cell: impl FnMut(&mut egui::Ui, usize, usize)) {
    const RH: f32 = 40.0; const HH: f32 = 32.0; const GAP: f32 = 18.0;
    let total = cols.iter().map(|c| c.1 + GAP).sum::<f32>();
    let (r, _) = ui.allocate_exact_size(egui::vec2(total, HH + RH * n as f32), egui::Sense::hover());
    let o = |ui: &mut egui::Ui, y: f32, h: f32, row: usize, add: &mut dyn FnMut(&mut egui::Ui, usize)| {
        let mut x = r.left() + 8.0;
        for (c, (_, w)) in cols.iter().enumerate() {
            let mut u = ui.new_child(egui::UiBuilder::new().scope_id(egui::Id::new((id, row, c))).max_rect(egui::Rect::from_min_size(egui::pos2(x, y), egui::vec2(*w, h))).layout(egui::Layout::left_to_right(egui::Align::Center)));
            u.style_mut().wrap_mode = Some(egui::TextWrapMode::Truncate); add(&mut u, c); x += w + GAP;
        }
    };
    o(ui, r.top(), HH, usize::MAX, &mut |ui, c| { ui.label(RichText::new(cols[c].0).family(bold()).size(13.0)); });
    let (top, clip) = (r.top() + HH, ui.clip_rect()); // thêm vài dòng hai đầu để phím Tab nhảy được sang ô kế
    let (a, b) = (((clip.top() - top) / RH - 3.0).max(0.0) as usize, (((clip.bottom() - top) / RH + 4.0).max(0.0) as usize).min(n));
    for i in a..b {
        let y = top + RH * i as f32;
        if i % 2 == 0 { ui.painter().rect_filled(egui::Rect::from_min_size(egui::pos2(r.left(), y), egui::vec2(total, RH)), 11.0, Color32::from_rgba_unmultiplied(118, 118, 128, 20)); }
        o(ui, y, RH, i, &mut |ui, c| cell(ui, i, c));
    }
}

/// Cửa sổ xem trước văn bản (tối đa 400 dòng đầu).
pub struct Preview { pub title: String, pub text: String }
pub fn preview_ui(ctx: &egui::Context, p: &mut Option<Preview>) {
    let Some(pv) = p else { return };
    let sc = ctx.content_rect();
    let w = (sc.width() - 120.0).min(980.0);
    let (x, out) = panel(ctx, "xem", None, 80.0, |a| a.anchor(egui::Align2::CENTER_CENTER, [0.0, 0.0]).default_width(w), 18, |ui| {
        ui.set_width(w - 36.0);
        ui.set_max_height((sc.height() - 130.0).min(760.0)); // cao theo nội dung: Area mặc định chỉ 400 và còn nhớ cỡ của tệp xem lần trước
        let (r, _) = ui.allocate_exact_size(egui::vec2(w - 36.0, 26.0), egui::Sense::hover());
        let g = one_line(ui, &pv.title, egui::FontId::new(16.5, bold()), ink(), r.width() - 50.0);
        ui.painter().galley(egui::pos2(r.left() + 4.0, r.center().y - g.size().y / 2.0 - 1.0), g, ink());
        let x = close_x(ui, egui::pos2(r.right() - 12.0, r.top() + 12.0)); // cách hai mép 30 = bán kính góc bảng: nút tròn đồng tâm với góc
        ui.add_space(6.0);
        egui::ScrollArea::both().id_salt(&pv.title).auto_shrink([false, true]).show(ui, |ui| {
            let mut s: String = pv.text.lines().take(400).collect::<Vec<_>>().join("\n");
            if pv.text.lines().count() > 400 { s.push_str("\n… (chỉ hiện 400 dòng đầu)"); }
            ui.add(egui::TextEdit::multiline(&mut s).code_editor().desired_width(f32::INFINITY).interactive(true));
        });
        x
    });
    if x || out { *p = None; }
}

/// Segmented control kiểu iOS cho vài lựa chọn: viên trắng trượt mượt sang lựa chọn mới. Trả true khi đổi.
pub fn seg<T: PartialEq + Clone>(ui: &mut egui::Ui, id: &str, val: &mut T, opts: &[(T, &str)]) -> bool {
    let font = egui::FontId::proportional(14.0);
    let ws: Vec<f32> = opts.iter().map(|(_, n)| ui.fonts_mut(|f| f.layout_no_wrap(n.to_string(), font.clone(), Color32::BLACK).size().x) + 26.0).collect();
    let (rect, _) = ui.allocate_exact_size(egui::vec2(ws.iter().sum::<f32>() + 6.0, 32.0), egui::Sense::hover());
    let sel = opts.iter().position(|(v, _)| v == val).unwrap_or(0);
    let x_of = |i: usize| rect.left() + 3.0 + ws[..i].iter().sum::<f32>();
    let (l, r) = liquid_span(ui.ctx(), egui::Id::new((id, "pill")), rect.left(), x_of(sel), x_of(sel) + ws[sel]);
    let p = ui.painter();
    p.add(tile(rect, 16.0, btn_fill(0.5), Color32::TRANSPARENT));
    paint_pill(p, l, r, ws[sel], rect.top() + 3.0, rect.height() - 6.0);
    let mut held = false;
    let mut ch = false;
    for (i, (v, n)) in opts.iter().enumerate() {
        let r = egui::Rect::from_min_size(egui::pos2(x_of(i), rect.top()), egui::vec2(ws[i], rect.height()));
        let resp = ui.interact(r, egui::Id::new((id, i)), egui::Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand);
        resp.widget_info(|| egui::WidgetInfo::selected(egui::Role::RadioButton, true, i == sel, n));
        ui.painter().text(r.center(), egui::Align2::CENTER_CENTER, *n, font.clone(), if i == sel { gray(15) } else { gray(90) });
        held |= i == sel && resp.is_pointer_button_down_on();
        if resp.clicked() && i != sel { *val = v.clone(); ch = true; }
    }
    lens(ui.painter(), egui::Id::new((id, "lens")), l, r, (x_of(sel), x_of(sel) + ws[sel]), rect.top() + 3.0, rect.height() - 6.0, held);
    ch
}
/// Vòng tròn số thứ tự bước (xanh dương; xanh lá có dấu ✔ khi xong).
pub fn badge(ui: &mut egui::Ui, n: usize, done: bool) {
    let (r, _) = ui.allocate_exact_size(egui::vec2(34.0, 34.0), egui::Sense::hover());
    let k = ui.ctx().animate_bool_with_time(egui::Id::new(("badge", n)), done, 0.3);
    if done { icon(ui.painter(), r.center(), 16.0, "ok", accent().lerp_to_gamma(GREEN, k), Color32::WHITE); return; }
    ui.painter().circle_filled(r.center(), 16.0, accent());
    ui.painter().text(r.center(), egui::Align2::CENTER_CENTER, n.to_string(), egui::FontId::new(15.0, bold()), Color32::WHITE);
}

// ---------- riêng của app lồng tiếng; phần trên chép từ app 1, chỉ khác `caption` trả Response ----------
/// Ghi chú có một nút bên phải; trả true khi bấm nút.
pub fn note_btn(ui: &mut egui::Ui, kind: &str, text: &str, b: &str) -> bool {
    ui.allocate_ui_with_layout(egui::vec2(ui.available_width(), 40.0), egui::Layout::right_to_left(egui::Align::Center), |ui| {
        let c = tinted(ui, b).clicked(); ui.allocate_ui_with_layout(egui::vec2(ui.available_width(), 40.0), egui::Layout::top_down(egui::Align::Min), |ui| note(ui, kind, text)); c
    }).inner
}
/// Đặt tên cho ô không có nhãn chữ đi kèm (trình đọc màn hình).
pub fn name(r: egui::Response, t: &str) -> egui::Response { r.ctx.accesskit_node_builder(r.id, |n| n.set_label(t)); r }
/// Thanh thao tác kính nổi ở đáy: trạng thái bên trái, các nút (`add`, xếp từ phải sang) bên phải.
pub fn dock(ctx: &egui::Context, kind: &str, text: &str, add: impl FnOnce(&mut egui::Ui)) {
    let sc = ctx.content_rect(); let w = (sc.width() - 44.0).min(860.0); let h = 58.0;
    let r = egui::Rect::from_min_size(egui::pos2(sc.center().x - w / 2.0, sc.bottom() - h - 16.0), egui::vec2(w, h));
    egui::Area::new(egui::Id::new("dock")).order(egui::Order::Middle).fixed_pos(r.min).constrain(false).show(ctx, |ui| {
        ui.painter().add(liquid(ctx, r, h / 2.0, Kind::Bar, 1.0)); ui.allocate_rect(r, egui::Sense::click());
        let mut b = ui.new_child(egui::UiBuilder::new().max_rect(r.shrink2(egui::vec2(12.0, 8.0))).layout(egui::Layout::right_to_left(egui::Align::Center)));
        add(&mut b);
        let left = b.min_rect().left(); let c = egui::pos2(r.left() + 30.0, r.center().y);
        let bg = match kind { "ok" => GREEN, "err" => RED, "warn" => ORANGE, _ => accent() }; icon(ui.painter(), c, 10.5, kind, bg, Color32::WHITE);
        let g = one_line(ui, text, egui::FontId::new(14.5, bold()), ink(), (left - c.x - 34.0).max(40.0));
        ui.painter().galley(egui::pos2(c.x + 20.0, c.y - g.size().y / 2.0), g, ink());
    });
}
