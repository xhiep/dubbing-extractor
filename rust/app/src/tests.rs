//! Chụp ảnh từng màn hình không cần cửa sổ, và kiểm tra luồng sự kiện từ bộ xử lý.
use super::*;
use serde_json::json;
use std::time::Duration;
use egui_kittest::{kittest::Queryable, Harness};

fn root() -> PathBuf { find_root() }
fn harness(size: [f32; 2]) -> Harness<'static, App> {
    let mut h = Harness::builder().with_size(size).with_max_steps(600).wgpu().build_eframe(|cc| { setup_fonts(&cc.egui_ctx); let mut a = App::new(root(), &cc.egui_ctx); a.cfg.set("source_input", "https://www.youtube.com/watch?v=vi-du"); a });
    for _ in 0..40 { h.step(); } h
}
fn shot(h: &mut Harness<'static, App>, name: &str) {
    let Ok(dir) = std::env::var("SHOTS") else { return }; for _ in 0..60 { h.step(); std::thread::sleep(Duration::from_millis(8)); }
    h.render().unwrap().save(Path::new(&dir).join(format!("{name}.png"))).unwrap();
}

#[test]
fn doc_dong_nhat_ky() {
    assert_eq!(read_line("  BƯỚC 4: CHE PHỤ ĐỀ GỐC"), (Some(4), None)); assert_eq!(read_line("  Render: 12.5% còn 3 phút"), (None, Some(12.5)));
    assert_eq!(read_line("-> tải…: 7% xong"), (None, Some(7.0))); assert_eq!(read_line("tiếng%"), (None, None)); assert_eq!(read_line("bình thường"), (None, None));
    assert_eq!(nice_name("f30_ten_phim_20261223_1329"), "f30 ten phim  ·  23/12/2026 13:29"); assert_eq!(nice_name("phim"), "phim");
}

#[test]
fn cac_man_hinh() {
    for (mode, m) in [(1, "sang"), (2, "toi")] {
        let mut h = harness([1280.0, 860.0]); ui::set_mode(mode); shot(&mut h, &format!("{m}-1-lam-phim")); h.get_by_label("Chỉnh chi tiết").click(); h.step(); h.step();
        for (tab, n) in [("Phim của tôi", "2-phim"), ("Nhật ký", "3-nhat-ky")] { h.get_by_role_and_label(egui::accesskit::Role::Tab, tab).click(); shot(&mut h, &format!("{m}-{n}")); }
        h.get_by_role_and_label(egui::accesskit::Role::Button, "Cài đặt").click(); for v in [0, 100, 50] { ui::set_clear(v); shot(&mut h, &format!("{m}-4-cai-dat-{v}")); }
        h.state_mut().settings = false;
        if let Some(d) = h.state().films.iter().find(|j| j.dir.join(jobs::TIMELINE).exists()).map(|j| j.dir.clone()) { h.state_mut().open_film(&d); assert!(h.state().film.is_some()); h.step(); let c = h.ctx.clone(); h.state_mut().film.as_mut().unwrap().at(1_240_000, 0.09, &c); std::thread::sleep(Duration::from_millis(3000)); shot(&mut h, &format!("{m}-5-bien-tap")); assert!(h.state().film.as_ref().unwrap().clean()); } // chỉ xem thì không được tự sửa phim
        assert!(h.state().cfg.v.iter().all(|(k, v)| k == "source_input" || h.state().saved.get(k) == Some(v))); // cũng không tự sửa thiết lập
    }
}

#[test]
fn su_kien_dich_xong_mo_bang_xem_lai() {
    let mut h = harness([1280.0, 860.0]); let d = std::env::temp_dir().join(format!("dubrv{}", std::process::id())); std::fs::create_dir_all(&d).unwrap();
    let segs: Vec<Value> = (0..1500).map(|i| json!({"start": i as f64, "end": i as f64 + 0.9, "text": format!("Câu dịch số {i}."), "timing_source": if i % 7 == 0 { "ratio_fallback" } else { "" }})).collect();
    std::fs::write(d.join(jobs::CHECKPOINT), json!({"current_step": 3, "segs": [{"start": 0.0, "end": 0.9, "text": "你好"}], "segs_vi": segs, "source_input": "x"}).to_string()).unwrap();
    h.state_mut().on_run(&json!({"ev": "done", "dir": d})); let t = Instant::now(); for _ in 0..30 { h.step(); } println!("30 khung, 1500 câu: {:?}", t.elapsed());
    assert_eq!(h.state().flow.review.as_ref().unwrap().rows.len(), 1500); shot(&mut h, "xem-lai-ban-dich"); let _ = h.get_by_label("Tạo giọng");
    std::fs::remove_dir_all(&d).unwrap();
}

