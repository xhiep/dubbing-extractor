"""Virtualized CapCut-style multi-track timeline canvas widget."""
from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ..timeline.model import (
    MIN_SUBTITLE_DURATION_MS,
    Clip,
    Project,
    SubtitleItem,
    find_overlapping_clip_ids,
    find_red_clip_ids,
    format_ms_timecode,
)
from ..timeline.subtitles import find_overlapping_subtitle_ids
from ..timeline.peaks import slice_peaks
from ..timeline.redetect import MIN_RANGE_MS, range_from_drag
from ..timeline.snapping import collect_snap_points, snap_clip_move, snap_ms

HEADER_WIDTH = 118
RULER_HEIGHT = 28
TRACK_Y = {"V1": 34, "S1": 74, "A1": 116, "A2": 176}
TRACK_H = {"V1": 32, "S1": 34, "A1": 52, "A2": 66}
TRIM_HANDLE_PX = 7


def _ruler_step_ms(zoom: float) -> int:
    """Choose readable ruler tick interval based on pixels-per-ms zoom."""
    for step in (100, 250, 500, 1000, 2000, 5000, 10000, 15000, 30000, 60000):
        if step * zoom >= 78:
            return step
    return 60000


class TimelineCanvas(QWidget):
    """Paints only visible ruler ticks, waveforms, target windows, and clips."""

    selectionChanged = Signal(list)       # list[int] selected clip IDs
    subSelectionChanged = Signal(list)    # list[int] selected subtitle IDs
    playheadScrubbed = Signal(int)        # playhead ms
    zoomChanged = Signal(float)           # px per ms
    scrollRequested = Signal(int)         # scroll_ms
    clipsMoveCommitted = Signal(list, int)  # clip_ids, delta_ms
    clipTrimCommitted = Signal(int, int, int, int, int, int, int)  # id, old(s,ti,to), new(s,ti,to)
    liveClipUpdated = Signal(int)         # clip_id during drag
    subsMoveCommitted = Signal(list, int)   # sub_ids, delta_ms
    subTrimCommitted = Signal(int, int, int, int, int)  # id, old_s, old_e, new_s, new_e
    liveSubUpdated = Signal(int)          # sub_id during drag
    rangeSelected = Signal(int, int)      # Y2e-3: khoảng (start_ms, end_ms) chọn bằng Shift+kéo trên thước

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.project: Optional[Project] = None
        self.duration_ms: int = 10_000
        self.playhead_ms: int = 0
        self.scroll_ms: int = 0
        self.zoom: float = 0.09  # px per ms (~90 px/s)
        self.snap_enabled: bool = True

        self.selected_ids: set[int] = set()
        self.selected_sub_ids: set[int] = set()
        self.a1_peaks: np.ndarray | None = None
        self.peaks_loading = False  # True: đang tính sóng âm, vẽ khung xám (skeleton) thay vì để trống
        self.clip_peaks: dict[str, np.ndarray] = {}

        # Drag / trim / scrub state
        self._mode: str = ""  # "", "scrub", "move", "trim_l", "trim_r", "sub_move", "sub_trim_l", "sub_trim_r"
        self._drag_start_x: float = 0.0
        self._drag_clip_id: int = -1
        self._drag_initial: dict[int, tuple[int, int, int]] = {}  # id -> (start_ms, trim_in, trim_out)
        self._sub_drag_initial: dict[int, tuple[int, int]] = {}    # sub_id -> (start_ms, end_ms)
        self._snap_points: list[int] = []
        self._snap_guide_ms: int | None = None
        # U6d: chỉ xem (bản dở) — bấm vào clip/sub chỉ dời con trỏ, không kéo/cắt được.
        self.locked_sub_ids: set[int] = set()  # phụ đề của câu chưa có giọng
        # Y2e-3: vùng chọn cho 'Nhận diện lại' (Shift + kéo trên thước; Esc hoặc Shift+bấm để bỏ)
        self.range_sel: tuple[int, int] | None = None
        self._range_anchor_ms: int = 0
        self._range_points: list[int] = []

        self.setMinimumHeight(258)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    @property
    def is_dragging(self) -> bool:
        return bool(getattr(self, "_mode", ""))

    def set_project(self, project: Project | None, duration_ms: int) -> None:
        self.project = project
        self.duration_ms = max(1000, int(duration_ms))
        self.selected_ids = {cid for cid in self.selected_ids if project and project.dub_track.clip_by_id(cid)}
        self.selected_sub_ids = {sid for sid in self.selected_sub_ids if project and project.subtitle_by_id(sid)}
        self.update()

    def set_playhead(self, ms: int) -> None:
        self.playhead_ms = max(0, min(self.duration_ms, int(ms)))
        self.update()

    def set_scroll_ms(self, ms: int) -> None:
        self.scroll_ms = max(0, int(ms))
        self.update()

    def set_zoom(self, zoom: float, anchor_x: float | None = None) -> None:
        old_zoom = self.zoom
        new_zoom = max(0.008, min(0.8, float(zoom)))
        if abs(new_zoom - old_zoom) < 1e-6:
            return
        if anchor_x is not None and anchor_x > HEADER_WIDTH:
            anchor_ms = self.x_to_ms(anchor_x)
            self.zoom = new_zoom
            new_scroll = int(round(anchor_ms - (anchor_x - HEADER_WIDTH) / new_zoom))
            self.scroll_ms = max(0, new_scroll)
            self.scrollRequested.emit(self.scroll_ms)
        else:
            self.zoom = new_zoom
        self.zoomChanged.emit(self.zoom)
        self.update()

    def viewport_ms_span(self) -> tuple[int, int]:
        vis_w = max(1, self.width() - HEADER_WIDTH)
        start = max(0, self.scroll_ms)
        end = start + int(vis_w / max(self.zoom, 1e-4)) + 200
        return start, end

    def ms_to_x(self, ms: int) -> float:
        return HEADER_WIDTH + (ms - self.scroll_ms) * self.zoom

    def x_to_ms(self, x: float) -> int:
        return max(0, int(round(self.scroll_ms + (x - HEADER_WIDTH) / max(self.zoom, 1e-4))))

    def _clip_rect(self, clip: Clip) -> QRectF:
        x1 = self.ms_to_x(clip.start_ms)
        w = max(6.0, clip.duration_ms * self.zoom)
        return QRectF(x1, TRACK_Y["A2"] + 4, w, TRACK_H["A2"] - 8)

    def _sub_rect(self, sub: SubtitleItem) -> QRectF:
        return QRectF(
            self.ms_to_x(sub.start_ms),
            TRACK_Y["S1"] + 4,
            max(6.0, sub.duration_ms * self.zoom),
            TRACK_H["S1"] - 8,
        )

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#0d1522"))

        vis_start, vis_end = self.viewport_ms_span()

        # Track backgrounds & horizontal dividers
        for name, y in TRACK_Y.items():
            th = TRACK_H[name]
            bg = QColor("#111b2b") if name in ("V1", "A1") else QColor("#0f1826")
            p.fillRect(HEADER_WIDTH, y, max(0, w - HEADER_WIDTH), th, bg)
            p.setPen(QPen(QColor("#1e2d42"), 1))
            p.drawLine(0, y + th + 2, w, y + th + 2)

        # Clip painting region to timeline area right of header
        p.save()
        p.setClipRect(HEADER_WIDTH, 0, max(0, w - HEADER_WIDTH), h)

        self._paint_ruler(p, vis_start, vis_end, h)
        if self.project:
            self._paint_v1_scenes(p, vis_start, vis_end)
            self._paint_s1_targets(p, vis_start, vis_end)
            self._paint_a1_waveform(p, vis_start, vis_end)
            self._paint_a2_clips(p, vis_start, vis_end)
            self._paint_markers(p, vis_start, vis_end, h)

        self._paint_range(p, h)

        # Snap guide line
        if self._snap_guide_ms is not None:
            gx = int(round(self.ms_to_x(self._snap_guide_ms)))
            p.setPen(QPen(QColor("#5ce1e6"), 1, Qt.DashLine))
            p.drawLine(gx, RULER_HEIGHT, gx, h)

        # Playhead
        px = int(round(self.ms_to_x(self.playhead_ms)))
        if HEADER_WIDTH - 6 <= px <= w + 6:
            p.setPen(QPen(QColor("#ff6b4a"), 2))
            p.drawLine(px, RULER_HEIGHT, px, h)
            head = QPolygonF([QPointF(px - 6, 4), QPointF(px + 6, 4), QPointF(px + 6, 15), QPointF(px, 23), QPointF(px - 6, 15)])
            p.setBrush(QColor("#ff6b4a"))
            p.setPen(Qt.NoPen)
            p.drawPolygon(head)

        p.restore()

        # Track headers column (drawn over left edge so scrolled clips slide cleanly underneath)
        p.fillRect(0, 0, HEADER_WIDTH, h, QColor("#131f31"))
        p.setPen(QPen(QColor("#263850"), 1))
        p.drawLine(HEADER_WIDTH - 1, 0, HEADER_WIDTH - 1, h)
        p.setFont(QFont("Consolas", 9))
        p.setPen(QColor("#8aa0bc"))
        p.drawText(10, 19, f"{int(round(self.zoom * 1000))} px/s")
        track_labels = (
            ("V1", "V1 · Video"),
            ("S1", "S1 · Phụ đề"),
            ("A1", "A1 · Audio gốc"),
            ("A2", "A2 · Lồng tiếng"),
        )
        p.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        for key, title in track_labels:
            y = TRACK_Y[key]
            th = TRACK_H[key]
            p.setPen(QColor("#c7d6ea") if key == "A2" else QColor("#8ea3be"))
            p.drawText(10, y + th // 2 + 4, title)
            if key == "A2" and self.project:
                t = self.project.dub_track
                badges = []
                if t.mute:
                    badges.append("MUTE")
                if t.solo:
                    badges.append("SOLO")
                if badges:
                    p.setPen(QColor("#f59e0b"))
                    p.setFont(QFont("Segoe UI", 7, QFont.Bold))
                    p.drawText(10, y + th - 6, " · ".join(badges))
                    p.setFont(QFont("Segoe UI", 9, QFont.DemiBold))

    def _paint_ruler(self, p: QPainter, vis_start: int, vis_end: int, h: int) -> None:
        p.fillRect(HEADER_WIDTH, 0, self.width() - HEADER_WIDTH, RULER_HEIGHT, QColor("#121d2d"))
        p.setPen(QPen(QColor("#263850"), 1))
        p.drawLine(HEADER_WIDTH, RULER_HEIGHT, self.width(), RULER_HEIGHT)
        step = _ruler_step_ms(self.zoom)
        first = (vis_start // step) * step
        p.setFont(QFont("Consolas", 8))
        for ms in range(first, min(self.duration_ms + step, vis_end + step), step):
            x = int(round(self.ms_to_x(ms)))
            p.setPen(QPen(QColor("#203047"), 1))
            p.drawLine(x, RULER_HEIGHT, x, h)
            p.setPen(QPen(QColor("#4f6785"), 1))
            p.drawLine(x, 16, x, RULER_HEIGHT)
            p.setPen(QColor("#9eb2cb"))
            p.drawText(x + 4, 14, format_ms_timecode(ms)[:-4] if step >= 1000 else format_ms_timecode(ms))

    def _paint_v1_scenes(self, p: QPainter, vis_start: int, vis_end: int) -> None:
        y = TRACK_Y["V1"] + 4
        th = TRACK_H["V1"] - 8
        v_end_x = min(self.width(), int(round(self.ms_to_x(self.duration_ms))))
        if v_end_x > HEADER_WIDTH:
            p.fillRect(QRectF(HEADER_WIDTH, y, v_end_x - HEADER_WIDTH, th), QColor("#1a2940"))
        p.setPen(QPen(QColor("#52749e"), 1, Qt.DashLine))
        for cut in self.project.scene_cuts:
            if vis_start <= cut <= vis_end:
                cx = int(round(self.ms_to_x(cut)))
                p.drawLine(cx, y, cx, y + th)

    def _paint_s1_targets(self, p: QPainter, vis_start: int, vis_end: int) -> None:
        p.setFont(QFont("Segoe UI", 8))
        subs = self.project.subtitles
        overlap_ids = find_overlapping_subtitle_ids(subs)
        for sub in subs:
            if sub.end_ms < vis_start or sub.start_ms > vis_end:
                continue
            rect = self._sub_rect(sub)
            is_sel = sub.id in self.selected_sub_ids
            is_overlap = sub.id in overlap_ids
            if is_overlap:
                fill = QColor(99, 76, 29, 190)
                border = QColor("#ffd60a")
            else:
                fill = QColor(42, 92, 138, 165)
                border = QColor("#5ba4e5")
            if is_sel:
                border = QColor("#ffffff")
            p.setBrush(fill)
            p.setPen(QPen(border, 2 if is_sel else 1))
            p.drawRoundedRect(rect, 5, 5)
            if rect.width() > 26:
                p.setPen(QColor("#eef6ff") if is_sel else QColor("#d0e2f5"))
                p.drawText(rect.adjusted(6, 2, -6, -2), Qt.AlignVCenter | Qt.AlignLeft, sub.text)
            if is_sel and rect.width() > 16:
                p.fillRect(QRectF(rect.left(), rect.top() + 3, 4, rect.height() - 6), QColor("#ffffff"))
                p.fillRect(QRectF(rect.right() - 4, rect.top() + 3, 4, rect.height() - 6), QColor("#ffffff"))

    def _paint_skeleton(self, p: QPainter, y: float, h: float) -> None:
        """Các thanh xám bo tròn ở chỗ sóng âm chưa tính xong."""
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 28))
        width = self.width() - HEADER_WIDTH - 16
        for i in range(2):
            bar_h = min(10.0, h / 4)
            bar_w = width * (1.0 if i == 0 else 0.6)
            p.drawRoundedRect(QRectF(HEADER_WIDTH + 8, y + h * (0.3 + i * 0.3), bar_w, bar_h), bar_h / 2, bar_h / 2)
        p.setBrush(Qt.NoBrush)

    def _paint_a1_waveform(self, p: QPainter, vis_start: int, vis_end: int) -> None:
        if self.a1_peaks is None or len(self.a1_peaks) == 0:
            if self.peaks_loading:
                self._paint_skeleton(p, TRACK_Y["A1"], TRACK_H["A1"])
            return
        y = TRACK_Y["A1"]
        th = TRACK_H["A1"]
        mid_y = y + th / 2.0
        amp = (th / 2.0 - 4.0) * max(0.15, min(1.0, self.project.source_volume if self.project else 1.0))
        vis_px = max(1, int(min(self.width() - HEADER_WIDTH, (vis_end - vis_start) * self.zoom)))
        bins = slice_peaks(self.a1_peaks, vis_start, vis_end, target_bins=max(1, vis_px // 2))
        if len(bins) == 0:
            return
        x0 = self.ms_to_x(vis_start)
        dx = ((vis_end - vis_start) * self.zoom) / max(1, len(bins))
        color = QColor("#4d7ba8") if (not self.project or self.project.source_volume > 0) else QColor("#324559")
        p.setPen(QPen(color, 1))
        for i, (mn, mx) in enumerate(bins):
            x = int(round(x0 + i * dx))
            if x < HEADER_WIDTH:
                continue
            y1 = int(round(mid_y - float(mx) * amp))
            y2 = int(round(mid_y - float(mn) * amp))
            p.drawLine(x, y1, x, max(y1 + 1, y2))

    def _paint_a2_clips(self, p: QPainter, vis_start: int, vis_end: int) -> None:
        clips = self.project.dub_track.clips
        overlap_ids = find_overlapping_clip_ids(clips)
        red_ids = find_red_clip_ids(clips)
        track_muted = self.project.dub_track.mute

        for clip in clips:
            if clip.end_ms < vis_start or clip.start_ms > vis_end:
                continue
            rect = self._clip_rect(clip)
            is_sel = clip.id in self.selected_ids
            is_red = clip.id in red_ids
            is_yellow = clip.id in overlap_ids

            if clip.mute or track_muted:
                fill = QColor("#3e3139")
                border = QColor("#8e5a63")
            elif is_red:
                fill = QColor("#7a242d")
                border = QColor("#ff453a")
            elif is_yellow:
                fill = QColor("#634c1d")
                border = QColor("#ffd60a")
            else:
                fill = QColor("#175680")
                border = QColor("#3ea8f4")

            if is_sel:
                border = QColor("#ffffff")

            p.setRenderHint(QPainter.Antialiasing, True)
            p.setBrush(fill)
            p.setPen(QPen(border, 2 if is_sel else 1))
            p.drawRoundedRect(rect, 8, 8)
            # Subtle Liquid Glass specular top rim
            if rect.width() > 14:
                p.setPen(QPen(QColor(255, 255, 255, 68), 1))
                p.drawLine(QPointF(rect.left() + 6, rect.top() + 1.2), QPointF(rect.right() - 6, rect.top() + 1.2))
            p.setRenderHint(QPainter.Antialiasing, False)

            # Clip waveform peaks inside visible portion of clip
            peaks = self.clip_peaks.get(clip.raw_audio)
            if peaks is not None and len(peaks) > 0 and rect.width() > 14:
                c_vis_start = max(clip.start_ms, vis_start)
                c_vis_end = min(clip.end_ms, vis_end)
                raw_s = clip.trim_in_ms + int(round((c_vis_start - clip.start_ms) * clip.speed))
                raw_e = clip.trim_in_ms + int(round((c_vis_end - clip.start_ms) * clip.speed))
                px_span = max(1, int((c_vis_end - c_vis_start) * self.zoom))
                bins = slice_peaks(peaks, raw_s, raw_e, target_bins=max(1, px_span // 2))
                if len(bins) > 0:
                    wx0 = self.ms_to_x(c_vis_start)
                    dx = ((c_vis_end - c_vis_start) * self.zoom) / max(1, len(bins))
                    mid_y = rect.center().y() + 6
                    amp = rect.height() * 0.30
                    p.setPen(QPen(QColor(225, 243, 255, 110), 1))
                    for i, (mn, mx) in enumerate(bins):
                        wx = int(round(wx0 + i * dx))
                        if wx <= rect.left() + 2 or wx >= rect.right() - 2:
                            continue
                        p.drawLine(wx, int(mid_y - float(mx) * amp), wx, int(mid_y - float(mn) * amp))

            # Text + speed badge
            if rect.width() > 26:
                p.setFont(QFont("Segoe UI", 8, QFont.DemiBold))
                p.setPen(QColor("#eef6ff"))
                badge = f"{clip.speed:.2f}x · " if abs(clip.speed - 1.0) >= 0.02 else ""
                label = f"#{clip.id} · {badge}{clip.text}".strip()
                p.drawText(rect.adjusted(6, 3, -6, -3), Qt.AlignTop | Qt.AlignLeft, label)
                if clip.speed_warning and rect.width() > 54:
                    p.setPen(QColor("#fbbf24"))
                    p.setFont(QFont("Consolas", 7, QFont.Bold))
                    p.drawText(rect.adjusted(6, 0, -6, -4), Qt.AlignBottom | Qt.AlignRight, f"! {clip.speed:.2f}x")

            # Trim handles on selected clip
            if is_sel and rect.width() > 16:
                p.fillRect(QRectF(rect.left(), rect.top() + 4, 4, rect.height() - 8), QColor("#ffffff"))
                p.fillRect(QRectF(rect.right() - 4, rect.top() + 4, 4, rect.height() - 8), QColor("#ffffff"))

    def _paint_markers(self, p: QPainter, vis_start: int, vis_end: int, h: int) -> None:
        for m in self.project.markers:
            if vis_start <= m.time_ms <= vis_end:
                mx = int(round(self.ms_to_x(m.time_ms)))
                p.setPen(QPen(QColor("#38bdf8"), 1, Qt.DotLine))
                p.drawLine(mx, RULER_HEIGHT, mx, h)
                p.setBrush(QColor("#38bdf8"))
                p.setPen(Qt.NoPen)
                p.drawRect(mx - 4, RULER_HEIGHT - 8, 8, 8)

    # --- Y2e-3: chọn khoảng bằng Shift + kéo trên thước ---
    def clear_range(self) -> None:
        if self.range_sel is not None:
            self.range_sel = None
            self.update()

    def _range_threshold_ms(self) -> int:
        return max(20, int(round(9.0 / max(self.zoom, 1e-4)))) if self.snap_enabled else 0

    def _begin_range(self, x: float) -> None:
        self._mode = "range"
        self._range_anchor_ms = self.x_to_ms(x)
        self._range_points = collect_snap_points(self.project, self.playhead_ms) if self.project else []
        self.range_sel = None
        self.update()

    def _drag_range(self, x: float) -> None:
        start, end = range_from_drag(
            self._range_anchor_ms, self.x_to_ms(x), self.duration_ms, self._range_points, self._range_threshold_ms()
        )
        sel = (start, end) if end > start else None
        if sel != self.range_sel:
            self.range_sel = sel
            self.update()

    def _finish_range(self) -> None:
        if self.range_sel is not None and self.range_sel[1] - self.range_sel[0] < MIN_RANGE_MS:
            self.range_sel = None  # kéo quá ngắn (hoặc chỉ Shift+bấm) = bỏ vùng chọn
        self.update()
        if self.range_sel is not None:
            self.rangeSelected.emit(self.range_sel[0], self.range_sel[1])

    def _paint_range(self, p: QPainter, h: int) -> None:
        if self.range_sel is None:
            return
        x0 = int(round(self.ms_to_x(self.range_sel[0])))
        x1 = int(round(self.ms_to_x(self.range_sel[1])))
        p.fillRect(x0, 0, max(1, x1 - x0), h, QColor(92, 225, 230, 38))
        p.setPen(QPen(QColor("#5ce1e6"), 1))
        p.drawLine(x0, 0, x0, h)
        p.drawLine(x1, 0, x1, h)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self.range_sel is not None and not self._mode:
            self.clear_range()
            event.accept()
            return
        super().keyPressEvent(event)

    # --- Mouse & Wheel Interactions ---
    def _hit_test(self, pos: QPointF) -> tuple[str, int]:
        if pos.x() < HEADER_WIDTH:
            return "", -1
        if pos.y() <= RULER_HEIGHT:
            return "scrub", -1
        if not self.project:
            return "scrub", -1
        for sub in reversed(self.project.subtitles):
            rect = self._sub_rect(sub)
            if rect.adjusted(-3, 0, 3, 0).contains(pos):
                if abs(pos.x() - rect.left()) <= TRIM_HANDLE_PX and rect.width() > 16:
                    return "sub_trim_l", sub.id
                if abs(pos.x() - rect.right()) <= TRIM_HANDLE_PX and rect.width() > 16:
                    return "sub_trim_r", sub.id
                return "sub_move", sub.id
        for clip in reversed(self.project.dub_track.clips):
            rect = self._clip_rect(clip)
            if rect.adjusted(-3, 0, 3, 0).contains(pos):
                if abs(pos.x() - rect.left()) <= TRIM_HANDLE_PX and rect.width() > 16:
                    return "trim_l", clip.id
                if abs(pos.x() - rect.right()) <= TRIM_HANDLE_PX and rect.width() > 16:
                    return "trim_r", clip.id
                return "move", clip.id
        return "scrub", -1

    def mousePressEvent(self, event) -> None:
        self.setFocus()
        if event.button() != Qt.LeftButton:
            return
        mode, item_id = self._hit_test(event.position())
        if mode.startswith("sub_") and item_id in self.locked_sub_ids:
            mode, item_id = "scrub", -1
        self._mode = mode
        self._drag_start_x = event.position().x()
        self._drag_clip_id = item_id
        self._snap_guide_ms = None

        if mode == "scrub" and event.position().y() <= RULER_HEIGHT and (event.modifiers() & Qt.ShiftModifier):
            self._begin_range(event.position().x())
            return

        if mode == "scrub":
            ms = self.x_to_ms(event.position().x())
            self.set_playhead(ms)
            self.playheadScrubbed.emit(self.playhead_ms)
            return

        if not self.project or item_id < 0:
            return

        if mode.startswith("sub_"):
            if self.selected_ids:
                self.selected_ids.clear()
                self.selectionChanged.emit([])
            if mode == "sub_move":
                if event.modifiers() & Qt.ControlModifier:
                    if item_id in self.selected_sub_ids:
                        self.selected_sub_ids.remove(item_id)
                    else:
                        self.selected_sub_ids.add(item_id)
                elif item_id not in self.selected_sub_ids:
                    self.selected_sub_ids = {item_id}
                self.subSelectionChanged.emit(sorted(self.selected_sub_ids))
                self._sub_drag_initial = {
                    sid: (s.start_ms, s.end_ms)
                    for sid in self.selected_sub_ids
                    if (s := self.project.subtitle_by_id(sid)) is not None
                }
                self._snap_points = collect_snap_points(
                    self.project, self.playhead_ms, exclude_subtitle_ids=set(self.selected_sub_ids)
                )
            else:
                self.selected_sub_ids = {item_id}
                self.subSelectionChanged.emit([item_id])
                s = self.project.subtitle_by_id(item_id)
                if s:
                    self._sub_drag_initial = {item_id: (s.start_ms, s.end_ms)}
                    self._snap_points = collect_snap_points(
                        self.project, self.playhead_ms, exclude_subtitle_ids={item_id}
                    )
            self.update()
            return

        if self.selected_sub_ids:
            self.selected_sub_ids.clear()
            self.subSelectionChanged.emit([])

        if mode == "move":
            if event.modifiers() & Qt.ControlModifier:
                if item_id in self.selected_ids:
                    self.selected_ids.remove(item_id)
                else:
                    self.selected_ids.add(item_id)
            elif item_id not in self.selected_ids:
                self.selected_ids = {item_id}
            self.selectionChanged.emit(sorted(self.selected_ids))
            self._drag_initial = {
                cid: (c.start_ms, c.trim_in_ms, c.trim_out_ms)
                for cid in self.selected_ids
                if (c := self.project.dub_track.clip_by_id(cid)) is not None
            }
            exclude = set(self.selected_ids)
            self._snap_points = collect_snap_points(self.project, self.playhead_ms, exclude)
        else:
            self.selected_ids = {item_id}
            self.selectionChanged.emit([item_id])
            c = self.project.dub_track.clip_by_id(item_id)
            if c:
                self._drag_initial = {item_id: (c.start_ms, c.trim_in_ms, c.trim_out_ms)}
                self._snap_points = collect_snap_points(self.project, self.playhead_ms, {item_id})
        self.update()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if not self._mode:
            mode, _ = self._hit_test(pos)
            self.setCursor(
                Qt.SizeHorCursor if mode in ("trim_l", "trim_r", "sub_trim_l", "sub_trim_r") else Qt.ArrowCursor
            )
            return

        if not (event.buttons() & Qt.LeftButton):
            return

        if self._mode == "range":
            self._drag_range(pos.x())
            return

        if self._mode == "scrub":
            ms = self.x_to_ms(pos.x())
            self.set_playhead(ms)
            self.playheadScrubbed.emit(self.playhead_ms)
            return

        if not self.project:
            return

        delta_ms = int(round((pos.x() - self._drag_start_x) / max(self.zoom, 1e-4)))
        thresh_ms = max(20, int(round(9.0 / max(self.zoom, 1e-4))))

        if self._mode.startswith("sub_"):
            if self._drag_clip_id not in self._sub_drag_initial:
                return
            if self._mode == "sub_move":
                anchor_id = self._drag_clip_id
                orig_s, orig_e = self._sub_drag_initial[anchor_id]
                anchor_dur = max(MIN_SUBTITLE_DURATION_MS, orig_e - orig_s)
                candidate_s = max(0, orig_s + delta_ms)
                if self.snap_enabled:
                    snapped_s, guide = snap_clip_move(candidate_s, anchor_dur, self._snap_points, thresh_ms)
                    self._snap_guide_ms = guide
                    eff_delta = snapped_s - orig_s
                else:
                    self._snap_guide_ms = None
                    eff_delta = candidate_s - orig_s

                min_orig = min(v[0] for v in self._sub_drag_initial.values())
                eff_delta = max(-min_orig, eff_delta)
                for sid, (s0, e0) in self._sub_drag_initial.items():
                    sub = self.project.subtitle_by_id(sid)
                    if sub:
                        dur = max(MIN_SUBTITLE_DURATION_MS, e0 - s0)
                        sub.start_ms = s0 + eff_delta
                        sub.end_ms = sub.start_ms + dur
                self.liveSubUpdated.emit(anchor_id)
                self.update()
                return

            sub = self.project.subtitle_by_id(self._drag_clip_id)
            if not sub:
                return
            s0, e0 = self._sub_drag_initial[self._drag_clip_id]
            sub.start_ms, sub.end_ms = s0, e0

            from ..timeline.commands import compute_sub_trim_left, compute_sub_trim_right

            if self._mode == "sub_trim_l":
                target_s = max(0, s0 + delta_ms)
                if self.snap_enabled:
                    snapped = snap_ms(target_s, self._snap_points, thresh_ms)
                    self._snap_guide_ms = snapped if snapped != target_s else None
                    target_s = snapped
                ns, ne = compute_sub_trim_left(self.project, sub, target_s, prevent_overlap=True)
                sub.start_ms, sub.end_ms = ns, ne
            elif self._mode == "sub_trim_r":
                target_e = max(s0 + MIN_SUBTITLE_DURATION_MS, e0 + delta_ms)
                if self.snap_enabled:
                    snapped = snap_ms(target_e, self._snap_points, thresh_ms)
                    self._snap_guide_ms = snapped if snapped != target_e else None
                    target_e = snapped
                ns, ne = compute_sub_trim_right(self.project, sub, target_e, prevent_overlap=True)
                sub.start_ms, sub.end_ms = ns, ne

            self.liveSubUpdated.emit(sub.id)
            self.update()
            return

        if self._drag_clip_id not in self._drag_initial:
            return

        if self._mode == "move":
            anchor_id = self._drag_clip_id
            orig_s, _, _ = self._drag_initial[anchor_id]
            anchor = self.project.dub_track.clip_by_id(anchor_id)
            if not anchor:
                return
            candidate_s = max(0, orig_s + delta_ms)
            if self.snap_enabled:
                snapped_s, guide = snap_clip_move(candidate_s, anchor.duration_ms, self._snap_points, thresh_ms)
                self._snap_guide_ms = guide
                eff_delta = snapped_s - orig_s
            else:
                self._snap_guide_ms = None
                eff_delta = candidate_s - orig_s

            min_orig = min(v[0] for v in self._drag_initial.values())
            eff_delta = max(-min_orig, eff_delta)
            for cid, (s0, _, _) in self._drag_initial.items():
                clip = self.project.dub_track.clip_by_id(cid)
                if clip:
                    clip.start_ms = s0 + eff_delta
            self.liveClipUpdated.emit(anchor_id)
            self.update()
            return

        clip = self.project.dub_track.clip_by_id(self._drag_clip_id)
        if not clip:
            return
        s0, ti0, to0 = self._drag_initial[self._drag_clip_id]
        # Temporarily restore baseline before computing trim
        clip.start_ms, clip.trim_in_ms, clip.trim_out_ms = s0, ti0, to0

        from ..timeline.commands import compute_trim_left, compute_trim_right

        if self._mode == "trim_l":
            target_s = max(0, s0 + delta_ms)
            if self.snap_enabled:
                snapped = snap_ms(target_s, self._snap_points, thresh_ms)
                self._snap_guide_ms = snapped if snapped != target_s else None
                target_s = snapped
            ns, nti, nto = compute_trim_left(clip, target_s)
            clip.start_ms, clip.trim_in_ms, clip.trim_out_ms = ns, nti, nto
        elif self._mode == "trim_r":
            orig_end = s0 + clip.duration_ms
            target_e = max(s0 + 40, orig_end + delta_ms)
            if self.snap_enabled:
                snapped = snap_ms(target_e, self._snap_points, thresh_ms)
                self._snap_guide_ms = snapped if snapped != target_e else None
                target_e = snapped
            ns, nti, nto = compute_trim_right(clip, target_e)
            clip.start_ms, clip.trim_in_ms, clip.trim_out_ms = ns, nti, nto

        self.liveClipUpdated.emit(clip.id)
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if not self._mode:
            return
        mode = self._mode
        self._mode = ""
        self._snap_guide_ms = None
        if mode == "range":
            self._finish_range()
            return
        if not self.project:
            self.update()
            return

        if mode.startswith("sub_"):
            if not self._sub_drag_initial:
                self.update()
                return
            if mode == "sub_move":
                anchor = self.project.subtitle_by_id(self._drag_clip_id)
                if anchor and self._drag_clip_id in self._sub_drag_initial:
                    orig_s = self._sub_drag_initial[self._drag_clip_id][0]
                    delta = anchor.start_ms - orig_s
                    for sid, (s0, e0) in self._sub_drag_initial.items():
                        if (s := self.project.subtitle_by_id(sid)) is not None:
                            s.start_ms, s.end_ms = s0, e0
                    if delta != 0:
                        self.subsMoveCommitted.emit(list(self._sub_drag_initial.keys()), delta)
            elif mode in ("sub_trim_l", "sub_trim_r"):
                sub = self.project.subtitle_by_id(self._drag_clip_id)
                if sub and self._drag_clip_id in self._sub_drag_initial:
                    s0, e0 = self._sub_drag_initial[self._drag_clip_id]
                    ns, ne = sub.start_ms, sub.end_ms
                    sub.start_ms, sub.end_ms = s0, e0
                    if (ns, ne) != (s0, e0):
                        self.subTrimCommitted.emit(sub.id, s0, e0, ns, ne)
            self._sub_drag_initial.clear()
            self.update()
            return

        if not self._drag_initial:
            self.update()
            return

        if mode == "move":
            anchor = self.project.dub_track.clip_by_id(self._drag_clip_id)
            if anchor and self._drag_clip_id in self._drag_initial:
                orig_s = self._drag_initial[self._drag_clip_id][0]
                delta = anchor.start_ms - orig_s
                # Restore before issuing command so CommandStack records clean before/after
                for cid, (s0, _, _) in self._drag_initial.items():
                    if (c := self.project.dub_track.clip_by_id(cid)) is not None:
                        c.start_ms = s0
                if delta != 0:
                    self.clipsMoveCommitted.emit(list(self._drag_initial.keys()), delta)
        elif mode in ("trim_l", "trim_r"):
            clip = self.project.dub_track.clip_by_id(self._drag_clip_id)
            if clip and self._drag_clip_id in self._drag_initial:
                s0, ti0, to0 = self._drag_initial[self._drag_clip_id]
                ns, nti, nto = clip.start_ms, clip.trim_in_ms, clip.trim_out_ms
                clip.start_ms, clip.trim_in_ms, clip.trim_out_ms = s0, ti0, to0
                if (ns, nti, nto) != (s0, ti0, to0):
                    self.clipTrimCommitted.emit(clip.id, s0, ti0, to0, ns, nti, nto)

        self._drag_initial.clear()
        self.update()

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y() or event.angleDelta().x()
        if event.modifiers() & Qt.ControlModifier:
            factor = 1.18 if delta > 0 else 0.85
            self.set_zoom(self.zoom * factor, anchor_x=event.position().x())
            event.accept()
            return
        step_ms = int(round(max(200, 120 / max(self.zoom, 1e-4))))
        new_scroll = max(0, min(self.duration_ms, self.scroll_ms - (step_ms if delta > 0 else -step_ms)))
        self.scroll_ms = new_scroll
        self.scrollRequested.emit(self.scroll_ms)
        self.update()
        event.accept()
