"""Unified 'Options for Absolutely Everything' Configuration Engine (``omni-config``).

Pure Python >=3.10 standard library module managing ``$OMNI_HOME/config.json``
(default ``~/.omni-suite/config.json``) with:
- Complete typed schema across 14 categories (auto_handoff, watchdog, rtk_compression,
  guard_hooks, rules_sync, mcp_parity, swarm, token_governor, peer_review, ui_and_cli,
  rescue, mission_tracking, model_routing, permissions).
- Environment variable overlays with per-key provenance (default | file | env).
- Named presets (omni-default, omni-autonomous, quota-saver, paranoid-safe,
  deep-research, manual-only).
- Strict type coercion, bounds/enum validation, and cross-field invariant checks
  (e.g. warn_tokens <= handoff_tokens <= hard_tokens).
- Atomic writes, timestamped backups, portable export/import, and per-surface resolution.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import __version__, configure_utf8_stdio, get_omni_home, interchange

SCHEMA_VERSION = 1

SUPPORTED_HANDOFF_MODES: Tuple[str, ...] = (
    "auto_spawn",
    "spawn_terminal",
    "clipboard_and_file",
    "file_only",
    "warn_only",
    "off",
)

SUPPORTED_HANDOFF_SURFACES: Tuple[str, ...] = (
    "antigravity",
    "claude-code",
    "codex",
    "gemini-cli",
    "cursor",
    "opencode",
)

_SURFACE_ALIASES: Dict[str, str] = {
    "antigravity": "antigravity",
    "agy": "antigravity",
    "claude": "claude-code",
    "claude-code": "claude-code",
    "claude_code": "claude-code",
    "codex": "codex",
    "gemini": "gemini-cli",
    "gemini-cli": "gemini-cli",
    "gemini_cli": "gemini-cli",
    "cursor": "cursor",
    "opencode": "opencode",
}


def _spec(
    typ: str,
    default: Any,
    description: str,
    *,
    env: Optional[str] = None,
    choices: Optional[Sequence[Any]] = None,
    min_val: Optional[Union[int, float]] = None,
    max_val: Optional[Union[int, float]] = None,
) -> Dict[str, Any]:
    entry: Dict[str, Any] = {
        "type": typ,
        "default": copy.deepcopy(default),
        "description": description,
    }
    if env:
        entry["env"] = env
    if choices is not None:
        entry["choices"] = list(choices)
    if min_val is not None:
        entry["min"] = min_val
    if max_val is not None:
        entry["max"] = max_val
    return entry


CONFIG_SCHEMA: Dict[str, Dict[str, Dict[str, Any]]] = {
    "auto_handoff": {
        "enabled": _spec(
            "bool",
            True,
            "Enable automatic Phase Handoff generation and continuation when context crosses handoff_tokens.",
            env="OMNI_AUTO_HANDOFF_ENABLED",
        ),
        "mode": _spec(
            "enum",
            "auto_spawn",
            "Default continuation dispatch mode across surfaces.",
            env="OMNI_AUTO_HANDOFF_MODE",
            choices=SUPPORTED_HANDOFF_MODES,
        ),
        "warn_tokens": _spec(
            "int",
            150_000,
            "Early context warning threshold (target fresh-session boundary).",
            env="OMNI_HANDOFF_WARN_TOKENS",
            min_val=10_000,
            max_val=10_000_000,
        ),
        "handoff_tokens": _spec(
            "int",
            180_000,
            "Primary auto-handoff trigger threshold (below 200K long-context cliff).",
            env="OMNI_HANDOFF_TOKENS",
            min_val=10_000,
            max_val=10_000_000,
        ),
        "hard_tokens": _spec(
            "int",
            195_000,
            "Hard ceiling token threshold forcing immediate handoff/compaction warning.",
            env="OMNI_HANDOFF_HARD_TOKENS",
            min_val=10_000,
            max_val=10_000_000,
        ),
        "max_handoff_words": _spec(
            "int",
            500,
            "Maximum word cap for generated Phase Handoff packets.",
            env="OMNI_HANDOFF_MAX_WORDS",
            min_val=100,
            max_val=500,
        ),
        "cooldown_sec": _spec(
            "int",
            300,
            "Minimum global cooldown seconds between automatic continuation spawns.",
            env="OMNI_HANDOFF_COOLDOWN_SEC",
            min_val=0,
            max_val=86_400,
        ),
        "max_chain_depth": _spec(
            "int",
            5,
            "Maximum consecutive auto-handoff chain depth before requiring manual review.",
            env="OMNI_HANDOFF_MAX_CHAIN_DEPTH",
            min_val=1,
            max_val=50,
        ),
        "model_policy": _spec(
            "enum",
            "inherit",
            "Model selection policy when spawning a fresh continuation conversation.",
            env="OMNI_HANDOFF_MODEL_POLICY",
            choices=("inherit", "flash", "flash_lite", "pro", "custom"),
        ),
        "custom_model": _spec(
            "str",
            "",
            "Explicit model identifier used when model_policy is 'custom'.",
            env="OMNI_HANDOFF_CUSTOM_MODEL",
        ),
        "inherit_project": _spec(
            "bool",
            True,
            "Create continuation conversation inside the same projectId when available.",
            env="OMNI_HANDOFF_INHERIT_PROJECT",
        ),
        "preserve_tags": _spec(
            "bool",
            True,
            "Preserve parent tags alongside omni-auto-handoff chain metadata tags.",
            env="OMNI_HANDOFF_PRESERVE_TAGS",
        ),
        "archive_old": _spec(
            "bool",
            False,
            "Automatically archive the parent conversation after a successful auto-spawn.",
            env="OMNI_HANDOFF_ARCHIVE_OLD",
        ),
        "clipboard_fallback": _spec(
            "bool",
            True,
            "Copy closing paste block to OS clipboard when auto_spawn falls back or clipboard_and_file is active.",
            env="OMNI_HANDOFF_CLIPBOARD_FALLBACK",
        ),
        "inject_clickable_link": _spec(
            "bool",
            True,
            "Inject clickable conversation://<new-id> link into parent chat PreInvocation message.",
            env="OMNI_HANDOFF_INJECT_LINK",
        ),
        "http_timeout_sec": _spec(
            "float",
            8.0,
            "HTTP timeout in seconds for local Antigravity ConversationService calls.",
            env="OMNI_HANDOFF_HTTP_TIMEOUT_SEC",
            min_val=1.0,
            max_val=60.0,
        ),
        "redact_handoff": _spec(
            "bool",
            True,
            "Redact detected secrets and personal OS home paths from auto-generated handoff packets.",
            env="OMNI_HANDOFF_REDACT",
        ),
        "per_surface_overrides": _spec(
            "dict",
            {},
            "Per-surface overrides map keyed by surface ID (e.g. {'claude-code': {'mode': 'clipboard_and_file'}}).",
        ),
    },
    "watchdog": {
        "enabled": _spec(
            "bool",
            True,
            "Enable read-only context and swarm watchdog scanning.",
            env="OMNI_WATCHDOG_ENABLED",
        ),
        "warn_tokens": _spec(
            "int",
            150_000,
            "Watchdog warning threshold for active session context tokens.",
            env="OMNI_CONTEXT_WARN_TOKENS",
            min_val=10_000,
            max_val=10_000_000,
        ),
        "critical_tokens": _spec(
            "int",
            180_000,
            "Watchdog critical threshold for active session context tokens.",
            env="OMNI_CONTEXT_CRITICAL_TOKENS",
            min_val=10_000,
            max_val=10_000_000,
        ),
        "bucket_size_tokens": _spec(
            "int",
            50_000,
            "Debounce token bucket width for repeated PreInvocation watchdog alerts.",
            env="OMNI_WATCHDOG_BUCKET_TOKENS",
            min_val=5_000,
            max_val=500_000,
        ),
        "runaway_monitor_steps": _spec(
            "int",
            50,
            "Turn/step threshold used to flag runaway swarm_monitor polling loops.",
            env="OMNI_WATCHDOG_MONITOR_STEPS",
            min_val=5,
            max_val=500,
        ),
        "stale_minutes": _spec(
            "int",
            15,
            "Idle minutes above which a high-context thread is flagged cold-cache stale.",
            env="OMNI_WATCHDOG_STALE_MINUTES",
            min_val=1,
            max_val=1_440,
        ),
        "tail_bytes": _spec(
            "int",
            65_536,
            "Maximum tail bytes scanned per transcript file.",
            env="OMNI_WATCHDOG_TAIL_BYTES",
            min_val=4_096,
            max_val=262_144,
        ),
        "auto_stage_handoff": _spec(
            "bool",
            False,
            "Automatically stage <=500-word handoff files during watchdog scans for warn/critical threads.",
            env="OMNI_WATCHDOG_AUTO_STAGE",
        ),
    },
    "rtk_compression": {
        "enabled": _spec(
            "bool",
            True,
            "Enable RTK output compression for noisy CLI runs via omni-run / omni_execute_command.",
            env="OMNI_RTK_ENABLED",
        ),
        "profile": _spec(
            "enum",
            "balanced",
            "Compression aggressiveness profile for CLI output and tool logs.",
            env="OMNI_RTK_PROFILE",
            choices=("lossless", "balanced", "aggressive", "terse"),
        ),
        "max_lines": _spec(
            "int",
            120,
            "Maximum output lines before RTK compression condenses stdout/stderr.",
            env="OMNI_RTK_MAX_LINES",
            min_val=10,
            max_val=5_000,
        ),
        "raw_fallback": _spec(
            "bool",
            True,
            "Fall back to raw output transparently if compression encounters an error.",
            env="OMNI_RTK_RAW_FALLBACK",
        ),
        "save_raw_logs": _spec(
            "bool",
            True,
            "Persist full raw output logs under $OMNI_HOME/state/cmd_logs/ for inspection on failure.",
            env="OMNI_RTK_SAVE_RAW_LOGS",
        ),
        "telemetry_enabled": _spec(
            "bool",
            True,
            "Record token savings telemetry locally in SQLite ledger.",
            env="OMNI_TELEMETRY_ENABLED",
        ),
    },
    "guard_hooks": {
        "enabled": _spec(
            "bool",
            True,
            "Master toggle for cross-harness Omni Guard lifecycle hooks.",
            env="OMNI_GUARD_ENABLED",
        ),
        "strictness": _spec(
            "enum",
            "balanced",
            "Guard enforcement profile (permissive | balanced | strict | paranoid).",
            env="OMNI_GUARD_STRICTNESS",
            choices=("permissive", "balanced", "strict", "paranoid"),
        ),
        "risk_threshold": _spec(
            "enum",
            "HIGH",
            "Minimum 4-tier shell risk level that triggers confirmation/ask.",
            env="OMNI_GUARD_RISK_THRESHOLD",
            choices=("LOW", "MEDIUM", "HIGH"),
        ),
        "anti_false_positive": _spec(
            "bool",
            True,
            "Enable structural quote-aware anti-false-positive command inspection.",
            env="OMNI_GUARD_ANTI_FP",
        ),
        "pre_tool_enabled": _spec(
            "bool",
            True,
            "Evaluate PreToolUse / BeforeTool shell and protected-path safety rails.",
        ),
        "post_tool_syntax_check": _spec(
            "bool",
            True,
            "Run PostToolUse / AfterTool Python/JSON/TOML syntax verification.",
        ),
        "pre_compact_enabled": _spec(
            "bool",
            True,
            "Emit/stage <=500-word Phase Handoff preservation guidance on PreCompact / PreCompress.",
        ),
        "user_prompt_secret_scan": _spec(
            "bool",
            True,
            "Warn on UserPromptSubmit / BeforeAgent when raw credentials/keys appear in prompts.",
        ),
        "pre_invocation_enabled": _spec(
            "bool",
            True,
            "Run Antigravity PreInvocation context watchdog and auto-handoff hook.",
        ),
        "stop_hook_enabled": _spec(
            "bool",
            True,
            "Enable safe non-looping Stop / SessionEnd lifecycle hook handling.",
        ),
        "hook_timeout_sec": _spec(
            "int",
            15,
            "Timeout in seconds written when wiring lifecycle hook commands.",
            min_val=2,
            max_val=60,
        ),
    },
    "rules_sync": {
        "enabled": _spec(
            "bool",
            True,
            "Enable cross-surface discipline and precision/linguistics rule synchronization.",
        ),
        "include_discipline": _spec(
            "bool",
            True,
            "Sync Omni Token, Context, Auto-Handoff & Swarm Discipline rules.",
        ),
        "include_precision_linguistics": _spec(
            "bool",
            True,
            "Sync Omni Precision-Boundary, Anti-False-Positive & Omni-Linguistics rules.",
        ),
        "auto_backup": _spec(
            "bool",
            True,
            "Create timestamped backups before modifying existing client rule or config files.",
        ),
        "max_rule_bytes": _spec(
            "int",
            4_096,
            "Maximum byte budget enforced per synced rule block.",
            min_val=1_024,
            max_val=16_384,
        ),
        "interchange_format": _spec(
            "enum",
            "toon",
            "Default compact LLM-native interchange format for agent-to-agent payloads.",
            choices=("json", "yaml", "markdown", "toon", "symbols"),
        ),
    },
    "mcp_parity": {
        "enabled": _spec(
            "bool",
            True,
            "Enable cross-host MCP parity checks and auto-wiring.",
        ),
        "default_profile": _spec(
            "enum",
            "core-coding",
            "Default MCP profile applied by omni-wire and omni-setup.",
            choices=("minimal", "core-coding", "web-automation", "full-creative", "custom"),
        ),
        "compact_gateway": _spec(
            "bool",
            True,
            "Prefer compact 5-tool meta-gateway routing to minimize schema token overhead.",
        ),
        "preserve_user_servers": _spec(
            "bool",
            True,
            "Never clobber pre-existing user MCP servers during wire-all operations.",
        ),
        "auto_sync_hosts": _spec(
            "bool",
            True,
            "Sync golden MCP server entries across installed Desktop/CLI surfaces.",
        ),
    },
    "swarm": {
        "auto_teardown_monitor": _spec(
            "bool",
            True,
            "Enforce immediate teardown of swarm_monitor and helper workers upon phase completion.",
        ),
        "max_workers": _spec(
            "int",
            6,
            "Default concurrency cap for spawned swarm workers.",
            min_val=1,
            max_val=32,
        ),
        "default_workspace_mode": _spec(
            "enum",
            "share",
            "Default workspace isolation mode for editing swarm workers.",
            choices=("inherit", "share", "branch"),
        ),
        "monitor_idle_timeout_sec": _spec(
            "int",
            300,
            "Idle seconds after which a swarm monitor is considered stale and ready for teardown.",
            min_val=30,
            max_val=3_600,
        ),
        "require_disjoint_files": _spec(
            "bool",
            True,
            "Prefer assigning disjoint file ownership across parallel workers.",
        ),
    },
    "token_governor": {
        "preset": _spec(
            "enum",
            "omni-optimal",
            "Active token-governor / auto-compact preset.",
            env="OMNI_COMPACT_PRESET",
            choices=("omni-optimal", "quota-saver", "balanced-300k", "deep-research"),
        ),
        "cache_ttl_seconds": _spec(
            "int",
            300,
            "Expected prompt-cache warm TTL window in seconds.",
            env="OMNI_CACHE_TTL_SECONDS",
            min_val=30,
            max_val=7_200,
        ),
        "max_files_per_sprint": _spec(
            "int",
            5,
            "Recommended upper bound of modified files per warm-cache sprint.",
            env="OMNI_MAX_FILES_PER_TASK",
            min_val=1,
            max_val=25,
        ),
        "max_consecutive_retries": _spec(
            "int",
            2,
            "2-try stop rule threshold before pivoting or handing off.",
            env="OMNI_MAX_CONSECUTIVE_RETRIES",
            min_val=1,
            max_val=10,
        ),
        "forbid_per_prompt_compact": _spec(
            "bool",
            True,
            "Warn against per-prompt compaction anti-patterns that bust prompt caching.",
        ),
        "auto_compact_override": _spec(
            "str",
            "180K",
            "Target AGY_CLI_AUTO_COMPACT_OVERRIDE value.",
            env="AGY_CLI_AUTO_COMPACT_OVERRIDE",
        ),
        "claude_autocompact_pct": _spec(
            "int",
            70,
            "Target CLAUDE_AUTOCOMPACT_PCT_OVERRIDE percentage (1-100).",
            env="CLAUDE_AUTOCOMPACT_PCT_OVERRIDE",
            min_val=1,
            max_val=100,
        ),
    },
    "peer_review": {
        "auto_codex_review": _spec(
            "bool",
            True,
            "Enable automatic independent peer review via Codex/Antigravity consult_peer on major deliverables.",
            env="OMNI_AUTO_CODEX_REVIEW",
        ),
        "tier": _spec(
            "enum",
            "balanced",
            "Default peer-review effort tier (fast | balanced | deep | maximum).",
            env="OMNI_PEER_REVIEW_TIER",
            choices=("fast", "balanced", "deep", "maximum"),
        ),
        "prefer_mcp_bridge": _spec(
            "bool",
            True,
            "Prefer MCP consult_peer bridge before falling back to CLI invocation.",
        ),
        "require_evidence_links": _spec(
            "bool",
            True,
            "Require concrete file/line evidence in peer review checklists.",
        ),
        "timeout_sec": _spec(
            "int",
            120,
            "Timeout in seconds for peer review invocations.",
            min_val=10,
            max_val=600,
        ),
    },
    "ui_and_cli": {
        "theme": _spec(
            "enum",
            "omni-dark",
            "GUI color theme for omni-gui Control Center.",
            choices=("omni-dark", "high-contrast", "slate"),
        ),
        "default_output_format": _spec(
            "enum",
            "human",
            "Default CLI formatting preference when --json/--format is omitted.",
            choices=("human", "json", "yaml", "markdown", "toon"),
        ),
        "utf8_stdio": _spec(
            "bool",
            True,
            "Force UTF-8 stdio reconfiguration on startup (recommended on Windows).",
        ),
        "notifications_enabled": _spec(
            "bool",
            True,
            "Emit concise status banners/links for auto-handoff and watchdog actions.",
        ),
    },
    "rescue": {
        "enabled": _spec(
            "bool",
            True,
            "Enable zero-loss streaming full-history rescue for >180K and >1M+ token sessions.",
            env="OMNI_RESCUE_ENABLED",
        ),
        "max_backscan_bytes": _spec(
            "int",
            16_777_216,
            "Maximum backwards chunk-stepping scan window (bytes) when last JSONL line exceeds tail_bytes.",
            env="OMNI_RESCUE_MAX_BACKSCAN_BYTES",
            min_val=65_536,
            max_val=134_217_728,
        ),
        "stream_full_history": _spec(
            "bool",
            True,
            "Stream entire transcript line-by-line in O(1) RAM to recover head mission, mid-chat pivots, edits, and checks.",
            env="OMNI_RESCUE_STREAM_FULL",
        ),
        "include_brain_artifacts": _spec(
            "bool",
            True,
            "Merge conversation artifacts (task.md, implementation_plan.md, walkthrough.md) into rescued intent.",
            env="OMNI_RESCUE_INCLUDE_ARTIFACTS",
        ),
        "write_forensic_dossier": _spec(
            "bool",
            True,
            "Persist full lossless redacted Forensic Dossier (.json + .md) alongside the <=500-word Phase Handoff.",
            env="OMNI_RESCUE_WRITE_DOSSIER",
        ),
        "max_user_directives_in_handoff": _spec(
            "int",
            12,
            "Maximum chronological user directives/pivots embedded in rescue dossier highlights.",
            min_val=3,
            max_val=50,
        ),
        "max_files_in_handoff": _spec(
            "int",
            12,
            "Maximum active/settled files included in the rescue file map.",
            min_val=3,
            max_val=50,
        ),
        "max_dead_ends_in_handoff": _spec(
            "int",
            8,
            "Maximum distinct failures/dead ends carried forward during rescue.",
            min_val=2,
            max_val=30,
        ),
        "cumulative_warn_tokens": _spec(
            "int",
            1_000_000,
            "Cumulative lifetime token threshold flagging a session for forensic rescue.",
            env="OMNI_RESCUE_CUMULATIVE_WARN",
            min_val=100_000,
            max_val=50_000_000,
        ),
        "output_bloat_warn_tokens": _spec(
            "int",
            250_000,
            "Cumulative output token threshold flagging output bloat for rescue.",
            env="OMNI_RESCUE_OUTPUT_WARN",
            min_val=50_000,
            max_val=10_000_000,
        ),
        "auto_rescue_on_oversized_line": _spec(
            "bool",
            True,
            "Automatically fall back to backwards chunk-stepping when a single JSONL line exceeds tail_bytes.",
        ),
        "scan_all_surfaces": _spec(
            "bool",
            True,
            "Scan Antigravity, Claude Code, Codex, and Gemini CLI transcript stores during rescue-all.",
        ),
    },
    "mission_tracking": {
        "enabled": _spec(
            "bool",
            True,
            "Continuously track original mission, directive pivots, modified files, and checks from turn 1.",
            env="OMNI_MISSION_TRACKING_ENABLED",
        ),
        "capture_user_prompts": _spec(
            "bool",
            True,
            "Append redacted user directives into the live per-conversation Mission Ledger.",
        ),
        "capture_file_edits": _spec(
            "bool",
            True,
            "Record edited/created file paths into the live per-conversation Mission Ledger.",
        ),
        "capture_test_outcomes": _spec(
            "bool",
            True,
            "Record verification command pass/fail outcomes into the Mission Ledger.",
        ),
        "max_directives_per_session": _spec(
            "int",
            200,
            "Maximum stored directives per conversation in the Mission Ledger.",
            min_val=10,
            max_val=1_000,
        ),
        "mirror_to_artifact_dir": _spec(
            "bool",
            True,
            "Mirror live Mission Ledger snapshot into <artifactDirectoryPath>/scratch/ when available.",
        ),
        "redact_before_persist": _spec(
            "bool",
            True,
            "Always redact secrets and personal home paths before writing Mission Ledger state.",
        ),
    },
    "model_routing": {
        "strategy": _spec(
            "enum",
            "adaptive",
            "Global model & backend routing strategy across subscriptions, gateways, APIs, Codexless, and local weights.",
            env="OMNI_MODEL_ROUTING_STRATEGY",
            choices=("adaptive", "subscription_first", "local_first", "cost_saver", "frontier_max", "custom_pinned"),
        ),
        "allow_any_discovered_model": _spec(
            "bool",
            True,
            "Permit routing to ANY discovered or explicitly requested model ID without fixed whitelist lock-in.",
            env="OMNI_ALLOW_ANY_MODEL",
        ),
        "auto_discover_cli_models": _spec(
            "bool",
            True,
            "Auto-discover models from CLI subscription catalogs (Codex, Antigravity, Claude Code, Gemini CLI, OpenCode).",
        ),
        "auto_discover_local_servers": _spec(
            "bool",
            True,
            "Auto-probe local & gateway HTTP servers (OmniRoute, Codexless, Ollama, LM Studio, llama.cpp, vLLM, ComfyUI).",
        ),
        "auto_discover_weight_files": _spec(
            "bool",
            True,
            "Auto-scan local model weight caches (.gguf, .safetensors, .onnx, .pt, HuggingFace Hub, Ollama manifests).",
        ),
        "auto_course_correct": _spec(
            "bool",
            True,
            "Automatically course-correct across healthy subscriptions, Codexless, OmniRoute, APIs, and local weights on quota/auth/context failures.",
            env="OMNI_AUTO_COURSE_CORRECT",
        ),
        "prefer_codexless_zero_token": _spec(
            "bool",
            True,
            "Prefer live Codexless bridge (:8766) for zero-token bulk file, Excel, browser, and IDE operations.",
        ),
        "preferred_fast_family": _spec(
            "str",
            "auto",
            "Preferred fast-tier model family/variant or exact ID (e.g. auto, luna, carbon, flash, mini, haiku).",
        ),
        "preferred_balanced_family": _spec(
            "str",
            "auto",
            "Preferred balanced-tier model family/variant or exact ID (e.g. auto, sol, hydrogen, sonnet).",
        ),
        "preferred_deep_family": _spec(
            "str",
            "auto",
            "Preferred deep/maximum-tier model family/variant or exact ID (e.g. auto, astra, neon, opus).",
        ),
        "preferred_vision_family": _spec(
            "str",
            "auto",
            "Preferred vision/computer-use model family/variant or exact ID (e.g. auto, terra, vision).",
        ),
        "preferred_effort": _spec(
            "enum",
            "auto",
            "Default reasoning effort preference across adaptive model selection.",
            choices=("auto", "none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"),
        ),
        "extra_weight_dirs": _spec(
            "str",
            "",
            "Optional semicolon/comma-separated extra local directories to scan for model weight files.",
            env="OMNI_EXTRA_WEIGHT_DIRS",
        ),
        "discover_any_api_key": _spec(
            "bool",
            True,
            "Automatically detect any configured *_API_KEY / *_ACCESS_TOKEN provider (names & sources only, never exposing secret values).",
        ),
    },
    "permissions": {
        "profile": _spec(
            "enum",
            "standard",
            "Cross-surface permission posture applied across agent CLIs, IDEs, and terminals.",
            env="OMNI_PERMISSIONS_PROFILE",
            choices=("standard", "autonomous", "full_local", "paranoid"),
        ),
        "auto_sync_on_wire": _spec(
            "bool",
            True,
            "Automatically synchronize permissions across detected surfaces, IDEs, and terminals during omni-wire wire-all.",
            env="OMNI_PERMISSIONS_AUTO_SYNC",
        ),
        "allow_elevation": _spec(
            "bool",
            True,
            "Allow Omni CLI/MCP tools (omni-elevate, omni_execute_command elevate=true) to request sanctioned OS elevation.",
            env="OMNI_ALLOW_ELEVATION",
        ),
        "elevation_mode": _spec(
            "enum",
            "prompt_uac",
            "Sanctioned OS elevation behavior (prompt_uac | auto_if_already_elevated | deny).",
            env="OMNI_ELEVATION_MODE",
            choices=("prompt_uac", "auto_if_already_elevated", "deny"),
        ),
        "update_agent_surfaces": _spec(
            "bool",
            True,
            "Update permissions across Antigravity, Antigravity CLI, Gemini CLI, Claude Code, Codex, and OpenCode.",
        ),
        "update_ides": _spec(
            "bool",
            True,
            "Update workspace trust and agent permissions in installed IDEs/apps (Antigravity, Antigravity IDE, VS Code, Cursor).",
        ),
        "update_terminals": _spec(
            "bool",
            True,
            "Manage elevated Admin terminal profiles (Windows Terminal) and PowerShell CurrentUser execution policy.",
        ),
        "elevate_default_terminal": _spec(
            "bool",
            False,
            "Set profiles.defaults.elevate=true in Windows Terminal (when False, keeps dedicated Omni Admin profiles instead).",
        ),
        "powershell_execution_policy": _spec(
            "enum",
            "RemoteSigned",
            "Target PowerShell CurrentUser execution policy when syncing terminal permissions.",
            choices=("preserve", "RemoteSigned", "Bypass"),
        ),
    },
    "lineage_kinship": {
        "enabled": _spec(
            "bool",
            True,
            "Enable Omni-Lineage kinship graph and automatic ancestor/sibling/family/cousin recall across CLIs, IDEs, chats, and clouds.",
            env="OMNI_LINEAGE_ENABLED",
        ),
        "auto_recall_on_handoff": _spec(
            "bool",
            True,
            "Automatically recall ancestor and sibling pointers whenever a phase handoff or continuation starts.",
            env="OMNI_LINEAGE_AUTO_HANDOFF",
        ),
        "auto_consult_on_error_streak": _spec(
            "bool",
            True,
            "Automatically consult ancestors, family, and cousins when consecutive errors reach error_streak_threshold.",
            env="OMNI_LINEAGE_AUTO_ERROR_STREAK",
        ),
        "error_streak_threshold": _spec(
            "int",
            2,
            "Consecutive failures in the same operation family before automatic kin consultation triggers.",
            min_val=1,
            max_val=10,
        ),
        "auto_consult_on_file_overlap": _spec(
            "bool",
            True,
            "Automatically recall sibling/family pointers when editing files or repos owned by another active kin.",
        ),
        "auto_consult_on_stalled_kin": _spec(
            "bool",
            True,
            "Flag stalled kin with confirmed idle + pending work (expired heartbeat alone remains unknown).",
        ),
        "auto_consult_on_cloud_chat_drift": _spec(
            "bool",
            True,
            "Automatically consult cloud/chat cousin pointers when drift is detected across GitHub/Cloudflare/Firebase/Chat connectors.",
        ),
        "include_surfaces": _spec(
            "str",
            "cli,ide,chat,cloud",
            "Comma-separated kinship scopes to index (cli, ide, chat, cloud).",
            env="OMNI_LINEAGE_SURFACES",
        ),
        "max_ancestor_depth": _spec(
            "int",
            8,
            "Maximum parent hops walked when reconstructing ancestor/descendant chains.",
            min_val=1,
            max_val=32,
        ),
        "max_kin_hops": _spec(
            "int",
            2,
            "Hard recursion hop limit preventing chained kin consultation loops.",
            min_val=1,
            max_val=5,
        ),
        "max_recall_tokens": _spec(
            "int",
            1_500,
            "Maximum token budget for sanitized read-only kin recall digests.",
            min_val=300,
            max_val=8_000,
        ),
        "cooldown_seconds": _spec(
            "int",
            300,
            "Per-(session, trigger) cooldown seconds in the atomic lineage claim store.",
            min_val=0,
            max_val=86_400,
        ),
    },
    "capability_forge": {
        "enabled": _spec(
            "bool",
            True,
            "Enable Omni-Forge universal capability resolver and dynamic on-demand Skill/MCP scaffolder.",
            env="OMNI_FORGE_ENABLED",
        ),
        "auto_resolve_missing": _spec(
            "bool",
            True,
            "Automatically search local skills, MCP catalog, subscription CLIs, chats, and cloud CLIs before declaring a gap.",
        ),
        "auto_scaffold_on_gap": _spec(
            "bool",
            True,
            "Allow deterministic quarantined scaffolding of a new Skill + stdio MCP server + unittest when no existing capability matches.",
        ),
        "quarantine_before_register": _spec(
            "bool",
            True,
            "Keep forged Skills and MCP servers isolated in quarantine until fresh-process verification and explicit approval.",
        ),
        "require_smoke_test_pass": _spec(
            "bool",
            True,
            "Require fresh-process stdlib unittest smoke test and SHA-256 manifest verification before promotion.",
        ),
        "default_network_access": _spec(
            "bool",
            False,
            "Default network_access flag written to forged MCP server manifests (False = fail-closed offline).",
        ),
        "prefer_subscriptions_first": _spec(
            "bool",
            True,
            "Always route through signed-in subscription CLIs/connectors (Claude, Codex/ChatGPT, Antigravity, Gemini) before APIs.",
            env="OMNI_PREFER_SUBSCRIPTIONS",
        ),
        "allow_paid_api_fallback": _spec(
            "bool",
            False,
            "Fail-closed guard: refuse silent fallback to paid API billing unless explicitly enabled.",
            env="OMNI_ALLOW_PAID_API_FALLBACK",
        ),
        "subscription_cli_order": _spec(
            "str",
            "claude,codex,agy,gemini,opencode",
            "Comma-separated priority order of signed-in subscription CLIs inspected by Omni-Forge.",
        ),
        "omni_method_receipt_required": _spec(
            "bool",
            True,
            "Require machine-checkable Omni-Method typed JSON verification receipts on forged capabilities.",
        ),
    },
    "bot_fleet": {
        "enabled": _spec(
            "bool",
            True,
            "Enable Omni Bot Fleet persistent named AI employees, per-bot routing, anywhere inbox, and playbooks.",
            env="OMNI_BOT_FLEET_ENABLED",
        ),
        "default_billing_policy": _spec(
            "enum",
            "subscription_first",
            "Default per-bot billing policy (subscription_first | local_only | allow_paid_api).",
            choices=("subscription_first", "local_only", "allow_paid_api"),
        ),
        "default_provider": _spec(
            "str",
            "auto",
            "Default provider for newly created bots (auto, claude, codex, agy, gemini, opencode, ollama).",
        ),
        "default_model": _spec(
            "str",
            "auto",
            "Default model ID or 'auto' adaptive routing for newly created bots.",
        ),
        "max_concurrent_bots": _spec(
            "int",
            4,
            "Maximum concurrent bots dispatched in parallel.",
            min_val=1,
            max_val=16,
        ),
        "inbox_max_items": _spec(
            "int",
            200,
            "Maximum retained anywhere-drop items per bot inbox.jsonl.",
            min_val=10,
            max_val=5_000,
        ),
        "memory_max_entries": _spec(
            "int",
            500,
            "Maximum retained lesson entries per bot memory.jsonl.",
            min_val=20,
            max_val=10_000,
        ),
        "auto_route_by_task": _spec(
            "bool",
            True,
            "Allow automatic specialist bot selection based on dropped task/playbook triggers.",
        ),
        "allow_anywhere_context_drop": _spec(
            "bool",
            True,
            "Allow dropping sanitized files, clipboard text, and CLI context into bot inboxes from any folder.",
        ),
        "require_omni_method_receipt": _spec(
            "bool",
            True,
            "Require Omni-Method verification receipts for bot-executed engineering tasks.",
        ),
    },
    "cua_driver": {
        "enabled": _spec(
            "bool",
            True,
            "Enable Computer-Use 2.0 orchestration (Cua Driver + Gemini CUA + DeepSeek DSH CUA + Kinetic).",
            env="OMNI_CUA_ENABLED",
        ),
        "preferred_backend": _spec(
            "enum",
            "cua_driver",
            "Preferred CUA execution backend (cua_driver | deepseek_cua | gemini_cua | omni_senses).",
            choices=("cua_driver", "deepseek_cua", "gemini_cua", "omni_senses"),
        ),
        "consent_mode": _spec(
            "enum",
            "elicit",
            "Default per-app CUA consent policy (elicit | allow | deny).",
            choices=("elicit", "allow", "deny"),
            env="DSH_CUA_CONSENT",
        ),
        "background_first": _spec(
            "bool",
            True,
            "Prefer background OS accessibility actions via element_token over focus-stealing mouse coordinates.",
        ),
        "require_screenshot_for_coords": _spec(
            "bool",
            True,
            "Enforce SCREENSHOT_REQUIRED & WINDOW_CHANGED geometry checks before coordinate fallback clicks.",
        ),
        "cjk_clipboard_input": _spec(
            "bool",
            True,
            "Automatically route CJK / non-ASCII text input through clipboard paste (DSH invariant).",
        ),
        "gemini_coord_scale": _spec(
            "int",
            999,
            "Normalized coordinate grid ceiling used by Gemini Computer Use translation.",
            min_val=100,
            max_val=10_000,
        ),
        "show_agent_cursor_overlay": _spec(
            "bool",
            True,
            "Allow session-colored agent cursor overlays during background Cua Driver operations.",
        ),
        "kinetic_default_format": _spec(
            "enum",
            "horizontal",
            "Default video format for Kinetic narrated motion-graphics projects (horizontal | vertical).",
            choices=("horizontal", "vertical"),
        ),
        "audit_operation_events": _spec(
            "bool",
            True,
            "Record cua/operation-submit and consent audit events to ~/.omni-suite/cua/events.jsonl.",
        ),
    },
    "agent_workspace": {
        "enabled": _spec(
            "bool",
            True,
            "Enable Omni Universal Agent Workspace (headless serve/attach, PR review, scoped tool policies, Canvas, completions, plugins).",
            env="OMNI_WORKSPACE_ENABLED",
        ),
        "default_host": _spec("str", "127.0.0.1", "Default bind host for headless omni-workspace serve."),
        "default_port": _spec("int", 8787, "Default port for headless omni-workspace serve.", min_val=1024, max_val=65535),
        "require_bearer_auth": _spec("bool", True, "Require Bearer token authorization on non-health workspace HTTP endpoints."),
        "default_policy_effect": _spec(
            "enum",
            "ask",
            "Fallback policy decision when no explicit allow/deny tool rule matches (allow | deny | ask).",
            choices=("allow", "deny", "ask"),
        ),
        "canvas_validate_syntax": _spec("bool", True, "Validate Python/JSON syntax automatically on every Canvas revision save."),
        "pr_worktree_isolation": _spec("bool", True, "Isolate GitHub PR reviews inside omni-wt/pr-<n> worktrees instead of mutating main."),
        "plugin_require_purity": _spec("bool", True, "Require both rights inspection and AST purity audit before registering local plugins."),
        "completion_default_shell": _spec(
            "enum",
            "powershell",
            "Default shell target for omni-workspace completion (powershell | bash | zsh).",
            choices=("powershell", "bash", "zsh"),
        ),
        "stats_include_telemetry": _spec("bool", True, "Include SQLite token compression telemetry inside omni-workspace stats."),
    },
    "cognitive_radar": {
        "enabled": _spec(
            "bool",
            True,
            "Enable Proactive Ecosystem Radar, Multi-Gate Adversarial Verification, and Pre-Mortem Engine (omni-radar).",
            env="OMNI_RADAR_ENABLED",
        ),
        "auto_premortem_on_high_risk": _spec("bool", True, "Generate an inversion pre-mortem brief before consequential code/release changes."),
        "enforce_ruff_gate": _spec("bool", True, "Run ruff --select F,E9,B static analysis during omni-radar verify when installed."),
        "enforce_purity_strict": _spec("bool", True, "Fail omni-radar verify on any strict AST purity violation."),
        "enforce_ty_gate": _spec("bool", False, "Include Astral ty static typechecker gate during default omni-radar verify."),
        "enforce_bandit_gate": _spec("bool", False, "Include Bandit SAST security scanner gate during default omni-radar verify."),
        "enable_hypothesis_fuzzing": _spec("bool", True, "Run Hypothesis property-based fuzz tests when hypothesis is installed."),
        "stale_git_lock_minutes": _spec("int", 5, "Age threshold in minutes before flagging stale .git/*.lock files.", min_val=1, max_val=1440),
        "check_broken_shims": _spec("bool", True, "Inspect user PATH bin directories for broken .cmd/.bat shims pointing to missing binaries."),
        "default_premortem_domain": _spec(
            "enum",
            "software_engineering",
            "Default domain for omni-radar premortem briefs.",
            choices=("software_engineering", "mcp_harness", "security_audit", "release_publish", "system_ops", "media_pipeline"),
        ),
    },
}

CONFIG_PRESETS: Dict[str, Dict[str, Any]] = {
    "omni-default": {
        "description": "Balanced Omni-optimal defaults: auto_spawn at 180K (warn 150K), RTK balanced, guard balanced, Codex peer review balanced.",
        "overrides": {
            "auto_handoff.enabled": True,
            "auto_handoff.mode": "auto_spawn",
            "auto_handoff.warn_tokens": 150_000,
            "auto_handoff.handoff_tokens": 180_000,
            "auto_handoff.hard_tokens": 195_000,
            "auto_handoff.cooldown_sec": 300,
            "auto_handoff.max_chain_depth": 5,
            "auto_handoff.model_policy": "inherit",
            "auto_handoff.archive_old": False,
            "watchdog.warn_tokens": 150_000,
            "watchdog.critical_tokens": 180_000,
            "rtk_compression.enabled": True,
            "rtk_compression.profile": "balanced",
            "guard_hooks.strictness": "balanced",
            "guard_hooks.risk_threshold": "HIGH",
            "token_governor.preset": "omni-optimal",
            "token_governor.auto_compact_override": "180K",
            "token_governor.claude_autocompact_pct": 70,
            "peer_review.auto_codex_review": True,
            "peer_review.tier": "balanced",
            "permissions.profile": "standard",
            "permissions.allow_elevation": True,
            "permissions.elevation_mode": "prompt_uac",
            "permissions.powershell_execution_policy": "RemoteSigned",
        },
    },
    "omni-autonomous": {
        "description": "Maximum hands-off Omni automation: proactive 175K auto_spawn, watchdog auto-staging, aggressive RTK compression, swarm auto-teardown.",
        "overrides": {
            "auto_handoff.enabled": True,
            "auto_handoff.mode": "auto_spawn",
            "auto_handoff.warn_tokens": 145_000,
            "auto_handoff.handoff_tokens": 175_000,
            "auto_handoff.hard_tokens": 190_000,
            "auto_handoff.cooldown_sec": 180,
            "auto_handoff.max_chain_depth": 8,
            "auto_handoff.clipboard_fallback": True,
            "watchdog.warn_tokens": 145_000,
            "watchdog.critical_tokens": 175_000,
            "watchdog.auto_stage_handoff": True,
            "rtk_compression.enabled": True,
            "rtk_compression.profile": "aggressive",
            "guard_hooks.strictness": "balanced",
            "swarm.auto_teardown_monitor": True,
            "token_governor.preset": "omni-optimal",
            "peer_review.auto_codex_review": True,
            "peer_review.tier": "balanced",
            "permissions.profile": "autonomous",
            "permissions.auto_sync_on_wire": True,
            "permissions.allow_elevation": True,
            "permissions.elevation_mode": "prompt_uac",
            "permissions.update_agent_surfaces": True,
            "permissions.update_ides": True,
            "permissions.update_terminals": True,
            "permissions.powershell_execution_policy": "Bypass",
            "lineage_kinship.enabled": True,
            "lineage_kinship.auto_recall_on_handoff": True,
            "lineage_kinship.auto_consult_on_error_streak": True,
            "lineage_kinship.auto_consult_on_cloud_chat_drift": True,
            "capability_forge.enabled": True,
            "capability_forge.auto_scaffold_on_gap": True,
            "capability_forge.prefer_subscriptions_first": True,
            "capability_forge.allow_paid_api_fallback": False,
        },
    },
    "quota-saver": {
        "description": "Tight token & quota conservation: 100K warn / 120K auto_spawn, <4-file slices, aggressive RTK compression, flash_lite continuation.",
        "overrides": {
            "auto_handoff.enabled": True,
            "auto_handoff.mode": "auto_spawn",
            "auto_handoff.warn_tokens": 100_000,
            "auto_handoff.handoff_tokens": 120_000,
            "auto_handoff.hard_tokens": 135_000,
            "auto_handoff.model_policy": "flash_lite",
            "watchdog.warn_tokens": 100_000,
            "watchdog.critical_tokens": 120_000,
            "rtk_compression.enabled": True,
            "rtk_compression.profile": "aggressive",
            "rtk_compression.max_lines": 80,
            "token_governor.preset": "quota-saver",
            "token_governor.max_files_per_sprint": 4,
            "token_governor.auto_compact_override": "120K",
            "token_governor.claude_autocompact_pct": 60,
            "peer_review.tier": "fast",
        },
    },
    "paranoid-safe": {
        "description": "High-security review-first mode: warn_only handoffs (no auto-spawn), paranoid guard hooks, MEDIUM risk confirmation, deep peer review.",
        "overrides": {
            "auto_handoff.enabled": True,
            "auto_handoff.mode": "warn_only",
            "auto_handoff.archive_old": False,
            "auto_handoff.redact_handoff": True,
            "guard_hooks.enabled": True,
            "guard_hooks.strictness": "paranoid",
            "guard_hooks.risk_threshold": "MEDIUM",
            "guard_hooks.user_prompt_secret_scan": True,
            "rules_sync.auto_backup": True,
            "peer_review.auto_codex_review": True,
            "peer_review.tier": "deep",
            "permissions.profile": "paranoid",
            "permissions.allow_elevation": False,
            "permissions.elevation_mode": "deny",
            "permissions.elevate_default_terminal": False,
            "permissions.powershell_execution_policy": "preserve",
            "lineage_kinship.auto_consult_on_stalled_kin": False,
            "capability_forge.auto_scaffold_on_gap": False,
            "capability_forge.quarantine_before_register": True,
            "capability_forge.default_network_access": False,
            "capability_forge.allow_paid_api_fallback": False,
        },
    },
    "deep-research": {
        "description": "Extended context ceiling for deep architecture audits & multi-file synthesis (250K warn / 300K handoff / 450K hard).",
        "overrides": {
            "auto_handoff.enabled": True,
            "auto_handoff.mode": "auto_spawn",
            "auto_handoff.warn_tokens": 250_000,
            "auto_handoff.handoff_tokens": 300_000,
            "auto_handoff.hard_tokens": 450_000,
            "auto_handoff.max_chain_depth": 10,
            "watchdog.warn_tokens": 250_000,
            "watchdog.critical_tokens": 300_000,
            "rtk_compression.profile": "lossless",
            "rtk_compression.max_lines": 200,
            "token_governor.preset": "deep-research",
            "token_governor.max_files_per_sprint": 8,
            "token_governor.auto_compact_override": "500K",
            "token_governor.claude_autocompact_pct": 83,
            "peer_review.auto_codex_review": True,
            "peer_review.tier": "deep",
        },
    },
    "manual-only": {
        "description": "Opt out of automatic spawning and auto peer review while keeping safety guards and watchdog warnings available.",
        "overrides": {
            "auto_handoff.enabled": False,
            "auto_handoff.mode": "warn_only",
            "watchdog.auto_stage_handoff": False,
            "peer_review.auto_codex_review": False,
        },
    },
}


def get_config_path(
    config_path: Optional[Union[str, Path]] = None,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Path:
    """Resolve canonical Omni Suite config.json path."""
    if config_path is not None and str(config_path).strip():
        return Path(config_path).expanduser()
    env_cfg = os.environ.get("OMNI_CONFIG_PATH", "").strip()
    if env_cfg and omni_home is None:
        return Path(env_cfg).expanduser()
    base = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()
    return base / "config.json"


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _backup_file(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bak = path.with_name(f"{path.name}.{stamp}.bak")
    idx = 1
    while bak.exists():
        bak = path.with_name(f"{path.name}.{stamp}.{idx}.bak")
        idx += 1
    shutil.copy2(path, bak)
    return str(bak)


def default_config() -> Dict[str, Any]:
    """Return a fresh deep copy of the default configuration dictionary."""
    cfg: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "preset": "omni-default",
    }
    for section, fields in CONFIG_SCHEMA.items():
        cfg[section] = {key: copy.deepcopy(meta["default"]) for key, meta in fields.items()}
    return cfg


def count_schema_options() -> int:
    """Return total number of configurable schema keys across all categories."""
    return sum(len(fields) for fields in CONFIG_SCHEMA.values())


def list_option_keys() -> List[str]:
    """Return sorted list of all dotted ``section.key`` option paths."""
    keys: List[str] = []
    for section, fields in CONFIG_SCHEMA.items():
        for key in fields:
            keys.append(f"{section}.{key}")
    return keys


def get_config_schema() -> Dict[str, Any]:
    """Return full machine-readable schema metadata for CLI, MCP, and GUI."""
    return {
        "ok": True,
        "schema_version": SCHEMA_VERSION,
        "categories_count": len(CONFIG_SCHEMA),
        "options_count": count_schema_options(),
        "presets_count": len(CONFIG_PRESETS),
        "presets": {name: {"description": p["description"]} for name, p in CONFIG_PRESETS.items()},
        "schema": copy.deepcopy(CONFIG_SCHEMA),
    }


def _parse_dotted_key(dotted_key: str) -> Tuple[str, str]:
    raw = str(dotted_key or "").strip()
    if "." not in raw:
        raise ValueError(
            f"Option key '{dotted_key}' must use dotted 'section.key' syntax. "
            f"Valid sections: {', '.join(CONFIG_SCHEMA.keys())}"
        )
    section, field = raw.split(".", 1)
    if section not in CONFIG_SCHEMA:
        raise ValueError(
            f"Unknown config section '{section}'. Valid sections: {', '.join(CONFIG_SCHEMA.keys())}"
        )
    if field not in CONFIG_SCHEMA[section]:
        valid_fields = ", ".join(CONFIG_SCHEMA[section].keys())
        raise ValueError(f"Unknown option '{dotted_key}'. Valid keys in '{section}': {valid_fields}")
    return section, field


def _coerce_value(section: str, field: str, raw_value: Any) -> Any:
    meta = CONFIG_SCHEMA[section][field]
    typ = meta["type"]
    dotted = f"{section}.{field}"

    if typ == "bool":
        if isinstance(raw_value, bool):
            val: Any = raw_value
        elif isinstance(raw_value, int) and raw_value in (0, 1):
            val = bool(raw_value)
        elif isinstance(raw_value, str):
            low = raw_value.strip().lower()
            if low in ("true", "1", "yes", "on", "y"):
                val = True
            elif low in ("false", "0", "no", "off", "n"):
                val = False
            else:
                raise ValueError(f"Invalid boolean for '{dotted}': {raw_value!r} (use true/false)")
        else:
            raise ValueError(f"Invalid boolean for '{dotted}': {raw_value!r}")
    elif typ == "int":
        if isinstance(raw_value, bool):
            raise ValueError(f"Invalid integer for '{dotted}': {raw_value!r}")
        try:
            if isinstance(raw_value, str):
                cleaned = raw_value.strip().replace("_", "").replace(",", "")
                val = int(cleaned)
            else:
                val = int(raw_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid integer for '{dotted}': {raw_value!r}") from exc
    elif typ == "float":
        if isinstance(raw_value, bool):
            raise ValueError(f"Invalid float for '{dotted}': {raw_value!r}")
        try:
            val = float(raw_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid float for '{dotted}': {raw_value!r}") from exc
    elif typ == "enum":
        val = str(raw_value).strip()
        choices = meta.get("choices", [])
        if val not in choices:
            # Case-insensitive match helper for convenience (e.g. "high" -> "HIGH")
            matched = next((c for c in choices if str(c).lower() == val.lower()), None)
            if matched is not None:
                val = matched
            else:
                raise ValueError(
                    f"Invalid value {raw_value!r} for '{dotted}'. Allowed: {', '.join(map(str, choices))}"
                )
    elif typ == "str":
        val = "" if raw_value is None else str(raw_value).strip()
    elif typ == "dict":
        if isinstance(raw_value, dict):
            val = copy.deepcopy(raw_value)
        elif isinstance(raw_value, str):
            txt = raw_value.strip()
            if not txt:
                val = {}
            else:
                try:
                    parsed = json.loads(txt)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSON object for '{dotted}': {exc}") from exc
                if not isinstance(parsed, dict):
                    raise ValueError(f"Expected JSON object for '{dotted}', got {type(parsed).__name__}")
                val = parsed
        else:
            raise ValueError(f"Expected dict/JSON object for '{dotted}', got {type(raw_value).__name__}")
        if dotted == "auto_handoff.per_surface_overrides":
            val = _validate_surface_overrides(val)
    else:
        val = raw_value

    if "min" in meta and val < meta["min"]:
        raise ValueError(f"Value {val} for '{dotted}' is below minimum {meta['min']}")
    if "max" in meta and val > meta["max"]:
        raise ValueError(f"Value {val} for '{dotted}' exceeds maximum {meta['max']}")

    return val


def _validate_surface_overrides(overrides: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    cleaned: Dict[str, Dict[str, Any]] = {}
    allowed_override_keys = {
        "enabled",
        "mode",
        "warn_tokens",
        "handoff_tokens",
        "hard_tokens",
        "cooldown_sec",
        "max_chain_depth",
        "model_policy",
        "custom_model",
        "archive_old",
        "clipboard_fallback",
    }
    for raw_surface, sub in overrides.items():
        s_key = _SURFACE_ALIASES.get(str(raw_surface).strip().lower())
        if s_key is None:
            raise ValueError(
                f"Unknown surface '{raw_surface}' in auto_handoff.per_surface_overrides. "
                f"Supported: {', '.join(SUPPORTED_HANDOFF_SURFACES)}"
            )
        if not isinstance(sub, dict):
            raise ValueError(f"Override for surface '{s_key}' must be an object/dict.")
        sub_clean: Dict[str, Any] = {}
        for k, v in sub.items():
            if k not in allowed_override_keys:
                raise ValueError(
                    f"Unsupported surface override key '{k}' for '{s_key}'. "
                    f"Allowed: {', '.join(sorted(allowed_override_keys))}"
                )
            sub_clean[k] = _coerce_value("auto_handoff", k, v)
        cleaned[s_key] = sub_clean
    return cleaned


def validate_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Validate a full config dictionary (types, bounds, enums, and cross-field invariants)."""
    errors: List[str] = []
    if not isinstance(cfg, dict):
        return {"ok": False, "valid": False, "errors": ["Config root must be a JSON object."]}

    normalized = default_config()
    if "preset" in cfg and isinstance(cfg["preset"], str):
        normalized["preset"] = cfg["preset"]

    for section, fields in CONFIG_SCHEMA.items():
        sec_in = cfg.get(section)
        if sec_in is None:
            continue
        if not isinstance(sec_in, dict):
            errors.append(f"Section '{section}' must be a JSON object.")
            continue
        for key, val in sec_in.items():
            if key not in fields:
                errors.append(f"Unknown config key '{section}.{key}'.")
                continue
            try:
                normalized[section][key] = _coerce_value(section, key, val)
            except ValueError as exc:
                errors.append(str(exc))

    # Cross-field threshold invariants
    ah = normalized["auto_handoff"]
    if ah["warn_tokens"] > ah["handoff_tokens"]:
        errors.append(
            f"auto_handoff.warn_tokens ({ah['warn_tokens']}) cannot exceed "
            f"auto_handoff.handoff_tokens ({ah['handoff_tokens']})."
        )
    if ah["handoff_tokens"] > ah["hard_tokens"]:
        errors.append(
            f"auto_handoff.handoff_tokens ({ah['handoff_tokens']}) cannot exceed "
            f"auto_handoff.hard_tokens ({ah['hard_tokens']})."
        )
    if ah["model_policy"] == "custom" and not ah["custom_model"]:
        errors.append("auto_handoff.custom_model must be set when auto_handoff.model_policy is 'custom'.")

    # Validate effective per-surface threshold ordering after merging overrides onto global auto_handoff
    for surf, sub in (ah.get("per_surface_overrides") or {}).items():
        if not isinstance(sub, dict):
            continue
        eff_warn = int(sub.get("warn_tokens", ah["warn_tokens"]))
        eff_handoff = int(sub.get("handoff_tokens", ah["handoff_tokens"]))
        eff_hard = int(sub.get("hard_tokens", ah["hard_tokens"]))
        if eff_warn > eff_handoff:
            errors.append(
                f"Surface '{surf}' effective warn_tokens ({eff_warn}) cannot exceed handoff_tokens ({eff_handoff})."
            )
        if eff_handoff > eff_hard:
            errors.append(
                f"Surface '{surf}' effective handoff_tokens ({eff_handoff}) cannot exceed hard_tokens ({eff_hard})."
            )

    wd = normalized["watchdog"]
    if wd["warn_tokens"] > wd["critical_tokens"]:
        errors.append(
            f"watchdog.warn_tokens ({wd['warn_tokens']}) cannot exceed "
            f"watchdog.critical_tokens ({wd['critical_tokens']})."
        )

    return {
        "ok": len(errors) == 0,
        "valid": len(errors) == 0,
        "errors": errors,
        "config": normalized,
    }