#[test]
fn o_chon_do_trong_va_thong_bao() {
    use egui::accesskit::Role; let mut h = harness([1280.0, 860.0]); h.state_mut().cfg.set("whisper_model", "base"); h.state_mut().cfg.set("subtitle_source", "both"); h.step();
    // ô chọn nở thành menu; chọn mục thì đổi thiết lập và menu thu về
    h.get_by_role_and_label(Role::ComboBox, "Độ kỹ khi nghe").click(); for _ in 0..60 { h.step(); } shot(&mut h, "o-chon");
    h.get_by_role_and_label(Role::MenuItemRadio, "Vừa").click(); for _ in 0..90 { h.step(); }
    assert_eq!(h.state().cfg.s("whisper_model"), "small"); assert!(h.query_by_role_and_label(Role::MenuItemRadio, "Vừa").is_none());
    // trùng nhau chỉ hiện một; đóng được bằng ✕
    for _ in 0..3 { h.state_mut().toast_err("Dán link trước."); } for _ in 0..60 { h.step(); } assert_eq!(h.state().toasts.len(), 1); shot(&mut h, "thong-bao");
    h.get_by_role_and_label(Role::Button, "✕").click(); for _ in 0..5 { h.step(); } assert!(h.state().toasts.is_empty());
}

/// Phim mẫu 8 giây: 3 câu, mỗi câu 1 giây tiếng.
fn film(root: &Path, d: &Path) {
    std::fs::create_dir_all(d.join("dub_segments")).unwrap(); let ff = |a: &[&str], out: PathBuf| assert!(std::process::Command::new(root.join("bin/ffmpeg/ffmpeg.exe")).args(["-v", "error", "-y"]).args(a).arg(out).status().unwrap().success());
    ff(&["-f", "lavfi", "-i", "testsrc=s=320x180:d=8:r=30", "-pix_fmt", "yuv420p"], d.join("v.mp4")); ff(&["-f", "lavfi", "-i", "sine=d=8"], d.join("audio_giong_noi.wav")); ff(&["-f", "lavfi", "-i", "sine=f=200:d=8"], d.join("audio_nhac_nen.wav")); ff(&["-f", "lavfi", "-i", "sine=d=1"], d.join("dub_segments/a.wav"));
    let c: Vec<Value> = [1000, 3000, 5000].iter().enumerate().map(|(i, s)| json!({"id": i + 1, "raw_audio": "a.wav", "start_ms": s, "raw_duration_ms": 1000, "speed": 1.0, "volume": 1.0, "target": {"start_ms": s, "end_ms": s + 1000}, "text": format!("Câu {}", i + 1)})).collect();
    std::fs::write(d.join(jobs::TIMELINE), json!({"version": 2, "video": "v.mp4", "tracks": [{"id": "A2", "type": "dub", "clips": c}]}).to_string()).unwrap();
}

