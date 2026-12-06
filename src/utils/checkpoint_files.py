"""Kiểm tra file của checkpoint còn tồn tại trước khi tiếp tục xử lý (U2).

Checkpoint chỉ lưu đường dẫn. Nếu người dùng xoá/di chuyển file (hoặc một lượt xử lý
khác dọn mất), tiếp tục từ bước cũ sẽ lỗi muộn và khó hiểu. Hàm ở đây quyết định
phải lùi về bước nào, thuần logic (chỉ hỏi `Path.exists`), không đụng Qt/ffmpeg.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable


def _present(value: Any, exists: Callable[[Path], bool]) -> bool:
    return bool(value) and exists(Path(str(value)))


def resume_step_for(
    state: dict[str, Any],
    exists: Callable[[Path], bool] = Path.exists,
) -> tuple[int, list[str]]:
    """Trả (bước_hiện_tại_sau_kiểm_tra, thông_báo).

    - current_step < 1: không có gì để kiểm tra.
    - thiếu out_dir hoặc raw_video: không dựng lại được bước nào -> về 0.
    - current_step < 2 mà thiếu raw_audio: bước 2 không có đầu vào -> về 0.
    - current_step >= 4 mà thiếu final_video: bước 4 làm lại được từ raw_video
      nếu còn bản dịch (segs_vi) -> về 3; không còn bản dịch -> về 0.
    """
    try:
        step = int(state.get("current_step", 0))
    except (TypeError, ValueError):
        return 0, ["Checkpoint hỏng (current_step không đọc được); xử lý lại từ đầu."]
    if step < 1:
        return step, []

    if not _present(state.get("out_dir"), exists):
        return 0, [f"Không còn thư mục output của lượt trước ({state.get('out_dir') or 'không ghi đường dẫn'}); xử lý lại từ đầu."]
    if not _present(state.get("raw_video"), exists):
        return 0, [f"Không còn video gốc ({state.get('raw_video') or 'không ghi đường dẫn'}); xử lý lại từ đầu (tải lại / chọn lại video)."]
    if step < 2 and not _present(state.get("raw_audio"), exists):
        return 0, [f"Không còn file audio ({state.get('raw_audio') or 'không ghi đường dẫn'}); xử lý lại từ đầu."]
    if step >= 4 and not _present(state.get("final_video"), exists):
        if state.get("segs_vi"):
            return 3, [f"Không còn video nền của bước 4 ({state.get('final_video') or 'không ghi đường dẫn'}); giữ bản dịch, làm lại từ bước 4."]
        return 0, [f"Không còn video nền của bước 4 ({state.get('final_video') or 'không ghi đường dẫn'}) và không có bản dịch; xử lý lại từ đầu."]
    return step, []


def apply_resume_check(
    state: dict[str, Any],
    exists: Callable[[Path], bool] = Path.exists,
) -> tuple[dict[str, Any], list[str]]:
    """Áp `resume_step_for` lên state. Về 0 -> state sạch; về 3 -> giữ bản dịch."""
    step, notes = resume_step_for(state, exists)
    try:
        original = int(state.get("current_step", 0))
    except (TypeError, ValueError):
        original = None
    if step == original:
        return state, notes
    if step == 0:
        return {"current_step": 0}, notes
    fixed = dict(state)
    fixed["current_step"] = step
    for key in ("final_video", "cover_meta", "srt_path"):
        fixed.pop(key, None)
    return fixed, notes