def load_config(
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    apply_env: bool = True,
    include_sources: bool = False,
) -> Dict[str, Any]:
    """Load merged Omni Suite configuration: defaults -> config.json -> env overrides.

    Fails open on unreadable/corrupt disk JSON by falling back to defaults and recording
    any load warning rather than crashing hooks or CLI invocations.
    """
    path = get_config_path(config_path, omni_home=omni_home)
    cfg = default_config()
    sources: Dict[str, str] = {k: "default" for k in list_option_keys()}
    file_exists = path.is_file()
    warnings: List[str] = []

    if file_exists:
        try:
            loaded = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict):
                if isinstance(loaded.get("preset"), str) and loaded["preset"].strip():
                    cfg["preset"] = loaded["preset"].strip()
                for section, fields in CONFIG_SCHEMA.items():
                    sec_data = loaded.get(section)
                    if not isinstance(sec_data, dict):
                        continue
                    for key in fields:
                        if key in sec_data:
                            try:
                                cfg[section][key] = _coerce_value(section, key, sec_data[key])
                                sources[f"{section}.{key}"] = "file"
                            except ValueError as exc:
                                warnings.append(f"Ignored invalid file value for {section}.{key}: {exc}")
            else:
                warnings.append(f"Config file {path} is not a JSON object; using defaults.")
        except Exception as exc:
            warnings.append(f"Failed to parse config file {path}: {exc}; using defaults.")

    if apply_env:
        for section, fields in CONFIG_SCHEMA.items():
            for key, meta in fields.items():
                env_name = meta.get("env")
                if not env_name:
                    continue
                env_val = os.environ.get(env_name)
                if env_val is None or not str(env_val).strip():
                    continue
                try:
                    cfg[section][key] = _coerce_value(section, key, env_val)
                    sources[f"{section}.{key}"] = f"env:{env_name}"
                except ValueError as exc:
                    warnings.append(f"Ignored invalid env {env_name}: {exc}")

    # Soft clamp cross-field invariants if env override caused partial drift
    if cfg["auto_handoff"]["warn_tokens"] > cfg["auto_handoff"]["handoff_tokens"]:
        cfg["auto_handoff"]["handoff_tokens"] = cfg["auto_handoff"]["warn_tokens"]
    if cfg["auto_handoff"]["handoff_tokens"] > cfg["auto_handoff"]["hard_tokens"]:
        cfg["auto_handoff"]["hard_tokens"] = cfg["auto_handoff"]["handoff_tokens"]
    if cfg["watchdog"]["warn_tokens"] > cfg["watchdog"]["critical_tokens"]:
        cfg["watchdog"]["critical_tokens"] = cfg["watchdog"]["warn_tokens"]

    if include_sources:
        return {
            "ok": True,
            "config_path": str(path),
            "file_exists": file_exists,
            "schema_version": SCHEMA_VERSION,
            "options_count": count_schema_options(),
            "preset": cfg.get("preset", "omni-default"),
            "config": cfg,
            "sources": sources,
            "warnings": warnings,
        }
    return cfg


