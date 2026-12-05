"""Vẽ chữ kêu gọi trên ô đen mép trên: chữ trắng đậm, từ cuối nằm trên nút đỏ bo tròn."""
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

DEFAULT_TOP_BOX_TEXT = "LIKE AND SUBSCRIBE"

_FONT_CANDIDATES = (
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)
_SCALE = 3                  # vẽ lớn rồi thu nhỏ cho mép mịn
_MIN_FONT_PX = 8
_FONT_HEIGHT_RATIO = 0.52   # cỡ chữ tối đa so với chiều cao ô
_MAX_WIDTH_RATIO = 0.92
_RED = (229, 25, 35, 255)
_WHITE = (255, 255, 255, 255)


def _load_font(size: int):
    for path in _FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def render_top_box_text(text: str, box_width: int, box_height: int, out_path: Path) -> Optional[Path]:
    """Ghi ảnh PNG trong suốt đúng cỡ ô đen, chứa ``text`` căn giữa.

    Trả về None (không ghi file) khi ``text`` trống hoặc ô quá nhỏ để đọc được.
    """
    words = str(text or "").split()
    if not words:
        return None
    lead, button = " ".join(words[:-1]), words[-1]
    width, height = box_width * _SCALE, box_height * _SCALE

    size = int(height * _FONT_HEIGHT_RATIO)
    while size >= _MIN_FONT_PX * _SCALE:
        font = _load_font(size)
        pad_x, gap = round(size * 0.45), round(size * 0.4) if lead else 0
        lead_w = round(font.getlength(lead)) if lead else 0
        button_w = round(font.getlength(button)) + 2 * pad_x
        total = lead_w + gap + button_w
        if total <= width * _MAX_WIDTH_RATIO:
            break
        size -= _SCALE
    else:
        return None

    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    left, center_y = (width - total) // 2, height // 2
    if lead:
        draw.text((left, center_y), lead, font=font, fill=_WHITE, anchor="lm")
    button_x, half = left + lead_w + gap, round(size * 0.76)
    draw.rounded_rectangle(
        (button_x, center_y - half, button_x + button_w, center_y + half), radius=round(size * 0.35), fill=_RED)
    draw.text((button_x + button_w // 2, center_y), button, font=font, fill=_WHITE, anchor="mm")
    image.resize((box_width, box_height), Image.LANCZOS).save(out_path)
    return Path(out_path)
