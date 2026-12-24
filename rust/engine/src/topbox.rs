//! Chữ kêu gọi trên ô đen mép trên: chữ trắng đậm, từ cuối nằm trên nút đỏ bo tròn (bản gốc: top_box_text.py).
use ab_glyph::{Font, FontVec, PxScale, ScaleFont};
use std::io::Write;
use std::path::Path;

const S: i64 = 3; // vẽ lớn rồi thu nhỏ cho mép mịn
/// Ghi ảnh PAM trong suốt đúng cỡ ô. false khi ô quá nhỏ để đọc được chữ.
pub fn draw(text: &str, bw: i64, bh: i64, out: &Path) -> Result<bool, String> {
    let words: Vec<&str> = text.split_whitespace().collect(); let Some((button, lead)) = words.split_last() else { return Ok(false) }; let lead = lead.join(" ");
    let dir = Path::new(&std::env::var("WINDIR").unwrap_or_else(|_| "C:\\Windows".into())).join("Fonts");
    let font = ["segoeuib.ttf", "arialbd.ttf"].iter().find_map(|f| FontVec::try_from_vec(std::fs::read(dir.join(f)).ok()?).ok()).ok_or("Không thấy phông Segoe UI / Arial đậm.")?;
    let (w, h) = (bw * S, bh * S); let per_em = font.height_unscaled() / font.units_per_em().unwrap_or(1000.0);
    // cỡ chữ tính theo em như Pillow; ab_glyph tính theo chiều cao
    let sc = |size: i64| PxScale::from(size as f32 * per_em); let width = |t: &str, size: i64| { let f = font.as_scaled(sc(size)); t.chars().map(|c| f.h_advance(f.glyph_id(c))).sum::<f32>().round() as i64 };
    let mut size = (h as f64 * 0.52) as i64;
    let (lw, gap, btn, total) = loop {
        if size < 8 * S { return Ok(false); }
        let r = |k: f64| (size as f64 * k).round() as i64; let (lw, gap) = if lead.is_empty() { (0, 0) } else { (width(&lead, size), r(0.4)) }; let btn = width(button, size) + 2 * r(0.45);
        if (lw + gap + btn) as f64 <= w as f64 * 0.92 { break (lw, gap, btn, lw + gap + btn); } size -= S;
    };
    let mut px = vec![[0f32; 4]; (w * h) as usize]; // màu đã nhân alpha
    let mut dot = |x: i64, y: i64, c: [f32; 3], a: f32| if x >= 0 && y >= 0 && x < w && y < h { let p = &mut px[(y * w + x) as usize]; for i in 0..3 { p[i] = c[i] * a + p[i] * (1.0 - a); } p[3] = a + p[3] * (1.0 - a); };
    let (left, cy) = ((w - total) / 2, h / 2); let (bx, half, rad) = (left + lw + gap, (size as f64 * 0.76).round() as i64, (size as f64 * 0.35).round() as f32);
    for y in cy - half..cy + half { for x in bx..bx + btn {
        let d = |v: i64, a: i64, b: i64| ((a as f32 + rad) - v as f32 - 0.5).max(v as f32 + 0.5 - (b as f32 - rad)).max(0.0); let (dx, dy) = (d(x, bx, bx + btn), d(y, cy - half, cy + half));
        if dx * dx + dy * dy <= rad * rad { dot(x, y, [229.0, 25.0, 35.0], 1.0); }
    } }
    let f = font.as_scaled(sc(size)); let base = cy as f32 + (f.ascent() + f.descent()) / 2.0;
    for (t, x0) in [(lead.as_str(), left), (button, bx + (btn - width(button, size)) / 2)] {
        let mut x = x0 as f32;
        for c in t.chars() {
            let g = f.glyph_id(c).with_scale_and_position(sc(size), ab_glyph::point(x, base)); x += f.h_advance(g.id);
            if let Some(o) = font.outline_glyph(g) { let b = o.px_bounds().min; o.draw(|gx, gy, a| dot(b.x as i64 + gx as i64, b.y as i64 + gy as i64, [255.0; 3], a.min(1.0))); }
        }
    }
    let mut data = format!("P7\nWIDTH {bw}\nHEIGHT {bh}\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n").into_bytes();
    for y in 0..bh { for x in 0..bw {
        let mut s = [0f32; 4]; for j in 0..S { for i in 0..S { let p = px[((y * S + j) * w + x * S + i) as usize]; for k in 0..4 { s[k] += p[k]; } } }
        let a = s[3] / (S * S) as f32; for v in &s[..3] { data.push(if s[3] > 0.0 { (v / s[3]).round() as u8 } else { 0 }); } data.push((a * 255.0).round() as u8);
    } }
    std::fs::File::create(out).and_then(|mut f| f.write_all(&data)).map_err(|e| format!("Không ghi được ảnh chữ: {e}"))?; Ok(true)
}