def save_config(
    cfg: Dict[str, Any],
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    backup: bool = False,
) -> Dict[str, Any]:
    """Validate and atomically persist configuration to disk."""
    check = validate_config(cfg)
    if not check["valid"]:
        raise ValueError("; ".join(check["errors"]))
    path = get_config_path(config_path, omni_home=omni_home)
    backup_path = _backup_file(path) if (backup and path.is_file()) else None
    to_write = dict(check["config"])
    to_write["schema_version"] = SCHEMA_VERSION
    to_write["updated_at"] = _utc_now_iso()
    _atomic_write_json(path, to_write)
    return {
        "ok": True,
        "config_path": str(path),
        "backup_path": backup_path,
        "preset": to_write.get("preset", "custom"),
        "config": to_write,
    }


def get_option(
    dotted_key: str,
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    apply_env: bool = True,
) -> Dict[str, Any]:
    """Retrieve a single option value, schema metadata, and provenance."""
    section, field = _parse_dotted_key(dotted_key)
    loaded = load_config(
        config_path=config_path,
        omni_home=omni_home,
        apply_env=apply_env,
        include_sources=True,
    )
    val = loaded["config"][section][field]
    return {
        "ok": True,
        "key": f"{section}.{field}",
        "value": val,
        "source": loaded["sources"].get(f"{section}.{field}", "default"),
        "meta": copy.deepcopy(CONFIG_SCHEMA[section][field]),
        "config_path": loaded["config_path"],
    }


