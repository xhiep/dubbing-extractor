"""Hình học thuần (không Qt) cho overlay phụ đề Việt trong tab Chỉnh lồng tiếng.

Vì sao có file này: ``QLabel`` bật ``wordWrap`` rồi ``adjustSize()`` KHÔNG chọn
"rộng tối đa còn vừa" mà chọn bề rộng theo một tỉ lệ khung cân đối, nên câu còn
ngắn vẫn bị chẻ thành 2-3 dòng (đo 2026-12-05: câu 15 ký tự, chữ cần 222px, khung
cho phép 563px, label chỉ rộng 124px). Overlay phải tự tính bề rộng: vừa đủ cho
dòng dài nhất, chỉ chạm trần khi một dòng thật sự không vừa khung.
"""
from __future__ import annotations

from typing import Mapping, Optional, Tuple

# Chừa thêm quanh chữ ngoài độ dày viền để viền không bị cắt ở mép label.
OUTLINE_SLACK_PX = 2
# Biên an toàn khi ôm sát chữ: Qt đo advance là số thực nhưng label rộng số nguyên; rộng đúng
# bằng advance (đã cắt phần lẻ) vẫn làm QFontMetrics.boundingRect ngắt dòng (đo 2026-12-05,
# px=22: advance 222.17 -> label 222 -> 2 dòng). Cộng vài px để không bao giờ ngắt oan.
WRAP_SAFETY_PX = 2


def overlay_edge_padding(outline_px: int) -> int:
    """Lề mỗi cạnh (px) giữa mép label và vùng vẽ chữ."""
    return max(0, int(outline_px)) + OUTLINE_SLACK_PX


def fitted_overlay_width(widest_line_px: int, max_width_px: int, edge_padding_px: int) -> int:
    """Bề rộng label: vừa đủ dòng dài nhất + lề hai bên, không vượt ``max_width_px``.

    ``widest_line_px`` là bề rộng (advance) của dòng dài nhất khi KHÔNG ngắt dòng.
    Dòng nào vừa khung thì label ôm sát dòng đó; chỉ khi dòng dài nhất không vừa
    thì label rộng đúng bằng trần và chữ mới được ngắt dòng.
    """
    widest = max(0, int(widest_line_px))
    pad = max(0, int(edge_padding_px))
    cap = max(1, int(max_width_px))
    return max(1, min(widest + WRAP_SAFETY_PX + 2 * pad, cap))


def _positive_int(value) -> Optional[int]:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def resolve_source_video_size(
    meta: Optional[Mapping], probed: Optional[Tuple[int, int]]
) -> Optional[Tuple[int, int]]:
    """Kích thước (rộng, cao) của video GỐC mà ``subtitle_top_y/bottom_y`` được đo trên đó.

    Thứ tự ưu tiên: ``video_width/video_height`` trong render_meta.json (khóa mà
    ``workflow.step5_export`` ghi), rồi khóa cũ ``video_w/video_h``, rồi ``probed`` (kích thước
    đo từ file video đang mở). Không bao giờ lấy từ khung đang phát: khung đó là proxy 480p nên
    làm lề/cỡ chữ tính sai (K-b). Trả ``None`` nếu không có giá trị hợp lệ nào.
    """
    meta = meta or {}
    for w_key, h_key in (("video_width", "video_height"), ("video_w", "video_h")):
        width, height = _positive_int(meta.get(w_key)), _positive_int(meta.get(h_key))
        if width and height:
            return width, height
    if probed:
        width, height = _positive_int(probed[0]), _positive_int(probed[1])
        if width and height:
            return width, height
    return None
