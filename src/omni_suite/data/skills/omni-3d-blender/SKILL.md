---
name: omni-3d-blender
description: Automate Blender 3D asset pipelines via Python bpy scripting and MCP tools covering topology, rigging, procedural shaders, lighting, and automated render verification.
category: creative
license: MIT
---

# Omni 3D & Blender Pipelines

Build clean, reproducible 3D assets and scenes in Blender using headless Python (`bpy`) scripts, MCP automation, and measurable render validation checks.

## Modeling, Topology & Rigging

1. **Scale & Transform Discipline**: Maintain real-world metric scale, clean pivot origins, and applied transforms (`Scale = 1, 1, 1`) before rigging or exporting to glTF/FBX/USD.
2. **Topology & UVs**: Keep non-manifold geometry, inverted normals, and overlapping UV islands out of production meshes; validate mesh integrity programmatically in `bpy`.
3. **Armature & Rigging**: Follow consistent left/right bone naming conventions (`.L`/`.R`), verify weight normalization, and test extreme pose deformations early.

## Shaders, Lighting & Rendering

- Build modular PBR shader node groups with explicit exposed parameters so materials stay reusable across scenes.
- Configure balanced lighting (key, fill, rim, or calibrated HDRI) and color management (AgX/Filmic) before judging surface roughness or albedo.
- Run headless verification renders (`blender --background scene.blend --python verify_render.py`) at low samples first to catch framing, clipping, or missing-texture errors quickly.

## Export & Verification Checklist

- Check exported `.glb`/`.fbx` triangle counts, material slots, and animation tracks in a clean import pass.
- Keep blend scripts deterministic and path-portable using relative asset paths and environment variables.