def set_option(
    dotted_key: str,
    raw_value: Any,
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    backup: bool = False,
) -> Dict[str, Any]:
    """Validate, coerce, and persist a single dotted option in config.json."""
    section, field = _parse_dotted_key(dotted_key)
    coerced = _coerce_value(section, field, raw_value)
    cfg = load_config(config_path=config_path, omni_home=omni_home, apply_env=False)
    old_val = cfg[section][field]
    cfg[section][field] = coerced
    cfg["preset"] = "custom"
    saved = save_config(cfg, config_path=config_path, omni_home=omni_home, backup=backup)
    return {
        "ok": True,
        "key": f"{section}.{field}",
        "old_value": old_val,
        "value": coerced,
        "config_path": saved["config_path"],
        "backup_path": saved["backup_path"],
    }


def set_many_options(
    updates: Dict[str, Any],
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    backup: bool = True,
) -> Dict[str, Any]:
    """Atomically validate and update multiple dotted options in one transaction."""
    if not isinstance(updates, dict) or not updates:
        raise ValueError("updates must be a non-empty dict of dotted_key -> value")
    cfg = load_config(config_path=config_path, omni_home=omni_home, apply_env=False)
    applied: Dict[str, Any] = {}
    for dotted_key, raw_value in updates.items():
        section, field = _parse_dotted_key(dotted_key)
        coerced = _coerce_value(section, field, raw_value)
        cfg[section][field] = coerced
        applied[f"{section}.{field}"] = coerced
    cfg["preset"] = "custom"
    saved = save_config(cfg, config_path=config_path, omni_home=omni_home, backup=backup)
    return {
        "ok": True,
        "updated_count": len(applied),
        "updated": applied,
        "config_path": saved["config_path"],
        "backup_path": saved["backup_path"],
    }


