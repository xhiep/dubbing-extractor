# Next Session - Phase 5: Extract Tab Views

> **SUPERSEDED — read this section first.** The plan below describes the old Tkinter codebase and is historical only.

## Current Session — 2026-11-29

- Branch `main` is pushed to `origin/main`; runtime is `venv\\Scripts\\python.exe` on Python 3.11. Never use system Python 3.15.
- `main.py` now launches the PySide6 shell in `src/qt_app.py`; VoiceStudio and real FFmpeg subtitle preview are integrated.
- Recent UI commits: `aecd532`, `40715c0`, `cdf996d`, `45f600c`, `4c8809a`, `5c11b31` (latest: rounded processing dropdowns).
- `agent-desktop` is globally installed, Windows accessibility is granted. Use it for real UI snapshots, not coordinate clicks.
- Do not restart or kill the active Whisper `large` video job without user direction. RTX 5060 CUDA was verified near 100%, so apparent silence is missing UI progress, not a frozen job.
- Known work: forward Whisper `tqdm` progress to the Qt log; then verify actual dropdown popups after app restart. Legacy individual-step UI, playback controls, and direct subtitle dragging remain unported.
- Last tests from repo root: `venv\\Scripts\\python.exe -m unittest discover -s tests -v` — `Ran 22 tests ... OK`.
- Safety: never read, print, stage, or commit `.env`, `config.json`, `cookies.txt`, `venv/`, `bin/`, or `output/`. Do not commit `ui-audit.png`.

**Date**: 2026-04-24
**Status**: Ready to start

## Current State

✅ **Completed (Phase 1-4):**
- Phase 1: Code cleanup (4 plans)
- Phase 2: Extract controllers (5 plans)
- Phase 3: Split main.py further (3 plans)
- Phase 4: Quality improvements (4 plans)

**Current main.py**: 2,527 dòng

## Goal Not Yet Achieved

❌ **Mục tiêu ban đầu**: main.py < 1,500 dòng (gọn, dễ nhìn, dễ sửa)
❌ **Hiện tại**: 2,527 dòng (vẫn còn ~2,300 dòng UI layout code)

## Phase 5 Plan: Extract Tab Views

**Objective**: Tách 4 tabs ra separate view files để main.py gọn hơn

**Tasks**:
1. Tạo `src/views/` directory
2. Extract Source tab → `src/views/source_tab.py` (~500 dòng)
3. Extract Adjust tab → `src/views/adjust_tab.py` (~800 dòng)
4. Extract Dub tab → `src/views/dub_tab.py` (~600 dòng)
5. Extract Log tab → `src/views/log_tab.py` (~200 dòng)
6. Update main.py to import and use views

**Expected Result**:
- main.py: 2,527 → ~400 dòng (giảm 84%)
- Mỗi tab: 1 file riêng, dễ maintain
- Mục tiêu đạt được: main.py < 1,500 dòng ✅

**Risk Level**: MEDIUM-HIGH
- Cần test kỹ sau khi tách
- UI layout phức tạp, nhiều dependencies
- Cần giữ nguyên tất cả functionality

## How to Start

```bash
cd C:/Users/xhiep/Downloads/dubbing-extractor
claude --dangerously-skip-permissions

# Lập kế hoạch Phase 5
/gsd-plan-phase 5

# Hoặc thêm phase vào roadmap trước
/gsd-add-phase "Extract Tab Views" --after 4
```

## Notes

- Tất cả Phase 1-4 đã push lên GitHub
- Backup: https://github.com/xhiep/dubbing-extractor
- Tất cả features đang hoạt động tốt
- Code quality đã được cải thiện đáng kể

## Context for Next Session

**What was done**:
- 16 plans executed successfully
- 30+ files improved with logging, type hints, docstrings
- Controllers extracted, code organized
- CHANGELOG.md created

**What's left**:
- Extract tab views to achieve original goal (main.py < 1,500 lines)
- This is the final step to make main.py truly "gọn, dễ nhìn, dễ sửa"

