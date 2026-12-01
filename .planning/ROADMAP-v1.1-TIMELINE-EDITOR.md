---
milestone: v1.1
status: planning
---

# Roadmap: v1.1 Timeline Editor

| Phase | Goal | Depends On |
|---|---|---|
| Spike | Select measured audio/video clock | None |
| A | Pure v2 timeline model, migration, commands, snapping, autofit | Spike contract |
| B | Read-only virtualized timeline, ruler, zoom, waveform cache | A |
| C | Clip manipulation, shortcuts, undo/redo | A, B |
| D | Synchronized playback, proxy video, drift correction | Spike, B |
| E | FFmpeg speed/volume/mute export, SRT, duration validation | A, C |
| F | Inspector, regenerate voice, P1 track controls, visual polish | C, D, E |

## Phase A: Domain Foundation

`src/timeline/` is pure Python. Its data model owns v1 migration and v2
serialization; command stack contains every edit operation. Tests use no Qt.

## Phase B: Read-only Timeline

One custom view paints only the viewport. Tracks: V1, S1, A1, A2. Peaks use
FFmpeg PCM extraction and `.npy` cache under the job cache, never hundreds of
child widgets.

## Phase C: Edit Interactions

Move, trim, split, delete, multiselect, snap, markers, keyboard shortcuts, and
undo/redo route exclusively through domain commands.

## Phase D: Playback

Implement the spike-selected master clock, muted video slave, 40ms correction,
and cached 480p short-GOP proxy. Verify measured drift before accepting.

## Phase E: Export

Extend `render_timeline_outputs` to consume v2 speed/volume/mute. Generate a
voice-timeline SRT; assert final audio is within one video frame.

## Phase F: Inspector and Finish

Text edit and regenerate-one-voice worker; P1 track mute/solo, ripple, ducking;
Qt/QSS polish, desktop acceptance, docs refresh.
