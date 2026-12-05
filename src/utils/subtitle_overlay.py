"""Hình học thuần (không Qt) cho overlay phụ đề Việt trong tab Chỉnh lồng tiếng.

Vì sao có file này: ``QLabel`` bật ``wordWrap`` rồi ``adjustSize()`` KHÔNG chọn
"rộng tối đa còn vừa" mà chọn bề rộng theo một tỉ lệ khung cân đối, nên câu còn
ngắn vẫn bị chẻ thành 2-3 dòng (đo 2026-12-05: câu 15 ký tự, chữ cần 222px, khung
cho phép 563px, label chỉ rộng 124px). Overlay phải tự tính bề rộng: vừa đủ cho
dòng dài nhất, chỉ chạm trần khi một dòng thật sự không vừa khung.
"""
from __future__ import annotations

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
