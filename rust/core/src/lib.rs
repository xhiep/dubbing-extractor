//! Lõi app lồng tiếng (không giao diện). Hành vi giữ y bản Python, đối chiếu bằng `tests/doi_chieu.rs`.
#![recursion_limit = "256"]
pub mod config;
pub mod edit;
pub mod jobs;
pub mod model;
pub mod review;

/// `int(round(x))` của Python: nửa thì làm tròn về số chẵn.
pub fn round_i(x: f64) -> i64 { x.round_ties_even() as i64 }
/// `round(x, n)` của Python (làm tròn đúng theo giá trị thập phân thật của số).
pub fn round_n(x: f64, n: usize) -> f64 { format!("{x:.n$}").parse().unwrap_or(x) }

/// Ghi tệp tạm rồi đổi tên: mất điện giữa chừng vẫn còn bản cũ nguyên vẹn.
pub fn write_atomic(path: &std::path::Path, text: &str) -> std::io::Result<()> {
    let mut tmp = path.as_os_str().to_owned(); tmp.push(".rs.tmp"); let tmp = std::path::PathBuf::from(tmp);
    std::fs::write(&tmp, text)?;
    // Windows: tiến trình khác đang mở đọc thì đổi tên báo lỗi quyền, thử lại vài lần
    for _ in 0..9 {
        match std::fs::rename(&tmp, path) {
            Err(e) if e.kind() == std::io::ErrorKind::PermissionDenied => std::thread::sleep(std::time::Duration::from_millis(50)),
            r => return r.inspect_err(|_| { let _ = std::fs::remove_file(&tmp); }),
        }
    }
    std::fs::rename(&tmp, path).inspect_err(|_| { let _ = std::fs::remove_file(&tmp); })
}
