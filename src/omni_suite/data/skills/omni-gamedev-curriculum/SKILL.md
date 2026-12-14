---
name: omni-gamedev-curriculum
description: Engine-agnostic 14-domain professional game development technical skill tree with prerequisites, exercises, measurable proficiency standards, and transferable vs engine-specific mapping.
category: creative
license: MIT
triggers: game dev skill tree, game engineering curriculum, unity unreal godot roblox, gameplay programming, game physics audio multiplayer optimization, game build deployment
---

# Omni Game Development Technical Skill Tree (Zero-to-Industry)

Strict, engine-agnostic technical engineering inventory covering all **14 core game development disciplines** plus specialized industry skills across **Beginner (T1)**, **Intermediate (T2)**, **Advanced (T3)**, and **Professional (T4)** tiers. Zero filler, zero vague theory — every skill maps to internal mechanics, concrete execution steps, real tools, practical exercises, measurable pass criteria, common failure modes, and production implementation standards.

Load the complete 14-domain, 10-point technical curriculum reference at `references/skill_tree.md` alongside this skill whenever planning, auditing, or executing any game engineering subsystem.

## Master Dependency DAG & Tier Map

| Tier | Domains & Gateways | Transferable vs. Engine-Specific |
| --- | --- | --- |
| **T1 — Beginner** | D1 Programming Fundamentals & Debugging; D14 Git/GitHub Basics; D2 Basic Engine Scene/Input; D5 Sprites/Tilemaps/2D Colliders; D4 Basic Mesh/UVs; D9 Basic HUD/Menus | 85% Transferable (C#/C++/GDScript/Luau control flow, Git, vector math, AABB, UV space) |
| **T2 — Intermediate** | D1 OOP/Data Structures/Algorithms; D2 ECS, Animation & Asset Systems; D3 Controllers, Camera, Combat, Inventory, Health, AI, Save/Load, State; D4 Retopo/PBR/Rigging/Lighting; D5 Parallax/2D Physics/Camera; D6 Rigid Bodies/Raycasts/Joints; D7 Mixing/Spatial/Footsteps; D9 Responsive UI/Accessibility; D10 Import/Compression/LFS; D12 Unit/Gameplay Testing | 75% Transferable (state machines, spatial math, fixed timestep, PBR, audio buses, serialization) |
| **T3 — Advanced** | D1 Memory Management, Multithreading, Networking, APIs; D3 Behavior Trees/GOAP & Deterministic State; D4 Skinning/Shaders/Render Passes; D6 Swept CCD, Character Physics & Broadphase; D7 Dynamic/Adaptive Audio; D8 Client-Server, Replication, Lag Comp & Matchmaking; D11 CPU/GPU Profiling, Draw Calls, LOD, Occlusion, Streaming; D12 Crash/Perf/Regression Testing; D13 Multi-Platform Builds & Packaging | 80% Transferable (cache locality, job systems, UDP/snapshot interpolation, GPU frame capture, CI builds) |
| **T4 — Professional** | D8 Authoritative Dedicated Servers, Rollback/Netcode & DB Persistence; D11 Frame-Pacing, PSO Prewarming, Memory Arenas & Asset Streaming Budgets; D13 Console TRC/XR Certification, Steamworks/Storefront Shipping; D14 Modular Architecture, Dependency Governance & Automated Build/Test CI/CD; Specialized Systems (Floating-Origin Rebasing, Binary Save Migration, Deterministic Lockstep) | 90% Transferable; ~10% Platform SDKs (Steamworks, Xbox GDK, PS5 SDK, Nintendo SDK, StoreKit/Play Billing) |

## Non-Negotiable Production Invariants

1. **Separate Simulation from Presentation**: Run physics, combat hitboxes, AI ticks, and network commands on a fixed timestep (`1/60s` or `1/120s`) with accumulator interpolation for rendering; never tie movement, cooldowns, or recoil to raw frame rate.
2. **Engine Fluency != Game Engineering**: Treat Unity (`C#`), Unreal (`C++`/Blueprints), Godot (`GDScript`/`C#`), and Roblox (`Luau`) as replaceable runtime hosts over transferable CS, linear algebra, memory layout, and profiling fundamentals.
3. **Measure Before Optimizing**: Every optimization claim requires before/after captures from `RenderDoc`, `PIX`, `Nsight Graphics`, `Tracy`, `Unreal Insights`, or `Unity Profiler` targeting real hardware frame budgets (`<= 16.67 ms` at 60 FPS / `<= 8.33 ms` at 120 FPS, zero GC spike frames).
4. **Deterministic & Versioned State**: Version every save file and network packet header with explicit magic bytes, schema version, migration path, and checksum validation; enforce server authority for all multiplayer gameplay state.
5. **Reproducible Builds & Automated Gates**: Pin engine, SDK, and dependency versions in source control (`Git` + `Git LFS` or `Perforce`), run headless unit/integration/smoke tests in CI, and archive debug symbols (`.pdb`/`.dSYM`/`.so`) for every shipped build.

## Complete 14-Domain Reference

See `references/skill_tree.md` for the full 10-point technical specification of every individual skill across all 14 domains plus overlooked industry specialties, prerequisite chains, exercises, and measurable proficiency benchmarks.
