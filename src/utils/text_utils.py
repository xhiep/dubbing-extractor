"""Text utility functions."""
import re

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[mGKHF]")
# Dấu kết câu, cho phép đóng ngoặc/nháy theo sau.
_SENTENCE_END_RE = re.compile(r"""[.!?…。！？]["'”’»)\]}」』）]*$""")
_DANGLING_PUNCT = " ,;:-–—，、；："

def strip_ansi(text: str) -> str:
    """Remove ANSI escape codes from string."""
    return _ANSI_RE.sub("", text)

def sanitize_filename(name: str) -> str:
    """Sanitize filename by removing invalid characters."""
    name = re.sub(r"[<>:\"/\\|?*]", "_", name)
    name = re.sub(r"\s+", "_", name)
    name = name.strip("._")
    return name[:200] if name else "untitled"

def srt_time(sec: float) -> str:
    """Convert seconds to SRT timestamp format."""
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int((sec - int(sec)) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def normalize_line(text: str) -> str:
    """Collapse whitespace and drop spaces before punctuation."""
    cleaned = " ".join((text or "").split())
    return re.sub(r"\s+([,.;:!?…])", r"\1", cleaned)

def ensure_sentence_end(text: str) -> str:
    """Return the normalised line ending in sentence punctuation (adds "." when missing).

    A closing quote/bracket after the punctuation counts as ended. Dangling commas,
    colons and dashes are replaced by the period. Blank input stays blank.
    """
    cleaned = normalize_line(text)
    if not _SENTENCE_END_RE.search(cleaned):
        cleaned = cleaned.rstrip(_DANGLING_PUNCT)
        if cleaned and not _SENTENCE_END_RE.search(cleaned):
            cleaned = f"{cleaned}."
    return cleaned
