"""Manual (external AI) translation that stands in for step 3 of the pipeline.

When the automatic translation cannot run (e.g. Google answers 429), the pipeline
stops with its checkpoint at step 2 (``segs`` = recognised source segments). This
module exports those segments for Gemini and writes the translated result back as a
step-3 checkpoint, so the next "Xử lý" resumes at step 4 without calling Google.
"""
from __future__ import annotations

from pathlib import Path

from . import workflow
from ..utils.segment_filter import drop_junk_segments
from ..utils.translation_io import export_for_manual_translation, import_manual_translation

_NEED_STEP_2 = (
    "Chưa có bản nhận dạng giọng nói nào đang chờ dịch. "
    "Hãy bấm Xử lý để chạy xong bước nhận dạng trước."
)


def _pending(source_input: str) -> tuple[dict, list[dict]]:
    """Return (checkpoint state, source segments) of a checkpoint stopped at step 2."""
    found = workflow._find_checkpoint(source_input)
    if not found or int(found[1].get("current_step", 0)) != 2:
        raise ValueError(_NEED_STEP_2)
    segs = found[1].get("segs")
    if not isinstance(segs, list):
        raise ValueError(_NEED_STEP_2)
    # Giống step3_translate: bỏ đoạn Whisper trống/chỉ ký hiệu. Xuất và nhập cùng đi qua đây
    # nên id trong file gửi AI và file nhận lại luôn khớp nhau (video dài hay có các đoạn này).
    segs = drop_junk_segments(segs)[0]
    if not segs:
        raise ValueError(_NEED_STEP_2)
    return found[1], segs


def has_pending_source(source_input: str) -> bool:
    """True when the source is waiting at step 2 with recognised segments."""
    try:
        _pending(source_input)
    except ValueError:
        return False
    return True


def export_source_for_translation(source_input: str) -> tuple[Path, Path]:
    """Write ``ban_goc_can_dich.json`` and the Gemini prompt into the job's output folder.

    Returns:
        (json_path, prompt_path)

    Raises:
        ValueError: If no step-2 checkpoint is waiting for this source
        OSError: If the files cannot be written
    """
    state, segs = _pending(source_input)
    return export_for_manual_translation(segs, Path(state["out_dir"]))


def import_translation_to_checkpoint(
    source_input: str,
    path: Path,
    subtitle_timing_scale: float = 1.0,
    subtitle_offset_sec: float = 0.0,
    video_speed: float = 1.0,
) -> list[dict]:
    """Validate the Gemini file and store it as the step-3 result of the checkpoint.

    The same timing adjustment as step 3 is applied, so the review table and the
    later steps see the final times. A bad file leaves the checkpoint untouched.

    Returns:
        The stored (time-adjusted) translated segments

    Raises:
        ValueError: Vietnamese message ("Dòng N: ...") if the file is unusable or no
            step-2 checkpoint is waiting for this source
    """
    state, segs = _pending(source_input)
    translated = import_manual_translation(path, segs)
    adjusted = workflow._apply_subtitle_timing(
        translated, subtitle_timing_scale, subtitle_offset_sec, video_speed
    )
    state["segs_vi"] = adjusted
    state["current_step"] = 3
    state.pop("translation_progress", None)
    workflow._save_checkpoint(source_input, state)
    return adjusted
