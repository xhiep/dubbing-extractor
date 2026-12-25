//! Dùng bộ xử lý bằng dòng lệnh, chạy từ thư mục dự án: dub-engine <lệnh> ...
use crate::{check, find, flow, proc::*, thumb, yt};
use dub_core::model::Project;
use std::path::{Path, PathBuf};

const HELP: &str = "dub-engine <lệnh>:
  kiem-tra <thư mục phim>          khớp hình – sub – giọng (qa_sync.txt)
  do-tieng <thư mục phim | tệp>    tiếng Trung lọt trong bản xuất
  sua-tre <thư mục phim>           AI rút gọn câu đọc không kịp rồi lồng lại
  tang-toc <thư mục phim> [1.55]   tăng tốc câu đang đẩy câu sau trễ
  muc-tron <thư mục phim>          nhạc ngang giọng lồng, giọng gốc -24 dB
  yt <lệnh>                        kênh YouTube (gõ yt để xem)
  tim [từ khoá]...                 tìm phim dài trên Bilibili
  tin <BV>...                      thông tin từng phim
  anh-bia <nền> <ra.jpg> <dòng 1> <dòng 2> [#màu quầng]   {chữ} là phần nhấn đỏ";

fn film(d: &str) -> R<PathBuf> { let p = PathBuf::from(d); if p.join(check::TIMELINE).is_file() { Ok(p) } else { Err(format!("Không thấy {} trong {d}", check::TIMELINE)) } }
fn edit(d: &str, f: impl FnOnce(&Path, &mut Project)) -> R<()> { let d = film(d)?; let t = d.join(check::TIMELINE); let mut p = Project::load(&t)?; f(&d, &mut p); p.save(&t) }
/// Mã thoát: 0 xong, 1 lỗi hoặc còn lỗi phải sửa.
pub fn main(a: &[String]) -> i32 {
    PLAIN.store(true, std::sync::atomic::Ordering::SeqCst); let a: Vec<&str> = a.iter().map(String::as_str).collect();
    let r = match &a[..] {
        ["kiem-tra", d] => film(d).and_then(|d| check::sync(&d)).map(|(s, bad)| { println!("{s}"); bad == 0 }),
        ["do-tieng", d] => { let p = Path::new(d); let f = ["video_sub_viet_long_tieng_chinh_sua.mp4", "video_long_tieng_chinh_sua.mp4"].iter().map(|n| p.join(n)).find(|f| f.is_file()).unwrap_or(p.into()); check::foreign(&f).map(|(n, bad)| { println!("{}/{n} đoạn 30 giây không chắc là tiếng Việt\n{}", bad.len(), bad.join("\n")); bad.is_empty() }) }
        ["sua-tre", d] => film(d).and_then(|d| flow::refit(&d)).map(|_| true),
        ["tang-toc", d, max @ ..] if max.len() < 2 => match max.first().map_or(Ok(1.55), |m| m.parse::<f64>()) { Ok(m) if (1.0..=2.0).contains(&m) => edit(d, |_, p| { let (a, b) = check::tighten(p, m, 300); println!("câu trễ > 0,8 s: {a} -> {b}"); }).map(|_| true), _ => Err("Tốc độ phải từ 1 đến 2".into()) },
        ["muc-tron", d] => edit(d, check::levels).map(|_| true),
        ["yt", x @ ..] => yt::main(x).map(|_| true),
        ["tim", w @ ..] => find::search(w).map(|_| true),
        ["tin", v @ ..] if !v.is_empty() => find::info(v).map(|_| true),
        ["anh-bia", src, dst, x, y, g @ ..] if g.len() < 2 => thumb::make(Path::new(src), Path::new(dst), x, y, g.first().unwrap_or(&"#e01020")).map(|_| true),
        _ => Err(HELP.into()),
    };
    match r { Ok(ok) => !ok as i32, Err(e) => { eprintln!("{e}"); 1 } }
}
