//! Chạy cùng đầu vào qua bản Python (`tests/goc.py`) và bản Rust rồi so kết quả từng giá trị.
use dub_core::{edit, model::Project, review};
use serde_json::{json, Value};
use std::process::Command;

#[test]
fn khop_ban_python() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let out = Command::new(root.join("venv/Scripts/python.exe")).arg("rust/core/tests/goc.py").current_dir(&root).env("PYTHONUTF8", "1").output().unwrap();
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let cases: Vec<Value> = serde_json::from_slice(&out.stdout).unwrap();
    let mut n = std::collections::BTreeMap::new();
    for c in &cases {
        let (f, a, want) = (c["f"].as_str().unwrap(), &c["a"], &c["r"]);
        let clip = |p: &Project| p.dub().clips.iter().map(|c| json!([c.id, c.start_ms, c.speed, c.trim_in_ms, c.trim_out_ms, c.target_start_ms, c.target_end_ms])).collect::<Vec<_>>();
        let got = match f {
            "project" => Project::from_json(a).map_or_else(|_| json!("loi"), |p| p.to_json()),
            "autofit" => { let mut p = Project::from_json(&a[0]).unwrap(); let r = edit::autofit(&mut p.dub_mut().clips, a[1].as_f64().unwrap(), a[2].as_bool().unwrap(), 40); json!([clip(&p), r.fitted, r.borrowed, r.red]) }
            "pack" => { let mut p = Project::from_json(&a[0]).unwrap(); let r = edit::pack_left(&mut p.dub_mut().clips, a[1].as_i64(), 40); json!([clip(&p), r.moved, r.recovered_ms, r.max_lag_ms]) }
            "trim" => { let p = Project::from_json(&a[0]).unwrap(); let c = &p.dub().clips[0]; let t = a[1].as_i64().unwrap(); let (l, r) = (edit::trim_left(c, t), edit::trim_right(c, t)); json!([[l.0, l.1, l.2], [r.0, r.1, r.2]]) }
            "split" => { let mut p = Project::from_json(&a[0]).unwrap(); let id = p.dub().clips[0].id; let ok = edit::split(p.dub_mut(), id, a[1].as_i64().unwrap()); json!([ok, clip(&p)]) }
            "snap" => { let v: Vec<i64> = a[2].as_array().unwrap().iter().map(|x| x.as_i64().unwrap()).collect(); let (s, g) = edit::snap_move(a[0].as_i64().unwrap(), a[1].as_i64().unwrap(), &v, 80); json!([s, g]) }
            "move_subs" => { let mut p = Project::from_json(&a[0]).unwrap(); let b = p.subtitles.iter().map(|s| (s.id, (s.start_ms, s.end_ms))).collect(); let ids = a[1].as_array().unwrap().iter().map(|x| x.as_i64().unwrap()).collect();
                edit::move_subs(&mut p, &ids, a[2].as_i64().unwrap(), &b); json!(p.subtitles.iter().map(|s| json!([s.id, s.start_ms, s.end_ms])).collect::<Vec<_>>()) }
            "sub_trim" => { let p = Project::from_json(&a[0]).unwrap(); let s = &p.subtitles[a[1].as_u64().unwrap() as usize]; let t = a[2].as_i64().unwrap(); let (l, r) = (edit::sub_trim(&p, s, true, t), edit::sub_trim(&p, s, false, t)); json!([[l.0, l.1], [r.0, r.1]]) }
            "end" => json!(review::ensure_sentence_end(a.as_str().unwrap())),
            "time" => review::parse_time(a.as_str().unwrap()).map_or(json!("loi"), |x| json!(x)),
            _ => panic!("{f}"),
        };
        assert_eq!(&got, want, "{f} {}", a.to_string().chars().take(1500).collect::<String>());
        *n.entry(f).or_insert(0) += 1;
    }
    println!("{n:?}"); assert!(cases.len() > 1000);
}

#[test]
fn config_giu_khoa_la_va_khong_de_len_tep_hong() {
    let d = std::env::temp_dir().join(format!("dubcfg{}", std::process::id())); std::fs::create_dir_all(&d).unwrap(); let p = d.join("config.json");
    std::fs::write(&p, r#"{"khoa_la": 7, "subtitle_margin_px": 12, "burn_sub": true}"#).unwrap();
    let mut c = dub_core::config::Config::load(&p); assert!(c.b("burn_sub")); assert_eq!(c.f("subtitle_margin_px"), 0.0);
    c.set("blur_power", 6); c.save().unwrap();
    let v: Value = serde_json::from_str(&std::fs::read_to_string(&p).unwrap()).unwrap(); assert_eq!((&v["khoa_la"], &v["blur_power"]), (&json!(7), &json!(6)));
    std::fs::write(&p, "{hong").unwrap(); assert!(c.save().is_err()); assert_eq!(std::fs::read_to_string(&p).unwrap(), "{hong");
    std::fs::remove_dir_all(&d).unwrap();
}
