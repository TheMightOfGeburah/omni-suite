---
name: omni-kinetic-video
description: Narrated motion-graphics video studio workflow (horizontal 16:9 YouTube or vertical 9:16 shorts) using Kinetic studio kit — research, script, word-timed voice/narration, Canvas 2D section-designer motion graphics, 160+ SFX, seamless joins, and FFmpeg MP4 export.
---

# Omni Kinetic Video — Narrated Motion-Graphics Pipeline

Use this skill when producing researched, narrated motion-graphics video essays (16:9) or captioned vertical shorts (9:16) with the MIT-licensed Kinetic studio kit (`kinetic` CLI) and `omni-cua kinetic-plan`.

## Preflight & Prerequisites
- Verify local toolchain: `omni-cua detect --json` (checks `kinetic`, `node >= 22`, `ffmpeg`, and optional `ELEVENLABS_API_KEY`).
- Never ask for API keys in chat — if using ElevenLabs, instruct the user to put `ELEVENLABS_API_KEY=...` in `~/.kinetic/.env`; without a key, Kinetic runs cleanly with silent timing or local recordings.

## 8-Stage Producer Workflow
1. **Setup**: Run `kinetic setup` to confirm Node, FFmpeg, and Chromium availability.
2. **Initialize**: `omni-cua kinetic-plan --id <slug> --title "<Title>" --format horizontal|vertical --json`, then `kinetic new <slug> --title "<Title>" [--format vertical]`.
3. **Research**: Follow `kinetic rules script <slug>`, log every real source in `sources.json`, and present structure/length for approval before scripting.
4. **Script**: Draft `script.md` in spoken video-essay rhythm and stop for user review before voicing.
5. **Voice**: Generate word-timed narration (ElevenLabs or local recording) so visuals and SFX lock to exact word timestamps.
6. **Storyboard & Section Motion Design**: Delegate each 30–60 s section to an isolated `section-designer` pass writing Canvas 2D code, previewing frames, and fixing visual defects.
7. **Sound & Seamless Joins**: Mix word-timed SFX from the 160+ library and verify every section opens from the exact final frame of the preceding section.
8. **Export**: Render final MP4 (with burned-in captions on 9:16 verticals) via FFmpeg.
