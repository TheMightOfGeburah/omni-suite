---
name: omni-audio-midi
description: Manage audio stems, spectral loudness analysis via audio_listen, and MIDI or SoundFont synthesis pipelines with clean non-destructive mastering checks.
category: creative
license: MIT
---

# Omni Audio & MIDI Workflows

Process, inspect, and synthesize audio and MIDI assets reliably using objective spectral metrics, consistent sample formats, and repeatable rendering pipelines.

## Audio Stems & Spectral Analysis

1. **Format Consistency**: Standardize sample rates (`44.1 kHz` or `48 kHz`), bit depth (`24-bit` working stems, `16-bit`/compressed delivery), and channel layouts before mixing or batch processing.
2. **Objective Inspection (`audio_listen`)**: Measure RMS/LUFS loudness, true peak headroom, clipping events, DC offset, and spectral energy distribution with `omni-senses` (`audio_listen`) or CLI analyzers rather than guessing blindly.
3. **Clean Loops & Transitions**: Trim silence cleanly, apply micro-fades (`2–10 ms`) at loop boundaries to eliminate clicks/pops, and keep non-destructive source stems separate from rendered masters.

## MIDI & SoundFont Synthesis

- Inspect MIDI tracks, tempo maps, channel assignments, and General MIDI / custom SoundFont (`.sf2`/`.sfz`) program changes before batch rendering.
- Keep synthesis parameters (sample rate, polyphony cap, reverb/chorus send, gain normalization) explicit in build scripts so re-renders are bit-consistent across machines.
- Verify synthesized output durations, peak levels (no digital clipping above `0 dBFS`), and voice balance programmatically before shipping into game engines or video editors.
