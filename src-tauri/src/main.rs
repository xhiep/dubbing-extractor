#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod media_server;

use media_server::MediaServer;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
#[cfg(windows)]
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{mpsc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Emitter, Manager, State};

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct SidecarState {
    project_root: PathBuf,
    media_port: u16,
    media_token: String,
    next_id: AtomicU64,
    stdin: Mutex<Option<ChildStdin>>,
    child: Mutex<Option<Child>>,
    pending: Mutex<HashMap<u64, mpsc::Sender<Value>>>,
}

fn find_project_root() -> PathBuf {
    let mut cur = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    for _ in 0..5 {
        if cur.join("src").join("sidecar.py").exists() {
            return cur;
        }
        if let Some(parent) = cur.parent() {
            cur = parent.to_path_buf();
        } else {
            break;
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        let mut dir = exe.parent().map(Path::to_path_buf).unwrap_or_default();
        for _ in 0..6 {
            if dir.join("src").join("sidecar.py").exists() {
                return dir;
            }
            if !dir.pop() {
                break;
            }
        }
    }
    PathBuf::from(".")
}

fn resolve_python_exe(root: &Path) -> PathBuf {
    let venv_py = root.join("venv").join("Scripts").join("python.exe");
    if venv_py.exists() {
        venv_py
    } else {
        PathBuf::from("python")
    }
}

fn spawn_sidecar(app: AppHandle, state: &SidecarState) -> Result<(), String> {
    let py = resolve_python_exe(&state.project_root);
    let mut cmd = Command::new(py);
    cmd.arg("-u")
        .arg("-m")
        .arg("src.sidecar")
        .current_dir(&state.project_root)
        .env("PYTHONIOENCODING", "utf-8")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let mut child = cmd.spawn().map_err(|e| format!("Không khởi động được Python sidecar: {e}"))?;
    let stdin = child.stdin.take().ok_or("Missing sidecar stdin")?;
    let stdout = child.stdout.take().ok_or("Missing sidecar stdout")?;
    let stderr = child.stderr.take();

    *state.stdin.lock().unwrap() = Some(stdin);
    *state.child.lock().unwrap() = Some(child);

    let app_out = app.clone();
    std::thread::spawn(move || {
        let reader = BufReader::new(stdout);
        for line in reader.lines().map_while(Result::ok) {
            let trimmed = line.trim();
            if trimmed.is_empty() {
                continue;
            }
            if let Ok(val) = serde_json::from_str::<Value>(trimmed) {
                if let Some(id) = val.get("id").and_then(|v| v.as_u64()) {
                    let st = app_out.state::<SidecarState>();
                    let tx = st.pending.lock().unwrap().remove(&id);
                    if let Some(sender) = tx {
                        let _ = sender.send(val);
                    }
                } else if let Some(ev) = val.get("event").and_then(|v| v.as_str()) {
                    let data = val.get("data").cloned().unwrap_or(Value::Null);
                    let _ = app_out.emit(ev, data);
                }
            }
        }
    });

    if let Some(err_pipe) = stderr {
        let app_err = app.clone();
        std::thread::spawn(move || {
            let reader = BufReader::new(err_pipe);
            for line in reader.lines().map_while(Result::ok) {
                let t = line.trim();
                if !t.is_empty() {
                    let _ = app_err.emit("sidecar_stderr", Value::String(t.to_string()));
                }
            }
        });
    }

    Ok(())
}

#[tauri::command]
fn sidecar_call(
    app: AppHandle,
    state: State<'_, SidecarState>,
    method: String,
    params: Option<Value>,
) -> Result<Value, String> {
    if state.stdin.lock().unwrap().is_none() {
        spawn_sidecar(app.clone(), &state)?;
    }

    let id = state.next_id.fetch_add(1, Ordering::SeqCst);
    let (tx, rx) = mpsc::channel();
    state.pending.lock().unwrap().insert(id, tx);

    let req = json!({
        "id": id,
        "method": method,
        "params": params.unwrap_or_else(|| json!({}))
    });
    let line = format!("{req}\n");

    let write_res = {
        let mut guard = state.stdin.lock().unwrap();
        if let Some(stdin) = guard.as_mut() {
            stdin.write_all(line.as_bytes()).and_then(|_| stdin.flush())
        } else {
            Err(std::io::Error::new(std::io::ErrorKind::BrokenPipe, "Sidecar closed"))
        }
    };

    if let Err(err) = write_res {
        state.pending.lock().unwrap().remove(&id);
        return Err(format!("Gửi lệnh tới sidecar lỗi: {err}"));
    }

    let resp = rx
        .recv_timeout(std::time::Duration::from_secs(120))
        .map_err(|_| {
            state.pending.lock().unwrap().remove(&id);
            format!("Timeout chờ phản hồi sidecar cho {method}")
        })?;

    if resp.get("ok").and_then(|v| v.as_bool()).unwrap_or(false) {
        Ok(resp.get("result").cloned().unwrap_or(Value::Null))
    } else {
        Err(resp
            .get("error")
            .and_then(|v| v.as_str())
            .unwrap_or("Sidecar error")
            .to_string())
    }
}

#[tauri::command]
fn media_server_info(state: State<'_, SidecarState>) -> Value {
    json!({
        "port": state.media_port,
        "token": state.media_token,
    })
}

#[tauri::command]
fn pick_video_file() -> Option<String> {
    rfd::FileDialog::new()
        .set_title("Chọn file video")
        .add_filter("Video", &["mp4", "mkv", "mov", "avi", "webm", "flv"])
        .pick_file()
        .map(|p| p.to_string_lossy().into_owned())
}

#[tauri::command]
fn pick_timeline_file() -> Option<String> {
    rfd::FileDialog::new()
        .set_title("Chọn file dub_timeline.json")
        .add_filter("Timeline JSON", &["json"])
        .pick_file()
        .map(|p| p.to_string_lossy().into_owned())
}

fn main() {
    let root = find_project_root();
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(123456);
    let token = format!("tok_{nanos:x}_{}", std::process::id());
    let media = MediaServer::start(token.clone()).expect("Failed to start local media server");

    let state = SidecarState {
        project_root: root,
        media_port: media.port,
        media_token: token,
        next_id: AtomicU64::new(1),
        stdin: Mutex::new(None),
        child: Mutex::new(None),
        pending: Mutex::new(HashMap::new()),
    };

    tauri::Builder::default()
        .manage(state)
        .setup(|app| {
            let st = app.state::<SidecarState>();
            let _ = spawn_sidecar(app.handle().clone(), &st);
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                let st = window.state::<SidecarState>();
                *st.stdin.lock().unwrap() = None;
                let child = { st.child.lock().unwrap().take() };
                if let Some(mut child) = child {
                    let _ = child.kill();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            sidecar_call,
            media_server_info,
            pick_video_file,
            pick_timeline_file,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
