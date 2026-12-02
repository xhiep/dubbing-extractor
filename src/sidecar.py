"""NDJSON JSON-RPC sidecar server for the Tauri Rust desktop shell."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .config import config, load_app_config, save_app_config
from .helpers.preview_helpers import (
    load_render_meta,
    parse_srt_segments,
    render_local_preview_composite,
    resolve_latest_srt_output,
    wrap_preview_text,
)
from .modules.tts import (
    DEFAULT_API_BASE,
    get_voicestudio_error,
    is_voicestudio_available,
    list_voicestudio_voices,
    synthesize_voicestudio_speech,
)
from .modules.video_processing.ffmpeg_wrapper import get_dims, probe_duration
from .modules.workflow import process_video
from .utils.run_options import build_options, configure_ai_translation, render_settings, subtitle_at
from .timeline.autofit import autofit_track
from .timeline.export import export_timeline_project
from .timeline.mixer import prepare_atempo_clip
from .timeline.model import SPEED_MAX_SAFE, Project, load_project, save_project
from .timeline.peaks import extract_peaks, slice_peaks
from .timeline.proxy import (
    detect_scene_cuts,
    ensure_preview_proxy,
    get_cached_proxy_path,
    get_cached_scene_cuts,
)
from .utils.machine_status import collect_machine_status
from .utils.output_folder import resolve_output_folder
from .utils.render_preview import resolve_render_preview

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class SidecarServer:
    """Thread-safe NDJSON RPC dispatcher over stdin/stdout."""

    def __init__(self, out_stream=None) -> None:
        self._out = out_stream or sys.stdout
        self._write_lock = threading.Lock()
        self._process_running = False
        self._export_running = False

    def emit(self, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=False)
        with self._write_lock:
            self._out.write(line + "\n")
            self._out.flush()

    def emit_event(self, event: str, data: Any) -> None:
        self.emit({"event": event, "data": data})

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any]:
        req_id = req.get("id")
        method = str(req.get("method", ""))
        params = req.get("params") or {}
        try:
            handler = getattr(self, f"_cmd_{method}", None)
            if handler is None:
                raise ValueError(f"Unknown sidecar method: {method}")
            result = handler(params)
            return {"id": req_id, "ok": True, "result": result}
        except Exception as exc:
            return {"id": req_id, "ok": False, "error": str(exc)}

    def _cmd_ping(self, _params: dict[str, Any]) -> dict[str, str]:
        return {"status": "ok"}

    def _cmd_get_config(self, _params: dict[str, Any]) -> dict[str, Any]:
        return load_app_config()

    def _cmd_save_config(self, params: dict[str, Any]) -> dict[str, Any]:
        return save_app_config(params)

    def _cmd_machine_status(self, _params: dict[str, Any]) -> dict[str, Any]:
        status = {"cpu": "CPU --", "ram": "RAM --", "gpu": "GPU --", "vram": "VRAM --"}
        try:
            import psutil
            import torch

            status = collect_machine_status(psutil, torch)
        except Exception:
            pass
        vs_ok = is_voicestudio_available(DEFAULT_API_BASE)
        return {**status, "voicestudio_ok": vs_ok}

    def _cmd_check_voicestudio(self, _params: dict[str, Any]) -> dict[str, Any]:
        err = get_voicestudio_error(DEFAULT_API_BASE)
        if err:
            return {"ok": False, "error": err, "voices": []}
        try:
            voices = list_voicestudio_voices(DEFAULT_API_BASE)
            return {"ok": True, "error": "", "voices": voices}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "voices": []}

    def _cmd_preview_voice(self, params: dict[str, Any]) -> dict[str, Any]:
        text = str(params.get("text", "")).strip()
        voice = str(params.get("voice", "")).strip()
        if not text or not voice:
            raise ValueError("Nhập nội dung và chọn giọng trước khi nghe thử.")
        target = PROJECT_ROOT / "output" / "_preview_cache" / f"tauri_voice_preview_{int(time.time() * 1000)}.wav"
        target.parent.mkdir(parents=True, exist_ok=True)
        synthesize_voicestudio_speech(
            text=text,
            out_path=target,
            mode="preset",
            remote_api_base=DEFAULT_API_BASE,
            preset_voice=voice,
        )
        return {"wav_path": str(target.resolve())}

    def _cmd_open_output(self, params: dict[str, Any]) -> dict[str, str]:
        cfg = load_app_config()
        last_dir = str(params.get("last_render_dir") or cfg.get("last_render_dir", ""))
        out_dir = resolve_output_folder(last_dir, config["output_base_dir"], PROJECT_ROOT)
        out_dir.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(out_dir))
        return {"path": str(out_dir.resolve())}

    def _cmd_start_process(self, params: dict[str, Any]) -> dict[str, Any]:
        if self._process_running:
            raise RuntimeError("Đang có tác vụ xử lý video khác đang chạy.")

        ai_enabled = bool(params.get("ai_translation_enabled", False))
        ai_err = configure_ai_translation(
            ai_enabled,
            str(params.get("ai_translation_base_url", "")),
            str(params.get("ai_translation_api_key", "")),
            str(params.get("ai_translation_model", "")),
        )
        if ai_err:
            raise ValueError(ai_err)

        source = str(params.get("source", "")).strip()
        enable_dub = bool(params.get("enable_dub", False))
        voice = str(params.get("voice", "")).strip()
        if not source or (enable_dub and not voice):
            raise ValueError("Nhập nguồn video và chọn giọng khi bật lồng tiếng.")

        save_app_config({
            "source_input": source,
            "cover_mode": params.get("cover_mode", "blur"),
            "whisper_model": params.get("whisper_model", "base"),
            "video_speed": float(params.get("video_speed", 1.0)),
            "burn_sub": bool(params.get("burn_sub", False)),
            "enable_dub": enable_dub,
            "dub_backend_mode": "voicestudio",
            "dub_preset_voice": voice,
            "ai_translation_enabled": ai_enabled,
            "ai_translation_base_url": str(params.get("ai_translation_base_url", "")).strip(),
            "ai_translation_api_key": str(params.get("ai_translation_api_key", "")),
            "ai_translation_model": str(params.get("ai_translation_model", "")).strip(),
            **render_settings(params),
        })
        config["whisper_model"] = str(params.get("whisper_model", "base"))
        options = build_options(params)
        self._process_running = True

        def _worker() -> None:
            try:
                out_dir = process_video(log_cb=lambda m: self.emit_event("process_log", str(m)), **options)
                if out_dir:
                    save_app_config({"last_render_dir": out_dir})
                    self.emit_event("process_done", {"ok": True, "output_dir": out_dir})
                else:
                    self.emit_event("process_done", {
                        "ok": False,
                        "error": "Xử lý thất bại; kiểm tra Nhật ký rồi bấm Xử lý để tiếp tục từ checkpoint.",
                    })
            except Exception as exc:
                self.emit_event("process_done", {"ok": False, "error": str(exc)})
            finally:
                self._process_running = False

        threading.Thread(target=_worker, name="sidecar-process", daemon=True).start()
        return {"started": True}

    def _cmd_preview_load(self, _params: dict[str, Any]) -> dict[str, Any]:
        cfg = load_app_config()
        output_root = PROJECT_ROOT / "output"
        output_dir = resolve_latest_srt_output(cfg.get("last_render_dir", ""), output_root)
        video_path, srt_path = resolve_render_preview(output_dir)
        if not video_path or not srt_path:
            return {"found": False}
        srt_text = srt_path.read_text(encoding="utf-8", errors="replace")
        segments = parse_srt_segments(srt_path)
        meta = load_render_meta(output_dir)
        duration = probe_duration(video_path)
        width, height = get_dims(video_path)
        return {
            "found": True,
            "output_dir": str(Path(output_dir).resolve()),
            "video_path": str(video_path.resolve()),
            "srt_path": str(srt_path.resolve()),
            "srt_text": srt_text,
            "segments": segments,
            "meta": meta,
            "duration": duration,
            "width": width,
            "height": height,
        }

    def _cmd_preview_render_frame(self, params: dict[str, Any]) -> dict[str, str]:
        video_path = Path(str(params["video_path"]))
        timestamp = float(params.get("timestamp", 0.0))
        srt_path = Path(str(params["srt_path"]))
        srt_text = str(params.get("srt_text", ""))
        max_chars = int(params.get("srt_max_chars_per_line", 45))
        preview_dir = srt_path.parent / "_preview_cache"
        preview_dir.mkdir(parents=True, exist_ok=True)
        preview_copy = preview_dir / "tauri_preview.srt"
        preview_copy.write_text(srt_text.strip() + "\n", encoding="utf-8")
        segments = parse_srt_segments(preview_copy)
        caption = wrap_preview_text(subtitle_at(segments, timestamp), max_chars) if segments else srt_text

        frame = render_local_preview_composite(
            str(video_path),
            timestamp,
            video_path.parent,
            params.get("meta") or {},
            float(params.get("subtitle_font_scale", 1.0)),
            int(params.get("subtitle_font_size", 0)),
            int(params.get("subtitle_margin_px", 0)),
            caption,
            str(params.get("cover_mode", "blur")),
            int(params.get("blur_padding_px", 12)),
            int(params.get("cover_offset_px", 0)),
            int(params.get("blur_power", 4)),
        )
        return {"frame_path": str(frame.resolve())}

    def _cmd_preview_save_srt(self, params: dict[str, Any]) -> dict[str, Any]:
        srt_path = Path(str(params["srt_path"]))
        srt_text = str(params.get("srt_text", "")).strip() + "\n"
        srt_path.write_text(srt_text, encoding="utf-8")
        return {"segments": parse_srt_segments(srt_path)}

    def _cmd_timeline_load(self, params: dict[str, Any]) -> dict[str, Any]:
        cfg = load_app_config()
        explicit = params.get("path")
        if explicit:
            path = Path(str(explicit))
        else:
            output_root = PROJECT_ROOT / "output"
            out_dir = resolve_latest_srt_output(cfg.get("last_render_dir", ""), output_root)
            if not out_dir:
                return {"found": False, "error": "Chưa có output để tải timeline."}
            path = Path(out_dir) / "dub_timeline.json"
        if not path.exists():
            return {"found": False, "error": "Thiếu dub_timeline.json. Hãy render lồng tiếng trước."}

        project, migrated = load_project(path, backup_v1=True)
        out_dir_path = path.parent
        video_path = out_dir_path / project.video if project.video else None
        cache_dir = out_dir_path / "_timeline_cache"
        dub_dir = out_dir_path / "dub_segments"
        video_dur_ms = int(round(probe_duration(video_path) * 1000)) if video_path and video_path.exists() else 0
        duration_ms = project.duration_ms(video_dur_ms)
        cached_proxy = get_cached_proxy_path(video_path, cache_dir) if video_path else None
        cached_scenes = get_cached_scene_cuts(video_path, cache_dir) if (video_path and not project.scene_cuts) else None
        if cached_scenes and not project.scene_cuts:
            project.scene_cuts = cached_scenes

        def _prep_media() -> None:
            try:
                proxy = ensure_preview_proxy(video_path, cache_dir) if video_path and video_path.exists() else video_path
                a1_peaks_raw = extract_peaks(video_path, cache_dir) if video_path and video_path.exists() else None
                a1_peaks = []
                if a1_peaks_raw is not None and len(a1_peaks_raw) > 0:
                    ds = slice_peaks(a1_peaks_raw, 0, len(a1_peaks_raw) * 10, target_bins=2400)
                    a1_peaks = [[round(float(a), 3), round(float(b), 3)] for a, b in ds]

                clip_peaks: dict[str, list[list[float]]] = {}
                for clip in project.dub_track.clips:
                    if clip.raw_audio and clip.raw_audio not in clip_peaks:
                        wav_p = dub_dir / clip.raw_audio
                        if wav_p.exists():
                            pk = extract_peaks(wav_p, cache_dir)
                            ds_c = slice_peaks(pk, 0, max(10, len(pk) * 10), target_bins=160)
                            clip_peaks[clip.raw_audio] = [[round(float(a), 3), round(float(b), 3)] for a, b in ds_c]

                scenes = project.scene_cuts
                if not scenes and video_path and video_path.exists():
                    scenes = detect_scene_cuts(video_path, cache_dir, source_for_decode=proxy)
                    if scenes:
                        project.scene_cuts = scenes
                        save_project(project, path)

                self.emit_event("timeline_media_ready", {
                    "path": str(path.resolve()),
                    "proxy_path": str(proxy.resolve()) if proxy and Path(proxy).exists() else "",
                    "a1_peaks": a1_peaks,
                    "clip_peaks": clip_peaks,
                    "scene_cuts": scenes,
                })
            except Exception as exc:
                self.emit_event("timeline_media_error", {"error": str(exc)})

        threading.Thread(target=_prep_media, name="sidecar-timeline-prep", daemon=True).start()
        return {
            "found": True,
            "path": str(path.resolve()),
            "output_dir": str(out_dir_path.resolve()),
            "dub_dir": str(dub_dir.resolve()),
            "video_path": str(video_path.resolve()) if video_path and video_path.exists() else "",
            "proxy_path": str(cached_proxy.resolve()) if cached_proxy else "",
            "duration_ms": duration_ms,
            "migrated": migrated,
            "project": project.to_dict(),
        }

    def _cmd_timeline_save(self, params: dict[str, Any]) -> dict[str, bool]:
        path = Path(str(params["path"]))
        project = Project.from_dict(params["project"])
        save_project(project, path)
        return {"saved": True}

    def _cmd_timeline_autofit(self, params: dict[str, Any]) -> dict[str, Any]:
        project = Project.from_dict(params["project"])
        max_speed = float(params.get("max_speed", SPEED_MAX_SAFE))
        res = autofit_track(project.dub_track.clips, max_speed=max_speed, borrow_gap=True)
        return {
            "project": project.to_dict(),
            "fitted_count": res.fitted_count,
            "borrowed_count": res.borrowed_count,
            "red_clip_ids": res.red_clip_ids,
        }

    def _cmd_timeline_prepare_clip_audio(self, params: dict[str, Any]) -> dict[str, str]:
        dub_dir = Path(str(params["dub_dir"]))
        cache_dir = dub_dir.parent / "_timeline_cache"
        raw_audio = str(params["raw_audio"])
        speed = float(params.get("speed", 1.0))
        wav_path = prepare_atempo_clip(dub_dir / raw_audio, cache_dir, speed)
        return {"audio_path": str(wav_path.resolve())}

    def _cmd_timeline_regen_voice(self, params: dict[str, Any]) -> dict[str, Any]:
        clip_id = int(params["clip_id"])
        text = str(params.get("text", "")).strip()
        dub_dir = Path(str(params["dub_dir"]))
        if not text:
            raise ValueError("Lời đọc đang trống.")
        if not is_voicestudio_available(DEFAULT_API_BASE):
            raise RuntimeError(f"VoiceStudio chưa sẵn sàng: {get_voicestudio_error(DEFAULT_API_BASE)}")
        cfg = load_app_config()
        voice = str(params.get("voice") or cfg.get("dub_preset_voice", "")).strip()
        if not voice:
            voices = list_voicestudio_voices(DEFAULT_API_BASE)
            voice = voices[0] if voices else ""
        out_name = f"seg_{clip_id:04d}_raw_{int(time.time())}.wav"
        out_path = dub_dir / out_name
        synthesize_voicestudio_speech(
            text=text,
            out_path=out_path,
            mode="preset",
            preset_voice=voice,
            remote_api_base=DEFAULT_API_BASE,
        )
        dur_ms = max(40, int(round(probe_duration(out_path) * 1000.0)))
        pk = extract_peaks(out_path, dub_dir.parent / "_timeline_cache")
        ds = slice_peaks(pk, 0, max(10, len(pk) * 10), target_bins=160)
        return {
            "clip_id": clip_id,
            "raw_audio": out_name,
            "raw_duration_ms": dur_ms,
            "peaks": [[round(float(a), 3), round(float(b), 3)] for a, b in ds],
        }

    def _cmd_timeline_export(self, params: dict[str, Any]) -> dict[str, bool]:
        if self._export_running:
            raise RuntimeError("Đang xuất timeline, vui lòng chờ.")
        path = Path(str(params["path"]))
        project = Project.from_dict(params["project"])
        save_project(project, path)
        out_dir = path.parent
        video_path = out_dir / project.video
        if not video_path.exists():
            raise FileNotFoundError(f"Không tìm thấy video nguồn: {video_path.name}")
        self._export_running = True

        def _worker() -> None:
            try:
                res = export_timeline_project(
                    video_path, out_dir, project,
                    log_cb=lambda m: self.emit_event("export_log", str(m)),
                )
                self.emit_event("export_done", {
                    "ok": True,
                    "dub_video": str(res["dub_video"].resolve()),
                    "dub_track": str(res["dub_track"].resolve()),
                    "dub_srt": str(res["dub_srt"].resolve()),
                })
            except Exception as exc:
                self.emit_event("export_done", {"ok": False, "error": str(exc)})
            finally:
                self._export_running = False

        threading.Thread(target=_worker, name="sidecar-timeline-export", daemon=True).start()
        return {"started": True}


def run_stdio_loop() -> None:
    server = SidecarServer()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            server.emit({"id": None, "ok": False, "error": f"Invalid JSON: {exc}"})
            continue
        response = server.handle_request(req)
        server.emit(response)


if __name__ == "__main__":
    run_stdio_loop()
