---
name: omni-gamedev
description: Build and optimize games across Unity, Godot, and Unreal using clean ECS/scene architectures, frame-time profiling, deterministic physics, and asset pipelines.
category: creative
license: MIT
---

# Omni Game Development

Design maintainable game systems and responsive gameplay loops across Unity, Godot, and Unreal Engine while keeping frame budgets, input latency, and asset pipelines disciplined.

## Architecture & Gameplay Loops

1. **Decoupled Simulation & Presentation**: Separate core gameplay state (ECS components, state machines, or deterministic tick logic) from rendering, audio, and UI bindings.
2. **Fixed vs. Variable Timestep**: Run physics, hitboxes, and collision logic on a fixed simulation timestep while interpolating visuals smoothly per render frame.
3. **Data-Driven Configuration**: Keep tuning values (speeds, cooldowns, loot tables, level graphs) in structured assets (`JSON`, `ScriptableObject`, `Resource`, `DataTable`) rather than hardcoded constants.

## Performance & Frame Profiling

- Profile before optimizing: measure CPU main-thread time, draw calls, GC allocations, shader compilation hitches, and VRAM usage on target hardware.
- Pool frequently spawned projectiles, particles, and UI elements to eliminate per-frame heap churn.
- Automate smoke builds and headless simulation checks in CI where supported by the engine.

## Asset & Scene Hygiene

- Enforce consistent naming conventions, scale units, pivot origins, and texture budgets across scenes and prefabs.
- Keep scene diffs merge-friendly by breaking large levels into modular sub-scenes or prefabs and avoiding unnecessary binary churn.
