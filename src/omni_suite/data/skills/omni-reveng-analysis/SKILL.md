---
name: omni-reveng-analysis
description: Perform disciplined static binary and archive inspection using omni_rea_deconstruct for PE, ELF, Mach-O, ZIP, and Electron .asar targets with REA evidence bundles.
category: engineering
license: MIT
---

# Omni Reverse Engineering Analysis

Inspect executables, shared libraries, and packaged archives methodically using static analysis first, reproducible evidence bundles, and structured decompilation playbooks.

## Static Deconstruction (`omni_rea_deconstruct`)

1. **Container & Header Triage**: Identify format (`PE`, `ELF`, `Mach-O`, `ZIP`, or Electron `.asar`), architecture, entry points, sections, imports/exports, and cryptographic hashes before executing anything.
2. **String & Symbol Extraction**: Extract printable ASCII/UTF-16 strings, debug paths, version tables, and embedded manifests to map subsystems rapidly.
3. **Archive & Bundle Unpacking**: Inspect `.asar` and ZIP layouts read-only to locate configuration schemas, bundled scripts, and native addon boundaries.

## REA Evidence Bundles

- Record every finding with verifiable offsets, hashes, section names, and exact tool output rather than speculative guesses.
- Keep analysis artifacts organized in a dedicated working directory separate from production source trees.
- Document hypotheses, confirming evidence, and remaining unknowns so a peer reviewer or follow-up session can resume without re-running disassembly.

## Overcoming Decompilation Walls

- When a binary is stripped or heavily inlined, anchor on recognizable library imports, error strings, syscall patterns, and data structure layouts.
- Cross-check control-flow graphs against dynamic traces only in an isolated sandbox or test harness when static evidence is insufficient.
- Respect all licensing, authorization, and legal boundaries; analyze only binaries and artifacts you are explicitly authorized to inspect.