#[test]
fn keo_tha_tren_dong_thoi_gian() {
    use egui::{pos2, Event, Modifiers, PointerButton};
    let d = std::env::temp_dir().join(format!("dubtl{}", std::process::id())); let mut h = harness([1280.0, 1000.0]); let r = h.state().root.clone(); film(&r, &d); h.state_mut().open_film(&d); h.step(); h.state_mut().film.as_mut().unwrap().view_all();
    std::thread::sleep(Duration::from_millis(800)); for _ in 0..30 { h.step(); }
    let tl = h.get_by_label("Dòng thời gian").rect(); let y = tl.top() + 24.0 + 32.0 + 5.0 + 50.0; let x = |ms: f32| tl.left() + ms * 0.2;
    let drag = |h: &mut Harness<'static, App>, a: egui::Pos2, b: egui::Pos2, m: Modifiers| {
        h.event(Event::ModifiersChanged(m)); h.event(Event::PointerMoved(a)); h.step(); h.event(Event::PointerButton { pos: a, button: PointerButton::Primary, pressed: true, modifiers: m }); h.step();
        for k in 1..=6 { h.event(Event::PointerMoved(a + (b - a) * k as f32 / 6.0)); h.step(); } h.event(Event::PointerButton { pos: b, button: PointerButton::Primary, pressed: false, modifiers: m }); h.step(); h.event(Event::ModifiersChanged(Modifiers::NONE)); h.step();
    };
    let c = |h: &Harness<'static, App>, i: usize| h.state().film.as_ref().unwrap().p.dub().clips[i].clone();
    let undo = |h: &mut Harness<'static, App>| { h.key_press_modifiers(Modifiers::CTRL, egui::Key::Z); h.step(); };
    // kéo thân câu 2 sang phải 0,6 giây; hoàn tác một lần là về chỗ cũ
    drag(&mut h, pos2(x(3300.0), y), pos2(x(3900.0), y), Modifiers::NONE); assert!((c(&h, 1).start_ms - 3600).abs() < 60, "{:?}", c(&h, 1)); undo(&mut h); assert_eq!(c(&h, 1).start_ms, 3000);
    // kéo mép phải vào trong: cắt đuôi, tốc độ giữ nguyên
    drag(&mut h, pos2(x(3995.0), y), pos2(x(3500.0), y), Modifiers::NONE); assert!((c(&h, 1).trim_out_ms - 500).abs() < 60 && c(&h, 1).speed == 1.0, "{:?}", c(&h, 1)); undo(&mut h);
    // Alt + kéo mép phải: đọc nhanh hơn, không cắt
    drag(&mut h, pos2(x(3995.0), y), pos2(x(3500.0), y), Modifiers::ALT); assert!((c(&h, 1).speed - 2.0).abs() < 0.3 && c(&h, 1).trim_out_ms == 0, "{:?}", c(&h, 1)); undo(&mut h);
    // kéo đường âm lượng của câu đang chọn lên
    let v = tl.top() + 61.0 + 60.0 - (1f32 / 3.0).sqrt() * 58.0; drag(&mut h, pos2(x(3500.0), v), pos2(x(3500.0), v - 14.0), Modifiers::NONE); assert!(c(&h, 1).volume > 1.5 && c(&h, 1).start_ms == 3000, "{:?}", c(&h, 1)); undo(&mut h); assert_eq!(c(&h, 1).volume, 1.0);
    // quét chọn câu 1 và 2 rồi kéo cả hai, câu 3 đứng yên
    drag(&mut h, pos2(x(300.0), y), pos2(x(3500.0), y - 10.0), Modifiers::NONE); assert_eq!(h.state().film.as_ref().unwrap().picked(), 2);
    drag(&mut h, pos2(x(1300.0), y), pos2(x(1700.0), y), Modifiers::NONE); assert!((c(&h, 0).start_ms - 1400).abs() < 60 && c(&h, 1).start_ms - c(&h, 0).start_ms == 2000 && c(&h, 2).start_ms == 5000);
    h.event(Event::PointerMoved(pos2(x(1700.0), y))); shot(&mut h, "keo-tha"); h.key_press(egui::Key::Delete); h.step(); assert_eq!(h.state().film.as_ref().unwrap().p.dub().clips.len(), 1); undo(&mut h); assert_eq!(h.state().film.as_ref().unwrap().p.dub().clips.len(), 3);
    // menu chuột phải: tắt tiếng câu 2 (câu đang chọn đổi theo chỗ bấm)
    let at = pos2(x(3700.0), y); h.event(Event::PointerMoved(at)); h.step(); for pressed in [true, false] { h.event(Event::PointerButton { pos: at, button: PointerButton::Secondary, pressed, modifiers: Modifiers::NONE }); h.step(); }
    for _ in 0..60 { h.step(); } shot(&mut h, "menu-phai"); let n = h.state().film.as_ref().unwrap().p.dub().clips.iter().filter(|c| c.mute).count();
    h.get_by_role_and_label(egui::accesskit::Role::MenuItemRadio, "Tắt hoặc bật tiếng").click(); for _ in 0..60 { h.step(); } assert!(h.state().film.as_ref().unwrap().p.dub().clips.iter().filter(|c| c.mute).count() > n);
    std::thread::sleep(Duration::from_millis(1100)); h.step(); h.step();
    let saved = dub_core::model::Project::load(&d.join(jobs::TIMELINE)).unwrap(); assert_eq!(saved.dub().clips, h.state().film.as_ref().unwrap().p.dub().clips); // tự lưu
    h.state_mut().film = None; std::fs::remove_dir_all(&d).unwrap();
}
