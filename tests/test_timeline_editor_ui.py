import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from src.views.timeline_editor import TimelineEditor


class TimelineEditorUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_300_clip_16min_load_paint_edit_undo_autofit(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job"
            (job / "dub_segments").mkdir(parents=True)
            entries = [
                {
                    "id": i + 1,
                    "start": i * 3.1,
                    "end": i * 3.1 + 2.0,
                    "text": f"Cụm thoại số {i + 1}",
                    "audio": f"seg_{i + 1:04d}.wav",
                    "raw_audio": f"seg_{i + 1:04d}_raw.wav",
                    "raw_duration": 2.8 if i % 10 == 0 else 1.8,
                    "duration": 2.0,
                }
                for i in range(300)
            ]
            json_path = job / "dub_timeline.json"
            json_path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": entries}), encoding="utf-8")

            editor = TimelineEditor({})
            editor.resize(1200, 720)
            editor.load_path(json_path)
            if editor._prep_worker:
                editor._prep_worker.cancel()

            self.assertIsNotNone(editor.project)
            self.assertTrue(json_path.with_suffix(".json.bak").exists())
            self.assertEqual(editor.clip_model.rowCount(), 300)

            # Virtualized paint benchmark on 300-clip 16-min timeline (target <16ms for 60fps)
            img = QImage(QSize(1180, 260), QImage.Format_ARGB32)
            editor.canvas.resize(1180, 260)
            t0 = time.perf_counter()
            for _ in range(10):
                editor.canvas.render(img)
            per_frame_ms = (time.perf_counter() - t0) * 100.0
            self.assertLess(per_frame_ms, 25.0)

            # Zoom + scroll
            editor.canvas.set_zoom(0.25, anchor_x=500)
            editor.canvas.set_scroll_ms(120_000)

            # Move + split + delete + autofit + undo/redo
            editor._commit_move([1], 350)
            self.assertEqual(editor.project.dub_track.clip_by_id(1).start_ms, 350)
            editor.undo()
            self.assertEqual(editor.project.dub_track.clip_by_id(1).start_ms, 0)
            editor.redo()
            self.assertEqual(editor.project.dub_track.clip_by_id(1).start_ms, 350)

            editor.playback.seek(900)
            editor.canvas.selected_ids = {1}
            editor.split_at_playhead()
            self.assertEqual(len(editor.project.dub_track.clips), 301)
            editor.undo()
            self.assertEqual(len(editor.project.dub_track.clips), 300)

            editor.autofit_all()
            self.assertIn("Auto-fit xong", editor.status.text())
            editor.only_issues_chk.setChecked(True)
            self.assertLess(editor.clip_model.rowCount(), 300)

            editor.add_marker()
            self.assertEqual(len(editor.project.markers), 1)
            editor.playback.stop()
            editor.deleteLater()
            self.app.processEvents()


    def test_subtitle_overlay_follows_subtitles_and_keeps_target_and_autofit_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job"
            (job / "dub_segments").mkdir(parents=True)
            entries = [
                {
                    "id": 1, "start": 1.0, "end": 2.0, "text": "Xin chào",
                    "audio": "seg_0001.wav", "raw_audio": "seg_0001_raw.wav",
                    "raw_duration": 1.4, "duration": 1.0,
                },
                {
                    "id": 2, "start": 4.0, "end": 5.0, "text": "Câu hai",
                    "audio": "seg_0002.wav", "raw_audio": "seg_0002_raw.wav",
                    "raw_duration": 0.9, "duration": 1.0,
                },
            ]
            json_path = job / "dub_timeline.json"
            json_path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": entries}), encoding="utf-8")

            editor = TimelineEditor({})
            editor.resize(1200, 720)
            editor.show()
            editor.load_path(json_path)
            if editor._prep_worker:
                editor._prep_worker.cancel()

            self.assertEqual(editor.show_sub_chk.text(), "Hiện phụ đề")
            self.assertTrue(editor.show_sub_chk.isChecked())

            editor._on_playback_pos(500)
            self.assertFalse(editor.sub_overlay.isVisible())
            editor._on_playback_pos(1500)
            self.assertTrue(editor.sub_overlay.isVisible())
            self.assertEqual(editor.sub_overlay.text(), "Xin chào")

            # Check initial red clip count ("Chỉ cụm lệch")
            editor.only_issues_chk.setChecked(True)
            issues_before = editor.clip_model.rowCount()
            self.assertEqual(issues_before, 1)  # clip #1 has 1.4x speed warning

            # Edit subtitle display window & text in Subtitle inspector (S1)
            editor.canvas.selected_ids = {1}
            editor._on_canvas_selection([1])
            editor.sub_start_spin.setValue(2.0)
            editor.sub_end_spin.setValue(2.8)
            editor.sub_text_edit.setPlainText("Chào bạn mới")

            sub1 = editor.project.subtitle_by_id(1)
            clip1 = editor.project.dub_track.clip_by_id(1)
            self.assertEqual((sub1.start_ms, sub1.end_ms, sub1.text), (2000, 2800, "Chào bạn mới"))
            # Linked Clip.text syncs, while Clip.start_ms and Clip.target_* stay untouched!
            self.assertEqual(clip1.text, "Chào bạn mới")
            self.assertEqual((clip1.start_ms, clip1.target_start_ms, clip1.target_end_ms), (1000, 1000, 2000))
            self.assertEqual(editor.clip_model.rowCount(), issues_before)

            # Overlay follows SubtitleItem, not Clip.target_*
            editor._on_playback_pos(1500)
            self.assertFalse(editor.sub_overlay.isVisible())
            editor._on_playback_pos(2200)
            self.assertTrue(editor.sub_overlay.isVisible())
            self.assertEqual(editor.sub_overlay.text(), "Chào bạn mới")

            # Moving S1 sub does NOT move A2 clip; moving A2 clip does NOT move S1 sub
            editor._commit_sub_move([2], 400)
            self.assertEqual((editor.project.subtitle_by_id(2).start_ms, editor.project.subtitle_by_id(2).end_ms), (4400, 5400))
            self.assertEqual(editor.project.dub_track.clip_by_id(2).start_ms, 4000)

            editor._commit_move([2], 300)
            self.assertEqual(editor.project.dub_track.clip_by_id(2).start_ms, 4300)
            self.assertEqual((editor.project.subtitle_by_id(2).start_ms, editor.project.subtitle_by_id(2).end_ms), (4400, 5400))

            # Auto-fit still uses Clip.target_* [1000, 2000] and leaves edited S1 untouched
            editor.autofit_all()
            self.assertEqual((sub1.start_ms, sub1.end_ms), (2000, 2800))
            self.assertLessEqual(clip1.end_ms, 2800)

            # Font size scales when video_widget resizes & style updates work
            self.app.processEvents()
            editor.video_widget.setFixedHeight(200)
            self.app.processEvents()
            editor._layout_sub_overlay()
            small_px = editor.sub_overlay.font().pixelSize()
            editor.resize(1400, 960)
            editor.video_widget.setFixedHeight(480)
            self.app.processEvents()
            editor._layout_sub_overlay()
            large_px = editor.sub_overlay.font().pixelSize()
            self.assertGreater(large_px, small_px)

            editor.set_subtitle_style(font_scale=1.5, margin_px=20)
            self.assertGreater(editor.sub_overlay.font().pixelSize(), large_px)

            # Toggle off hides overlay
            editor.show_sub_chk.setChecked(False)
            self.assertFalse(editor.sub_overlay.isVisible())

            editor.playback.stop()
            editor.deleteLater()
            self.app.processEvents()


    def test_s1_split_delete_list_edit_and_preview_style_sync(self):
        from src.qt_app import StudioWindow

        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job"
            (job / "dub_segments").mkdir(parents=True)
            entries = [
                {
                    "id": 1, "start": 1.0, "end": 3.0, "text": "Câu gốc",
                    "audio": "seg_0001.wav", "raw_audio": "seg_0001_raw.wav",
                    "raw_duration": 1.5, "duration": 2.0,
                }
            ]
            json_path = job / "dub_timeline.json"
            json_path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": entries}), encoding="utf-8")

            from unittest.mock import patch
            with patch("src.qt_app.load_app_config", return_value={}):
                win = StudioWindow()
            ed = win.timeline_editor
            ed.resize(1200, 720)
            ed.show()
            ed.load_path(json_path)
            if ed._prep_worker:
                ed._prep_worker.cancel()

            # Sync style from tab "Xem trước"
            win.preview_font_scale.setValue(1.4)
            self.assertAlmostEqual(ed._sub_font_scale, 1.4, places=2)

            # Edit text via left list model -> updates Clip.text, S1 SubtitleItem.text, and overlay
            idx0 = ed.clip_model.index(0, 0)
            self.assertTrue(ed.clip_model.setData(idx0, "Sửa từ danh sách"))
            ed.playback.seek(1500)
            ed._on_playback_pos(1500)
            self.assertEqual(ed.project.subtitle_by_id(1).text, "Sửa từ danh sách")
            self.assertEqual(ed.sub_overlay.text(), "Sửa từ danh sách")

            # Trim, split, delete on S1 + undo
            ed._commit_sub_trim(1, 1000, 3000, 1200, 2800)
            self.assertEqual((ed.project.subtitle_by_id(1).start_ms, ed.project.subtitle_by_id(1).end_ms), (1200, 2800))
            ed.undo()
            self.assertEqual((ed.project.subtitle_by_id(1).start_ms, ed.project.subtitle_by_id(1).end_ms), (1000, 3000))

            ed.canvas.selected_ids.clear()
            ed.canvas.selected_sub_ids = {1}
            ed.playback.seek(2000)
            ed.split_at_playhead()
            self.assertEqual(len(ed.project.subtitles), 2)
            ed.undo()
            self.assertEqual(len(ed.project.subtitles), 1)

            ed.canvas.selected_sub_ids = {1}
            ed.delete_selected()
            self.assertEqual(len(ed.project.subtitles), 0)
            ed.undo()
            self.assertEqual(len(ed.project.subtitles), 1)

            ed.playback.unload()
            win.deleteLater()
            self.app.processEvents()

    def test_canvas_s1_mouse_drag_does_not_affect_a2_and_vice_versa(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from src.views.timeline_canvas import TRACK_H, TRACK_Y

        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job"
            (job / "dub_segments").mkdir(parents=True)
            entries = [
                {
                    "id": 1, "start": 1.0, "end": 3.0, "text": "Sub S1",
                    "audio": "seg_0001.wav", "raw_audio": "seg_0001_raw.wav",
                    "raw_duration": 1.5, "duration": 2.0,
                }
            ]
            json_path = job / "dub_timeline.json"
            json_path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": entries}), encoding="utf-8")

            ed = TimelineEditor({})
            ed.resize(1200, 720)
            ed.load_path(json_path)
            if ed._prep_worker:
                ed._prep_worker.cancel()

            canvas = ed.canvas
            canvas.resize(1180, 260)
            canvas.set_zoom(0.1)
            canvas.set_scroll_ms(0)
            canvas.snap_enabled = False

            # Drag S1 subtitle middle by +50 px (= +500 ms at 0.1 px/ms)
            sub_y = TRACK_Y["S1"] + TRACK_H["S1"] / 2.0
            start_x = canvas.ms_to_x(2000)
            for etype, x in (
                (QMouseEvent.MouseButtonPress, start_x),
                (QMouseEvent.MouseMove, start_x + 50.0),
                (QMouseEvent.MouseButtonRelease, start_x + 50.0),
            ):
                ev = QMouseEvent(etype, QPointF(x, sub_y), QPointF(x, sub_y), Qt.LeftButton, Qt.LeftButton if etype != QMouseEvent.MouseButtonRelease else Qt.NoButton, Qt.NoModifier)
                QApplication.sendEvent(canvas, ev)

            sub1 = ed.project.subtitle_by_id(1)
            clip1 = ed.project.dub_track.clip_by_id(1)
            self.assertEqual((sub1.start_ms, sub1.end_ms), (1500, 3500))
            self.assertEqual(clip1.start_ms, 1000)
            self.assertEqual((clip1.target_start_ms, clip1.target_end_ms), (1000, 3000))

            # Drag A2 clip middle by +40 px (= +400 ms)
            a2_y = TRACK_Y["A2"] + TRACK_H["A2"] / 2.0
            a2_x = canvas.ms_to_x(1800)
            for etype, x in (
                (QMouseEvent.MouseButtonPress, a2_x),
                (QMouseEvent.MouseMove, a2_x + 40.0),
                (QMouseEvent.MouseButtonRelease, a2_x + 40.0),
            ):
                ev = QMouseEvent(etype, QPointF(x, a2_y), QPointF(x, a2_y), Qt.LeftButton, Qt.LeftButton if etype != QMouseEvent.MouseButtonRelease else Qt.NoButton, Qt.NoModifier)
                QApplication.sendEvent(canvas, ev)

            self.assertEqual(clip1.start_ms, 1400)
            self.assertEqual((sub1.start_ms, sub1.end_ms), (1500, 3500))

            ed.playback.stop()
            ed.deleteLater()
            self.app.processEvents()

    def test_video_preview_renders_sub_overlay_inside_video_rect_at_exact_timing(self):
        import shutil
        import time
        from PySide6.QtGui import QColor

        sample_mp4 = Path("data/sample/test.mp4")
        self.assertTrue(sample_mp4.exists())

        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job"
            (job / "dub_segments").mkdir(parents=True)
            shutil.copy2(sample_mp4, job / "test.mp4")
            (job / "render_meta.json").write_text(
                json.dumps({"video_w": 320, "video_h": 176, "subtitle_top_y": 120, "subtitle_bottom_y": 156}),
                encoding="utf-8",
            )
            v2 = {
                "version": 2,
                "video": "test.mp4",
                "fps": 25.0,
                "source_volume": 0.25,
                "music_volume": 0.55,
                "dub_volume": 1.0,
                "tracks": [{"id": "A2", "type": "dub", "clips": []}],
                "subtitles": [
                    {"id": 1, "start_ms": 1000, "end_ms": 3000, "text": "PHỤ ĐỀ TEST TRÊN VIDEO"},
                ],
            }
            json_path = job / "dub_timeline.json"
            json_path.write_text(json.dumps(v2), encoding="utf-8")

            ed = TimelineEditor({})
            ed.resize(1200, 720)
            ed.show()
            ed.load_path(json_path)
            if ed._prep_worker:
                ed._prep_worker.cancel()

            # Verify volume sliders synced from project and editable
            self.assertEqual(ed.a1_vol.value(), 25)
            self.assertEqual(ed.music_vol.value(), 55)
            ed.music_vol.setValue(70)
            self.assertAlmostEqual(ed.project.music_volume, 0.70, places=2)

            # Wait briefly for QMediaPlayer to emit real QVideoFrame onto VideoPreviewWidget
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline and ed.video_widget._frame_image.isNull():
                self.app.processEvents()
                time.sleep(0.02)

            # Inside [1000, 3000): visible & centered strictly inside video_rect()
            ed.playback.seek(1500)
            ed._on_playback_pos(1500)
            self.app.processEvents()
            vr = ed.video_widget.video_rect()
            geom = ed.sub_overlay.geometry()
            self.assertTrue(ed.sub_overlay.isVisible())
            self.assertEqual(ed.sub_overlay.text(), "PHỤ ĐỀ TEST TRÊN VIDEO")
            self.assertTrue(vr.contains(geom), f"overlay {geom} outside video_rect {vr}")

            # Verify composite grab() paints bright white subtitle pixels over video
            pm = ed.video_widget.grab()
            img = pm.toImage()
            has_white_sub_pixel = False
            for py in range(geom.top(), geom.bottom() + 1, 2):
                for px in range(geom.left(), geom.right() + 1, 2):
                    c = QColor(img.pixel(px, py))
                    if c.red() > 210 and c.green() > 210 and c.blue() > 210:
                        has_white_sub_pixel = True
                        break
                if has_white_sub_pixel:
                    break
            self.assertTrue(has_white_sub_pixel, "Expected visible white subtitle pixels inside video_widget")

            # Outside [1000, 3000): hidden
            ed.playback.seek(500)
            ed._on_playback_pos(500)
            self.app.processEvents()
            self.assertFalse(ed.sub_overlay.isVisible())

            ed.playback.seek(3000)
            ed._on_playback_pos(3000)
            self.app.processEvents()
            self.assertFalse(ed.sub_overlay.isVisible())

            # Portrait 9:16 letterboxing keeps sub_overlay inside video_rect (not pillarbox bars)
            ed.video_widget.set_video_dimensions(720, 1280)
            ed.playback.seek(1500)
            ed._on_playback_pos(1500)
            self.app.processEvents()
            vr_portrait = ed.video_widget.video_rect()
            self.assertLess(vr_portrait.width(), ed.video_widget.width())
            self.assertTrue(vr_portrait.contains(ed.sub_overlay.geometry()))

            ed.playback.unload()
            ed.deleteLater()
            self.app.processEvents()


    def test_inspector_rows_do_not_overlap_when_panel_is_short(self):
        editor = TimelineEditor({})
        # Cùng cỡ ô số như stylesheet toàn app, trên panel thấp.
        editor.setStyleSheet("QAbstractSpinBox { padding:8px 30px 8px 14px; min-height:20px; }")
        editor.setFixedSize(1000, 600)  # app ép cỡ như vậy, không theo minimum của layout
        editor.show()
        editor.insp_warning.setText("Tràn cửa sổ subtitle (đỏ)")
        editor.insp_warning.show()
        for _ in range(10):
            QApplication.processEvents()

        widgets = [getattr(editor, name) for name in (
            "insp_header", "insp_warning", "text_edit", "regen_btn", "start_spin", "target_end_lbl",
            "speed_spin", "vol_spin", "mute_clip_chk", "sub_insp_header", "sub_start_spin",
            "sub_end_spin", "show_sub_chk", "sub_text_edit",
        )]
        rects = [QRect(w.mapTo(editor, QPoint(0, 0)), w.size()) for w in widgets]
        for index, rect in enumerate(rects):
            for other in rects[index + 1:]:
                self.assertFalse(rect.intersects(other), f"{rect} overlaps {other}")
        self.assertGreater(editor.insp_scroll.verticalScrollBar().maximum(), 0)
        editor.close()


if __name__ == "__main__":
    unittest.main()