def apply_preset(
    preset_name: str,
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    backup: bool = True,
) -> Dict[str, Any]:
    """Apply a named Omni configuration preset cleanly onto defaults and persist."""
    key = str(preset_name or "").strip().lower()
    if key not in CONFIG_PRESETS:
        raise ValueError(f"Unknown config preset '{preset_name}'. Available: {', '.join(CONFIG_PRESETS.keys())}")
    preset = CONFIG_PRESETS[key]
    cfg = default_config()
    cfg["preset"] = key
    for dotted, val in preset["overrides"].items():
        section, field = _parse_dotted_key(dotted)
        cfg[section][field] = _coerce_value(section, field, val)
    saved = save_config(cfg, config_path=config_path, omni_home=omni_home, backup=backup)
    return {
        "ok": True,
        "preset": key,
        "description": preset["description"],
        "config_path": saved["config_path"],
        "backup_path": saved["backup_path"],
        "config": saved["config"],
    }


def reset_config(
    *,
    section: Optional[str] = None,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    backup: bool = True,
) -> Dict[str, Any]:
    """Reset either one section or the entire configuration back to defaults."""
    if section is not None and str(section).strip():
        sec = str(section).strip()
        if sec not in CONFIG_SCHEMA:
            raise ValueError(f"Unknown config section '{sec}'. Valid: {', '.join(CONFIG_SCHEMA.keys())}")
        cfg = load_config(config_path=config_path, omni_home=omni_home, apply_env=False)
        cfg[sec] = copy.deepcopy(default_config()[sec])
        cfg["preset"] = "custom"
        saved = save_config(cfg, config_path=config_path, omni_home=omni_home, backup=backup)
        return {
            "ok": True,
            "reset_scope": sec,
            "config_path": saved["config_path"],
            "backup_path": saved["backup_path"],
            "config": saved["config"],
        }
    cfg = default_config()
    saved = save_config(cfg, config_path=config_path, omni_home=omni_home, backup=backup)
    return {
        "ok": True,
        "reset_scope": "all",
        "config_path": saved["config_path"],
        "backup_path": saved["backup_path"],
        "config": saved["config"],
    }


