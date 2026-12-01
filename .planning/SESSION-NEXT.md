# Next session: timeline editor

- Branch: `feature/timeline-editor`.
- Last commit: `897b8b5 feat: mount multi-track timeline editor`.
- `src/views/timeline_editor.py` mounts in `src/qt_app.py`; supports v1 migration, v2 JSON, clip drag, inspector edits, save/export.
- Remaining: domain command stack/model tests, waveform cache, undo/redo/split/delete/snap, synced playback, v2 export speed/volume/mute, UI acceptance with `agent-desktop`.
- Keep old `_dub_timeline_page` code as fallback until acceptance.
- Run tests only with `venv\Scripts\python.exe -m unittest discover -s tests -v`.
- Never stage `.env`, `config.json`, `cookies.txt`, `venv/`, `bin/`, `output/`, `ui-audit.png`, `timeline-audit.png`.

Lesson: mount the smallest standalone Qt view first; keep timeline state in integer milliseconds and leave pipeline/export logic outside `qt_app.py`.
