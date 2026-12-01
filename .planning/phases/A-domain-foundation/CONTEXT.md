---
phase: A
status: ready
---

# Phase A Context: Domain Foundation

## Goal

Create a Qt-independent timeline domain model and command stack before any new
editor UI.

## Requirements

- v1 migration creates `.bak` before v2 persistence.
- Every time value is integer milliseconds.
- Clips have speed, volume, mute, target window, text, and source WAV metadata.
- Undo/redo covers move, trim, split, delete, multiselect-backed operations.
- Snap considers playhead, subtitle target bounds, clip bounds, and scene cuts.
- Autofit is an undoable operation; speed warning range is 0.85x to 1.30x.

## Verification

Run `venv\Scripts\python.exe -m unittest discover -s tests -v`.