def export_config(
    output_path: Optional[Union[str, Path]] = None,
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    include_env: bool = False,
) -> Dict[str, Any]:
    """Export portable configuration JSON (optionally writing to ``output_path``)."""
    cfg = load_config(config_path=config_path, omni_home=omni_home, apply_env=include_env)
    portable: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "preset": cfg.get("preset", "omni-default"),
    }
    for section in CONFIG_SCHEMA:
        portable[section] = copy.deepcopy(cfg[section])

    written_path: Optional[str] = None
    if output_path is not None and str(output_path).strip():
        dest = Path(output_path).expanduser()
        _atomic_write_json(dest, portable)
        written_path = str(dest)

    return {
        "ok": True,
        "exported_path": written_path,
        "schema_version": SCHEMA_VERSION,
        "options_count": count_schema_options(),
        "config": portable,
    }


def import_config(
    source_path: Union[str, Path],
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    merge: bool = False,
    backup: bool = True,
) -> Dict[str, Any]:
    """Import and validate configuration from a JSON file."""
    src = Path(source_path).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f"Import file not found: {src}")
    loaded = json.loads(src.read_text(encoding="utf-8", errors="replace"))
    if not isinstance(loaded, dict):
        raise ValueError("Imported config must be a JSON object.")

    if merge:
        base = load_config(config_path=config_path, omni_home=omni_home, apply_env=False)
        for section, sec_val in loaded.items():
            if section in CONFIG_SCHEMA and isinstance(sec_val, dict):
                for k, v in sec_val.items():
                    base[section][k] = v
            elif section == "preset" and isinstance(sec_val, str):
                base["preset"] = sec_val
        candidate = base
    else:
        candidate = loaded

    saved = save_config(candidate, config_path=config_path, omni_home=omni_home, backup=backup)
    return {
        "ok": True,
        "imported_from": str(src),
        "merge": bool(merge),
        "config_path": saved["config_path"],
        "backup_path": saved["backup_path"],
        "config": saved["config"],
    }


