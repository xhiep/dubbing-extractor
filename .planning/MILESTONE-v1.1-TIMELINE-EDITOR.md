---
milestone: v1.1
name: Timeline Editor
status: planning
branch: feature/timeline-editor
created: 2026-12-01
---

# v1.1 Timeline Editor

## Goal

Replace the dubbing adjustment table with a CapCut-style multi-track timeline
that keeps Vietnamese clips, subtitles, and exported video aligned.

## Locked Decisions

- Keep all timeline time internally as integer milliseconds.
- Migrate `dub_timeline.json` v1 to v2 with a `.bak` backup before overwrite.
- Preserve the old timeline page until the new editor passes acceptance checks.
- Render only visible timeline clips; waveform peaks are cached.
- Use a measured playback clock. Select the playback architecture only after the
  sync spike.
- Export uses the existing FFmpeg filter-script path and validates audio duration
  against video to within one frame.
- Qt/QSS UI uses compact editor hierarchy: transport and status at top, tracks
  below, readable timecodes, purposeful spacing, no decorative effects.

## Scope

- P0: v2 model, migration, command stack, visual timeline, editing, playback,
  autofit, export/SRT alignment, inspector and voice regeneration.
- P1: track mute/solo, ripple edit, ducking.

## Out Of Scope

- Altering the download, Whisper, translation, subtitle-covering, or TTS engines.
- New third-party Python dependencies unless spike evidence requires one.

## Acceptance

- Synthetic and user-provided 16-minute media shows playback drift under 40ms
  after five minutes.
- Around 300 clips remain responsive while scrolling, zooming, and scrubbing.
- Unit tests cover model, migration, commands, snapping, autofit, export command
  construction, and timeline duration validation.
- Existing tests remain green; final UI is inspected with `agent-desktop` using
  accessibility refs rather than coordinates.
