"""Dòng tiến độ cho các bước chạy lâu, ghi vào Nhật ký mà không làm ngập log."""
import time
from typing import Callable, Optional

_STEP_PCT = 5            # ghi khi tiến thêm ít nhất ngần này %
_MAX_SILENCE_SEC = 10.0  # hoặc khi đã im lặng lâu hơn ngần này


def format_clock(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


class ProgressReporter:
    """Ghi %, lượng audio đã xử lý, thời gian đã chạy và thời gian còn lại ước tính."""

    def __init__(
        self,
        label: str,
        total_seconds: float,
        log_cb: Optional[Callable[[str], None]],
        clock: Callable[[], float] = time.monotonic,
    ):
        self.label = label
        self.total = max(0.0, float(total_seconds))
        self.log_cb = log_cb
        self.clock = clock
        self.started = self.last_time = clock()
        self.last_pct = 0
        if log_cb and self.total > 0:
            log_cb(f"->  {label}: 0% (00:00 / {format_clock(self.total)})")

    def update(self, done_seconds: float) -> None:
        """``done_seconds``: lượng audio đã xử lý tính từ đầu."""
        if not self.log_cb or self.total <= 0 or self.last_pct >= 100:
            return
        done = min(self.total, max(0.0, float(done_seconds)))
        pct = int(done * 100 / self.total)
        now = self.clock()
        if pct <= self.last_pct:
            return
        if pct < 100 and pct - self.last_pct < _STEP_PCT and now - self.last_time < _MAX_SILENCE_SEC:
            return
        elapsed = now - self.started
        line = (f"->  {self.label}: {pct}% ({format_clock(done)} / {format_clock(self.total)})"
                f" | da chay {format_clock(elapsed)}")
        if pct < 100:
            line += f" | con khoang {format_clock(elapsed * (self.total - done) / done)}"
        self.log_cb(line)
        self.last_pct, self.last_time = pct, now