def resolve_surface_handoff_options(
    surface: str,
    *,
    config: Optional[Dict[str, Any]] = None,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Return effective ``auto_handoff`` options for a specific surface with overrides applied."""
    cfg = config if isinstance(config, dict) else load_config(config_path=config_path, omni_home=omni_home)
    ah = copy.deepcopy(cfg.get("auto_handoff") or default_config()["auto_handoff"])
    canon = _SURFACE_ALIASES.get(str(surface or "antigravity").strip().lower(), str(surface or "antigravity").strip().lower())
    overrides = ah.get("per_surface_overrides")
    if isinstance(overrides, dict):
        sub = overrides.get(canon)
        if isinstance(sub, dict):
            for k, v in sub.items():
                ah[k] = v
    ah["resolved_surface"] = canon
    return ah


def _build_parser(prog: str = "omni-config") -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--config-path", default=None, dest="config_path", help="Explicit path to config.json.")
    shared.add_argument("--omni-home", default=None, dest="omni_home", help="Override $OMNI_HOME directory.")
    shared.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    shared.add_argument(
        "--format",
        choices=list(interchange.INTERCHANGE_FORMATS),
        default=None,
        dest="output_format",
        help="Emit structured interchange format.",
    )

    parser = argparse.ArgumentParser(
        prog=prog,
        parents=[shared],
        description=f"Omni Suite v{__version__} Unified Configuration Manager ('Options for Absolutely Everything').",
    )
    sub = parser.add_subparsers(dest="subcommand")

    p_show = sub.add_parser("show", parents=[shared], help="Show active configuration and provenance.")
    p_show.add_argument("--section", default=None, help="Filter output to a single section.")
    p_show.add_argument("--no-env", action="store_true", dest="no_env", help="Ignore environment variable overrides.")

    p_get = sub.add_parser("get", parents=[shared], help="Get a single dotted section.key option.")
    p_get.add_argument("key", help="Dotted option key (e.g. auto_handoff.mode).")
    p_get.add_argument("--no-env", action="store_true", dest="no_env")

    p_set = sub.add_parser("set", parents=[shared], help="Set a single dotted section.key option.")
    p_set.add_argument("key", help="Dotted option key (e.g. auto_handoff.handoff_tokens).")
    p_set.add_argument("value", help="Option value (coerced & validated against schema).")

    p_reset = sub.add_parser("reset", parents=[shared], help="Reset one section or all options to defaults.")
    p_reset.add_argument("--section", default=None, help="Optional single section to reset.")

    p_preset = sub.add_parser("preset", parents=[shared], help="Apply a named Omni configuration preset.")
    p_preset.add_argument("name", choices=list(CONFIG_PRESETS.keys()), help="Preset name.")

    sub.add_parser("presets", parents=[shared], help="List all available Omni configuration presets.")
    sub.add_parser("schema", parents=[shared], help="Dump full option schema with types, bounds, and env vars.")

    p_exp = sub.add_parser("export", parents=[shared], help="Export portable configuration JSON.")
    p_exp.add_argument("--output", "-o", default=None, dest="output_path", help="Destination file path.")
    p_exp.add_argument("--include-env", action="store_true", dest="include_env")

    p_imp = sub.add_parser("import", parents=[shared], help="Import and validate configuration from a JSON file.")
    p_imp.add_argument("source", help="Source JSON file path.")
    p_imp.add_argument("--merge", action="store_true", help="Merge into existing config instead of replacing.")

    sub.add_parser("validate", parents=[shared], help="Validate active config.json against schema & invariants.")
    return parser


def _emit(payload: Dict[str, Any], *, as_json: bool, output_format: Optional[str]) -> None:
    if output_format:
        print(interchange.render_interchange(payload, fmt=output_format))
    elif as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(payload, indent=2, ensure_ascii=False))


def main(argv: Optional[Sequence[str]] = None, *, prog: str = "omni-config") -> int:
    configure_utf8_stdio()
    parser = _build_parser(prog=prog)
    args = parser.parse_args(list(argv) if argv is not None else None)
    sub = args.subcommand or "show"

    try:
        if sub == "show":
            res = load_config(
                config_path=args.config_path,
                omni_home=args.omni_home,
                apply_env=not bool(getattr(args, "no_env", False)),
                include_sources=True,
            )
            sec = getattr(args, "section", None)
            if sec:
                if sec not in CONFIG_SCHEMA:
                    raise ValueError(f"Unknown section '{sec}'. Valid: {', '.join(CONFIG_SCHEMA.keys())}")
                res = {
                    "ok": True,
                    "config_path": res["config_path"],
                    "section": sec,
                    "values": res["config"][sec],
                    "sources": {k: v for k, v in res["sources"].items() if k.startswith(f"{sec}.")},
                }
        elif sub == "get":
            res = get_option(
                args.key,
                config_path=args.config_path,
                omni_home=args.omni_home,
                apply_env=not bool(getattr(args, "no_env", False)),
            )
        elif sub == "set":
            res = set_option(
                args.key,
                args.value,
                config_path=args.config_path,
                omni_home=args.omni_home,
            )
        elif sub == "reset":
            res = reset_config(
                section=args.section,
                config_path=args.config_path,
                omni_home=args.omni_home,
            )
        elif sub == "preset":
            res = apply_preset(
                args.name,
                config_path=args.config_path,
                omni_home=args.omni_home,
            )
        elif sub == "presets":
            res = {
                "ok": True,
                "presets": {k: {"description": v["description"], "overrides": v["overrides"]} for k, v in CONFIG_PRESETS.items()},
            }
        elif sub == "schema":
            res = get_config_schema()
        elif sub == "export":
            res = export_config(
                args.output_path,
                config_path=args.config_path,
                omni_home=args.omni_home,
                include_env=bool(args.include_env),
            )
        elif sub == "import":
            res = import_config(
                args.source,
                config_path=args.config_path,
                omni_home=args.omni_home,
                merge=bool(args.merge),
            )
        elif sub == "validate":
            cfg = load_config(config_path=args.config_path, omni_home=args.omni_home, apply_env=True)
            res = validate_config(cfg)
            res["config_path"] = str(get_config_path(args.config_path, omni_home=args.omni_home))
        else:
            parser.print_help()
            return 0
    except (ValueError, FileNotFoundError, OSError) as exc:
        err = {"ok": False, "error": str(exc)}
        _emit(err, as_json=bool(args.as_json), output_format=args.output_format)
        return 1

    _emit(res, as_json=bool(args.as_json), output_format=args.output_format)
    return 0 if res.get("ok", True) else 1


__all__ = [
    "SCHEMA_VERSION",
    "SUPPORTED_HANDOFF_MODES",
    "SUPPORTED_HANDOFF_SURFACES",
    "CONFIG_SCHEMA",
    "CONFIG_PRESETS",
    "get_config_path",
    "default_config",
    "count_schema_options",
    "list_option_keys",
    "get_config_schema",
    "validate_config",
    "load_config",
    "save_config",
    "get_option",
    "set_option",
    "set_many_options",
    "apply_preset",
    "reset_config",
    "export_config",
    "import_config",
    "resolve_surface_handoff_options",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
