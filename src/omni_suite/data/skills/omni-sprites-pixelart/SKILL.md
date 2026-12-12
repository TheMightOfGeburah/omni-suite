---
name: omni-sprites-pixelart
description: Produce crisp pixel art sprites, cohesive palettes, seamless tilesets, and frame-accurate animation sprite sheets using Aseprite CLI and automated export pipelines.
category: creative
license: MIT
---

# Omni Sprites & Pixel Art

Create consistent, engine-ready 2D pixel art and animations with disciplined palette management, crisp pixel grids, and reproducible Aseprite export workflows.

## Palette & Pixel Craft

1. **Cohesive Indexed Palettes**: Lock a purposeful color ramp (hue-shifted shadows and highlights) early so sprites, UI icons, and environment tiles share visual harmony.
2. **Readability at Native Resolution**: Establish strong silhouettes, clean 1px outlines or selective outlining (sel-out), and avoid jagged curves ("jaggies") or accidental mixels.
3. **Consistent Canvas & Anchors**: Use uniform frame dimensions, predictable ground-baseline anchors, and consistent light-source direction across every character animation state.

## Tilesets & Animation Workflows

- Design autotile sets (3x3 minimal or 47-tile blob layouts) with verified seamless edges and matching collision shapes.
- Organize animations using named frame tags (`idle`, `run`, `jump`, `attack`, `hit`) and separated layers (base, equipment, VFX, hitboxes) inside `.aseprite` source files.
- Export sprite sheets plus JSON frame metadata reproducibly via CLI (`aseprite -b source.aseprite --sheet out.png --data out.json --format json-array --list-tags`).

## Verification

- Always inspect exported sheets at integer scaling (`nearest-neighbor`, never bilinear blur) and verify frame timing, loop continuity, and transparent padding against engine import rules.
