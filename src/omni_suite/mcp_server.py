"""Portable stdio JSON-RPC 2.0 MCP server and stdlib ``http.server`` OpenAPI/REST server
(``omni-harness``) exposing 32 focused agent-engineering tools.
"""

from __future__ import annotations

import argparse
import hmac
import inspect
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Sequence
from urllib.parse import urlparse

from . import __version__, configure_utf8_stdio
from .context_guard import OmniContextGuard, OmniDialectTranslator
from .harness_engine import OmniHarnessEngine, _atomic_write_text, detect_local_harnesses
from .token_reducer import OPTIMIZER_MODES, run_token_optimizer
from .token_telemetry import get_summary as get_telemetry_summary

PROTOCOL_VERSION = "2024-11-05"

_SKILL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "omni_execute_command",
        "description": "Execute a shell command synchronously with lossless auto-compression and optional OS elevation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "cwd": {"type": "string"},
                "timeout": {"type": "integer", "default": 60},
                "compress_output": {"type": "boolean", "default": True},
                "max_lines": {"type": "integer", "default": 120},
                "label": {"type": "string", "default": ""},
                "elevate": {"type": "boolean", "default": False},
                "shell": {"type": "string", "default": "powershell"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "omni_read_file",
        "description": "Read a text file with line slicing and SHA-256 digest for compare-and-swap (CAS) edits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "omni_write_file",
        "description": "Atomically write a file with optional SHA-256 compare-and-swap (CAS) verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "expected_sha256": {"type": "string"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "omni_patch_file",
        "description": "Atomically replace exact text inside a file with optional SHA-256 CAS check.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "target": {"type": "string"},
                "replacement": {"type": "string"},
                "expected_sha256": {"type": "string"},
                "replace_all": {"type": "boolean", "default": False},
            },
            "required": ["path", "target", "replacement"],
        },
    },
    {
        "name": "omni_search_symbols",
        "description": "Search Python AST and structural code symbols across the active workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "root": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "omni_token_optimizer",
        "description": f"Unified 16-mode token optimizer & MCP profile controller ({', '.join(OPTIMIZER_MODES)}).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": list(OPTIMIZER_MODES)},
                "arguments": {"type": "object", "default": {}},
            },
            "required": ["mode"],
        },
    },
    {
        "name": "omni_memory_recall",
        "description": "Search persistent Markdown/JSONL memory entries by query and/or tags.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "tags": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "omni_memory_remember",
        "description": "Save a durable memory entry to $OMNI_HOME/memory/.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "content": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "source": {"type": "string", "default": "agent"},
            },
            "required": ["key", "content"],
        },
    },
    {
        "name": "omni_todo_write",
        "description": "List, replace, append, or clear persistent TODO items.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "replace", "append", "clear"], "default": "list"},
                "todos": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
    {
        "name": "omni_skill_search",
        "description": "Search local Markdown skills under $OMNI_HOME/skills/.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "omni_skill_read",
        "description": "Read a specific local skill document by name.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "omni_context_guard",
        "description": "Estimate context tokens, perform tool-pair-safe trimming, or translate OpenAI <-> Anthropic messages.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["estimate", "trim", "openai_to_anthropic", "anthropic_to_openai"],
                    "default": "estimate",
                },
                "messages": {"type": "array", "items": {"type": "object"}},
                "system": {"type": "string"},
                "max_tokens": {"type": "integer", "default": 128000},
                "keep_recent": {"type": "integer", "default": 4},
            },
            "required": ["messages"],
        },
    },
    {
        "name": "omni_local_harnesses",
        "description": "Detect installed local AI CLI harnesses and developer runtimes cross-platform.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "omni_system_status",
        "description": "Return harness version, workspace, OMNI_HOME, tool count, and telemetry summary.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "omni_pty_send",
        "description": "Start a stateful interactive PTY/shell session or send input to an active session.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["start", "send"]},
                "session_id": {"type": "string"},
                "command": {"type": "string"},
                "data": {"type": "string"},
                "cwd": {"type": "string"},
                "env": {"type": "object"},
                "append_newline": {"type": "boolean", "default": True},
                "wait_ms": {"type": "integer", "default": 100},
            },
        },
    },
    {
        "name": "omni_pty_read",
        "description": "Read output, inspect status, or stop a stateful interactive PTY/shell session.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["read", "status", "stop"], "default": "read"},
                "session_id": {"type": "string"},
                "max_chars": {"type": "integer", "default": 32000},
                "wait_ms": {"type": "integer", "default": 200},
                "from_start": {"type": "boolean", "default": False},
                "force": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "omni_codex_apply_patch",
        "description": "Apply a Codex V4A Begin/End Patch atomically within workspace boundaries with SHA-256 receipts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "patch_text": {"type": "string"},
                "workspace_root": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["patch_text"],
        },
    },
    {
        "name": "omni_lcu_computer_use",
        "description": "Run decoupled LCU computer-use actions (doctor, scale_coordinates, screenshot_som, screenshot, ocr, ui_tree, click, type, hotkey, window_list, clipboard).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "default": "doctor"},
                "params": {"type": "object", "default": {}},
            },
        },
    },
    {
        "name": "omni_computer_sense_and_act",
        "description": "Route desktop sensing and motor actions (doctor, screenshot, ocr, ui_tree, telemetry, network, fs_snapshot, mouse, keyboard, window, clipboard) to SensoryEngine.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "doctor",
                        "screenshot",
                        "ocr",
                        "ui_tree",
                        "telemetry",
                        "network",
                        "fs_snapshot",
                        "mouse",
                        "keyboard",
                        "window",
                        "clipboard",
                    ],
                    "default": "doctor",
                },
                "params": {"type": "object", "default": {}},
                "dry_run": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "omni_browser_harness",
        "description": "Run decoupled browser harness actions (status, distill_dom, cdp_targets, fetch_distilled).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "default": "status"},
                "params": {"type": "object", "default": {}},
            },
        },
    },
    {
        "name": "omni_long_horizon_loop",
        "description": "Manage persistent plan-act-verify-compact-handoff-governor-adaptive long-horizon execution ledgers under $OMNI_HOME/state/long_horizon/ (status|list|plan|act|verify|compact|handoff|governor|adaptive).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["status", "list", "plan", "act", "verify", "compact", "handoff", "governor", "adaptive"],
                    "default": "status",
                },
                "params": {"type": "object", "default": {}},
                "workspace_root": {"type": "string"},
            },
        },
    },
    {
        "name": "omni_rea_deconstruct",
        "description": "Inspect binaries, archives, Electron .asar files, and static analysis deconstruction playbooks.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_path": {"type": "string", "default": ""},
                "action": {"type": "string", "default": "deconstruct"},
                "max_files": {"type": "integer", "default": 500},
                "query": {"type": "string", "default": ""},
                "symptom": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "omni_pixelworld_peap",
        "description": "Track Plan-Execute-Assess-Polish (PEAP) convergence ledgers under $OMNI_HOME/state/peap/.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "default": "status"},
                "params": {"type": "object", "default": {}},
            },
        },
    },
    {
        "name": "omni_universal_bridge",
        "description": "Cross-agent bridge actions: peers, consult, sync_instructions, env_discover, and portable_registry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["peers", "consult", "sync_instructions", "env_discover", "portable_registry"],
                    "default": "peers",
                },
                "peer": {"type": "string", "default": "auto"},
                "prompt": {"type": "string"},
                "context": {"type": "string", "default": ""},
                "mode": {"type": "string", "default": "review"},
                "model": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
                "timeout": {"type": "integer", "default": 60},
                "env_path": {"type": "string"},
                "workspace_root": {"type": "string"},
                "targets": {"type": "array", "items": {"type": "string"}},
                "title": {"type": "string"},
                "overwrite": {"type": "boolean", "default": False},
                "output_path": {"type": "string"},
            },
        },
    },
    {
        "name": "omni_skill_manage",
        "description": "Manage bundled and custom SKILL.md playbooks (list, read, search, verify, install, create).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "read", "search", "verify", "install", "create"],
                    "default": "list",
                },
                "name": {"type": "string"},
                "query": {"type": "string", "default": ""},
                "category": {"type": "string"},
                "limit": {"type": "integer", "default": 20},
                "target_dir": {"type": "string"},
                "clients": {"type": "array", "items": {"type": "string"}},
                "config_root": {"type": "string"},
                "pack": {"type": "string", "default": "full"},
                "overwrite": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": False},
                "description": {"type": "string"},
                "body": {"type": "string"},
            },
        },
    },
    {
        "name": "omni_harness_audit",
        "description": "Run cross-harness parity audit across CLIs, masked providers, MCP profiles, skills, guard rules, catalog, and optional extras.",
        "inputSchema": {
            "type": "object",
            "properties": {"env_path": {"type": "string"}},
        },
    },
    {
        "name": "omni_mode_model_control",
        "description": "Inspect/switch MCP profiles, discover ALL models across CLIs/servers/weight files (Sol, Astra, Terra, Luna, Gemini 4, Claude, OmniRoute, Ollama, LM Studio, local weights), detect subscriptions/API keys/Codexless, and plan automatic course-correction (status, providers, profiles, apply_profile, models_discover, models_select, auth_detect, course_correct).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "status",
                        "providers",
                        "profiles",
                        "apply_profile",
                        "models_discover",
                        "models_select",
                        "auth_detect",
                        "course_correct",
                    ],
                    "default": "status",
                },
                "profile": {"type": "string"},
                "packs": {"type": "array", "items": {"type": "string"}},
                "compact_gateway": {"type": "boolean"},
                "dry_run": {"type": "boolean", "default": False},
                "config_path": {"type": "string"},
                "env_path": {"type": "string"},
                "tier": {"type": "string", "default": "balanced"},
                "capability": {"type": "string", "default": "any"},
                "provider": {"type": "string", "default": "any"},
                "model": {"type": "string", "default": "auto"},
                "effort": {"type": "string", "default": "auto"},
                "family": {"type": "string", "default": "auto"},
                "privacy": {"type": "string", "default": "any"},
                "task_kind": {"type": "string", "default": "llm_reasoning"},
                "failed_backend": {"type": "string"},
                "error_signal": {"type": "string"},
                "probe_live_clis": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "default": 40},
            },
        },
    },
    {
        "name": "omni_session_handoff",
        "description": "Generate or validate immutable <=500-word 6-section phase handoffs, auto-spawn/dispatch multi-surface continuations with anti-loop guards, stream-rescue >1M+ token sessions with lossless Forensic Dossiers & live Mission Ledgers, run 7-scenario stress simulations, evaluate the cache-TTL quota governor, compute Omni-Adaptive policies, or configure AGY/Claude auto-compact presets (create, auto_continue, history, unlock, rescue, rescue_all, mission_status, simulate, governor, adaptive, compact_threshold, validate).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["create", "auto_continue", "history", "unlock", "rescue", "rescue_all", "mission_status", "simulate", "governor", "adaptive", "compact_threshold", "validate"],
                    "default": "governor",
                },
                "params": {"type": "object", "default": {}},
                "goal": {"type": "string"},
                "workspace": {"type": "string"},
                "extra_repos": {"type": "array", "items": {"type": "string"}},
                "completed_phase": {"type": "string"},
                "approved_scope": {"type": "string"},
                "needs_approval": {"type": "string"},
                "settled": {"type": "array", "items": {"type": "string"}},
                "dead_ends": {"type": "array", "items": {"type": "string"}},
                "lesson_candidates": {"type": "array", "items": {"type": "string"}},
                "file_map": {"type": "array"},
                "checks": {"type": "array"},
                "unverified": {"type": "array", "items": {"type": "string"}},
                "next_step": {"type": "string"},
                "done_criterion": {"type": "string"},
                "execution_mode": {"type": "string"},
                "tokens_used": {"type": ["integer", "string"]},
                "quota_note": {"type": "string"},
                "output_dir": {"type": "string"},
                "output_path": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
                "max_words": {"type": "integer", "default": 500},
                "current_tokens": {"type": "integer", "default": 0},
                "seconds_since_last_turn": {"type": "integer", "default": 0},
                "files_in_task": {"type": "integer", "default": 0},
                "consecutive_retries": {"type": "integer", "default": 0},
                "compact_threshold": {"type": ["integer", "string"], "default": "180K"},
                "target_convo_cap": {"type": ["integer", "string"], "default": "150K"},
                "cache_ttl_seconds": {"type": "integer", "default": 300},
                "context_window": {"type": "integer", "default": 1000000},
                "per_prompt_compact": {"type": "boolean", "default": False},
                "preset": {
                    "type": "string",
                    "enum": ["omni-optimal", "quota-saver", "balanced-300k", "deep-research"],
                },
                "model": {"type": "string", "default": "auto"},
                "plan_tier": {
                    "type": "string",
                    "enum": ["pro", "ultra", "max", "api", "free", "local"],
                    "default": "pro",
                },
                "remaining_quota_pct": {"type": "number", "default": 100.0},
                "task_mode": {
                    "type": "string",
                    "enum": ["sprint", "coding", "refactor", "research"],
                    "default": "coding",
                },
                "avg_turn_tokens": {"type": "integer", "default": 8000},
                "is_subagent": {"type": "boolean", "default": False},
                "claude_pct": {"type": ["integer", "string"]},
                "mode": {"type": "string", "enum": ["get", "set", "unset", "preset", "presets"]},
                "spec": {"type": ["integer", "string"]},
                "unset": {"type": "boolean", "default": False},
                "env_path": {"type": "string"},
                "path": {"type": "string"},
            },
        },
    },
    {
        "name": "omni_recursive_harness",
        "description": (
            "Omni Recursive Harness^2, Expert Prompt Synthesizer & Omni-Linguistics Interchange: "
            "inspect 12 practitioner prompt patterns, rewrite tasks via top-professional gap audit, "
            "deterministically verify instruction constraints (IFEval), validate channel/model IDs, "
            "manage 8-component harness snapshots, run parallel/sequential Propose-Probe-Compose "
            "refinement, update/query the BM25 Improvement Library, render compact TOON/YAML/Markdown "
            "interchange payloads, and extract canonical AST symbol maps "
            "(patterns | expert_rewrite | verify_constraints | harness_init | recurse | reflect | "
            "library | validate_channel | encode_interchange | symbol_map)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "patterns",
                        "expert_rewrite",
                        "verify_constraints",
                        "harness_init",
                        "recurse",
                        "reflect",
                        "library",
                        "validate_channel",
                        "encode_interchange",
                        "symbol_map",
                    ],
                    "default": "patterns",
                },
                "params": {"type": "object", "default": {}},
                "pattern_id": {"type": "string"},
                "category": {"type": "string"},
                "request": {"type": "string"},
                "role": {"type": "string", "default": "principal systems engineer"},
                "domain": {"type": "string", "default": "software engineering"},
                "constraints": {"type": "array", "items": {"type": "string"}},
                "include_gap_questions": {"type": "boolean", "default": True},
                "anti_goodhart": {"type": "boolean", "default": True},
                "text": {"type": "string"},
                "max_words": {"type": "integer"},
                "min_words": {"type": "integer"},
                "required_sections": {"type": "array", "items": {"type": "string"}},
                "required_keywords": {"type": "array", "items": {"type": "string"}},
                "forbidden_keywords": {"type": "array", "items": {"type": "string"}},
                "must_be_json": {"type": "boolean", "default": False},
                "max_bullets": {"type": "integer"},
                "require_code_block": {"type": "boolean", "default": False},
                "no_secrets": {"type": "boolean", "default": True},
                "name": {"type": "string", "default": "default"},
                "components": {"type": "object"},
                "overwrite": {"type": "boolean", "default": False},
                "task": {"type": "string"},
                "base_harness": {"type": "string", "default": "default"},
                "mode": {"type": "string", "enum": ["parallel", "sequential"], "default": "parallel"},
                "k": {"type": "integer", "default": 2},
                "candidate_edits": {"type": "array", "items": {"type": "object"}},
                "probe_observations": {"type": "array", "items": {"type": "object"}},
                "dry_run": {"type": "boolean", "default": False},
                "run_id": {"type": "string"},
                "adopted_harness": {"type": "string"},
                "lessons": {"type": "array"},
                "evidence": {"type": "string"},
                "query": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 10},
                "channel": {"type": "string"},
                "model": {"type": "string"},
                "data": {},
                "format": {
                    "type": "string",
                    "enum": ["json", "yaml", "markdown", "toon", "symbols"],
                    "default": "toon",
                },
                "file_path": {"type": "string"},
                "rel_to": {"type": "string"},
            },
        },
    },
    {
        "name": "omni_parity_workflow",
        "description": (
            "Cross-harness parity workflows: atomic workspace checkpoints & 3-mode rewind, "
            "isolated git worktrees, independent non-interactive diff review, durable cross-harness "
            "sessions (fork/export/import/archive), and live honest 18-capability parity matrix "
            "(checkpoint_create | checkpoint_list | checkpoint_diff | checkpoint_rewind | "
            "worktree_create | worktree_list | worktree_diff | worktree_remove | review_diff | "
            "session_create | session_list | session_fork | session_export | session_import | "
            "session_archive | parity_matrix)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "checkpoint_create",
                        "checkpoint_list",
                        "checkpoint_diff",
                        "checkpoint_rewind",
                        "worktree_create",
                        "worktree_list",
                        "worktree_diff",
                        "worktree_remove",
                        "review_diff",
                        "session_create",
                        "session_list",
                        "session_fork",
                        "session_export",
                        "session_import",
                        "session_archive",
                        "parity_matrix",
                    ],
                    "default": "parity_matrix",
                },
                "params": {"type": "object", "default": {}},
                "workspace": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "session_id": {"type": "string"},
                "label": {"type": "string"},
                "state_snapshot": {"type": "object"},
                "checkpoint_id": {"type": "string"},
                "mode": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
                "repo_path": {"type": "string"},
                "name": {"type": "string"},
                "base_ref": {"type": "string"},
                "worktrees_root": {"type": "string"},
                "worktree_path": {"type": "string"},
                "force": {"type": "boolean", "default": False},
                "delete_branch": {"type": "boolean", "default": False},
                "commit_ref": {"type": "string"},
                "custom_focus": {"type": "string"},
                "max_files_warn": {"type": "integer", "default": 5},
                "title": {"type": "string"},
                "harness": {"type": "string", "default": "omni"},
                "metadata": {"type": "object"},
                "include_archived": {"type": "boolean", "default": False},
                "new_title": {"type": "string"},
                "output_path": {"type": "string"},
                "bundle_path": {"type": "string"},
                "archived": {"type": "boolean", "default": True},
                "omni_home": {"type": "string"},
            },
        },
    },
    {
        "name": "omni_automation_workflow",
        "description": (
            "Automation, resilience & protocol workflows: 5-pattern stuck-loop detection, "
            "atomic event-view condensing, cron/event-filter automation scheduling with 409-guarded "
            "run phase reporting, scoped SQLite KV store, deterministic critic refinement gate, "
            "ACP agent discovery, 4-tier shell risk analysis, trigger-based skill matching, and "
            "universal extension manifest validation "
            "(stuck_check | condense | automation_create | automation_list | automation_trigger | "
            "run_phase | run_finish | run_list | kv_get | kv_set | kv_list | kv_increment | "
            "critic_eval | acp_discover | risk_analyze | match_skills | validate_extension)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "stuck_check",
                        "condense",
                        "automation_create",
                        "automation_list",
                        "automation_trigger",
                        "run_phase",
                        "run_finish",
                        "run_list",
                        "kv_get",
                        "kv_set",
                        "kv_list",
                        "kv_increment",
                        "critic_eval",
                        "acp_discover",
                        "risk_analyze",
                        "match_skills",
                        "validate_extension",
                    ],
                    "default": "acp_discover",
                },
                "params": {"type": "object", "default": {}},
                "events": {"type": "array", "items": {"type": "object"}},
                "thresholds": {"type": "object"},
                "keep_last": {"type": "integer", "default": 8},
                "deduplicate_observations": {"type": "boolean", "default": True},
                "name": {"type": "string"},
                "trigger_type": {"type": "string", "enum": ["cron", "webhook", "event", "manual"]},
                "schedule_or_filter": {},
                "prompt_template": {"type": "string"},
                "enabled": {"type": "boolean", "default": True},
                "enabled_only": {"type": "boolean", "default": False},
                "tags": {"type": "array", "items": {"type": "string"}},
                "automation_id": {"type": "string"},
                "event_payload": {"type": "object"},
                "dry_run": {"type": "boolean", "default": False},
                "run_id": {"type": "string"},
                "phase_message": {"type": "string"},
                "status": {"type": "string"},
                "summary": {"type": "string"},
                "critic_result": {"type": "object"},
                "limit": {"type": "integer", "default": 20},
                "key": {"type": "string"},
                "value": {},
                "ttl_seconds": {"type": "number"},
                "prefix": {"type": "string", "default": ""},
                "delta": {"type": "number", "default": 1},
                "diff_text": {"type": "string", "default": ""},
                "tests_passed": {"type": "boolean", "default": True},
                "syntax_errors": {"type": "integer", "default": 0},
                "secret_hits": {"type": "integer", "default": 0},
                "max_iterations": {"type": "integer", "default": 3},
                "iteration": {"type": "integer", "default": 1},
                "success_threshold": {"type": "number", "default": 0.7},
                "command": {"type": "string"},
                "policy": {"type": "string", "default": "confirm_risky"},
                "threshold": {"type": "string", "default": "HIGH"},
                "confirm_unknown": {"type": "boolean", "default": True},
                "prompt_text": {"type": "string"},
                "active_files": {"type": "array", "items": {"type": "string"}},
                "manifest": {},
                "kind": {"type": "string", "default": "auto"},
                "omni_home": {"type": "string"},
            },
        },
    },
    {
        "name": "omni_surface_wire",
        "description": (
            "Cross-surface auto-wiring, 9-surface discovery, discipline rule sync, context/swarm "
            "watchdog, 5-client lifecycle hook installer, permissions & elevation manager, and unified Omni "
            "'Options for Absolutely Everything' configuration manager "
            "(discover | wire_all | sync_rules | watchdog | install_hooks | permissions_status | "
            "permissions_discover | permissions_sync | run_elevated | open_elevated_terminal | "
            "lineage_graph | lineage_recall | lineage_should_consult | "
            "forge_resolve | forge_routes | forge_scaffold | forge_verify | "
            "bots_roster | bots_create | bots_route | bots_drop | bots_playbooks | "
            "bots_sandbox | bots_usage | schema_codegen | schema_validate | guard_inspect_rights | guard_audit_purity | "
            "cua_detect | cua_plan | cua_consent_list | cua_consent_set | cua_translate | cua_five_controls | kinetic_plan | "
            "workspace_stats | workspace_policy_eval | workspace_pr_plan | workspace_canvas | "
            "workspace_completion | workspace_plugin_list | workspace_plugin_register | "
            "radar_scan | radar_verify | radar_premortem | "
            "config_show | config_get | config_set | config_reset | config_preset | config_schema | "
            "config_export | config_import | config_validate)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "discover",
                        "wire_all",
                        "sync_rules",
                        "watchdog",
                        "install_hooks",
                        "permissions_status",
                        "permissions_discover",
                        "permissions_sync",
                        "run_elevated",
                        "open_elevated_terminal",
                        "lineage_graph",
                        "lineage_recall",
                        "lineage_should_consult",
                        "forge_resolve",
                        "forge_routes",
                        "forge_scaffold",
                        "forge_verify",
                        "bots_roster",
                        "bots_create",
                        "bots_route",
                        "bots_drop",
                        "bots_playbooks",
                        "bots_sandbox",
                        "bots_usage",
                        "schema_codegen",
                        "schema_validate",
                        "guard_inspect_rights",
                        "guard_audit_purity",
                        "cua_detect",
                        "cua_plan",
                        "cua_consent_list",
                        "cua_consent_set",
                        "cua_translate",
                        "cua_five_controls",
                        "kinetic_plan",
                        "workspace_stats",
                        "workspace_policy_eval",
                        "workspace_pr_plan",
                        "workspace_canvas",
                        "workspace_completion",
                        "workspace_plugin_list",
                        "workspace_plugin_register",
                        "radar_scan",
                        "radar_verify",
                        "radar_premortem",
                        "config_show",
                        "config_get",
                        "config_set",
                        "config_reset",
                        "config_preset",
                        "config_schema",
                        "config_export",
                        "config_import",
                        "config_validate",
                    ],
                    "default": "discover",
                },
                "params": {"type": "object", "default": {}},
                "clients": {"type": ["string", "array"]},
                "config_root": {"type": "string"},
                "workspace_root": {"type": "string"},
                "omni_home": {"type": "string"},
                "profile": {"type": "string", "default": "core-coding"},
                "dry_run": {"type": "boolean", "default": False},
                "include_mcp": {"type": "boolean", "default": True},
                "include_hooks": {"type": "boolean", "default": True},
                "include_rules": {"type": "boolean", "default": True},
                "include_precision": {"type": "boolean", "default": True},
                "include_skills": {"type": "boolean", "default": False},
                "all_events": {"type": "boolean", "default": True},
                "hook_command_override": {"type": "string"},
                "brain_dir": {"type": "string"},
                "context_warn_tokens": {"type": "integer", "default": 150000},
                "context_critical_tokens": {"type": "integer", "default": 180000},
                "monitor_turn_limit": {"type": "integer", "default": 50},
                "stale_minutes": {"type": "integer", "default": 15},
                "stage_handoff": {"type": "boolean", "default": False},
            },
        },
    },
]


class OmniHarnessServer:
    """In-process dispatcher powering both stdio MCP and HTTP OpenAPI transports."""

    def __init__(self, workspace: Optional[str] = None, omni_home: Optional[str] = None) -> None:
        self.engine = OmniHarnessEngine(workspace=workspace, omni_home=omni_home)
        self.guard = OmniContextGuard()
        self._pty_manager: Any = None
        self._sensory: Any = None
        self._universal_adapter: Any = None

    def __enter__(self) -> "OmniHarnessServer":
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if self._pty_manager is not None:
            try:
                self._pty_manager.close_all()
            except Exception:
                pass

    def _get_pty_manager(self) -> Any:
        if self._pty_manager is None:
            from . import commander

            self._pty_manager = commander.PtyManager(workspace=self.engine.workspace)
        return self._pty_manager

    def _get_sensory(self) -> Any:
        if self._sensory is None:
            from . import sensory

            self._sensory = sensory.SensoryEngine(omni_home=self.engine.omni_home)
        return self._sensory

    def _get_universal_adapter(self) -> Any:
        if self._universal_adapter is None:
            from . import sensory

            self._universal_adapter = sensory.UniversalAdapter(omni_home=self.engine.omni_home)
        return self._universal_adapter

    def _handle_pty_send(self, args: Dict[str, Any]) -> Dict[str, Any]:
        pty = self._get_pty_manager()
        session_id = args.get("session_id")
        action = str(args.get("action") or ("send" if session_id else "start")).strip().lower()
        data = args.get("data", args.get("input"))

        if action == "start" or not session_id:
            started = pty.shell_start(
                command=args.get("command"),
                cwd=args.get("cwd"),
                env=args.get("env"),
                session_id=session_id,
            )
            if not started.get("ok") or data is None or str(data) == "":
                return started
            sent = pty.shell_send(
                started["session_id"],
                str(data),
                append_newline=bool(args.get("append_newline", True)),
                wait_ms=int(args.get("wait_ms", 100)),
            )
            return {**started, "send_result": sent}

        if action == "send":
            return pty.shell_send(
                str(session_id),
                str(data or ""),
                append_newline=bool(args.get("append_newline", True)),
                wait_ms=int(args.get("wait_ms", 100)),
            )

        return {"ok": False, "error": f"Unknown omni_pty_send action '{action}'"}

    def _handle_pty_read(self, args: Dict[str, Any]) -> Dict[str, Any]:
        pty = self._get_pty_manager()
        action = str(args.get("action", "read")).strip().lower()
        session_id = args.get("session_id")
        if action == "status":
            return pty.shell_status(session_id=session_id)
        if action == "stop":
            if not session_id:
                return {"ok": False, "error": "session_id is required for action='stop'"}
            return pty.shell_stop(str(session_id), force=bool(args.get("force", False)))
        if action == "read":
            if not session_id:
                return {"ok": False, "error": "session_id is required for action='read'"}
            return pty.shell_read(
                str(session_id),
                max_chars=int(args.get("max_chars", 32_000)),
                wait_ms=int(args.get("wait_ms", 200)),
                from_start=bool(args.get("from_start", False)),
            )
        return {"ok": False, "error": f"Unknown omni_pty_read action '{action}'"}

    def _handle_sense_and_act(self, args: Dict[str, Any]) -> Dict[str, Any]:
        action = str(args.get("action", "doctor")).strip().lower()
        params = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
        dry_run = bool(args.get("dry_run", params.get("dry_run", False)))
        engine = self._get_sensory()

        if action == "doctor":
            caps = engine.vision_capabilities()
            return {"ok": True, **caps} if isinstance(caps, dict) else {"ok": True, "capabilities": caps}
        if action == "screenshot":
            return engine.vision_capture(
                monitor=int(params.get("monitor", 1)),
                region=params.get("region"),
                window_title=params.get("window_title"),
                return_base64=bool(params.get("return_base64", False)),
                output_path=params.get("output_path"),
            )
        if action == "ocr":
            return engine.vision_ocr(
                image_path=params.get("image_path"),
                monitor=int(params.get("monitor", 1)),
            )
        if action == "ui_tree":
            return engine.vision_ui_tree(
                window_title=params.get("window_title"),
                max_depth=int(params.get("max_depth", 4)),
            )
        if action == "telemetry":
            return engine.proprioception_telemetry()
        if action == "network":
            return engine.magnetoreception_network(
                probe_hosts=params.get("probe_hosts"),
                ports=params.get("ports"),
            )
        if action == "fs_snapshot":
            snap_path = params.get("path") or str(self.engine.workspace)
            return engine.filesystem_watch_snapshot(
                snap_path,
                snapshot_name=str(params.get("snapshot_name", "default")),
                compare=bool(params.get("compare", True)),
            )
        if action == "mouse":
            return engine.motor_mouse(
                action=str(params.get("action", "status")),
                x=params.get("x"),
                y=params.get("y"),
                button=str(params.get("button", "left")),
                clicks=int(params.get("clicks", 1)),
                dx=int(params.get("dx", 0)),
                dy=int(params.get("dy", 0)),
                dry_run=dry_run,
            )
        if action == "keyboard":
            return engine.motor_keyboard(
                action=str(params.get("action", "type")),
                text=str(params.get("text", "")),
                keys=params.get("keys"),
                dry_run=dry_run,
            )
        if action == "window":
            sig = inspect.signature(engine.motor_window)
            kwargs: Dict[str, Any] = {
                "action": str(params.get("action", "list")),
                "title": params.get("title"),
                "x": params.get("x"),
                "y": params.get("y"),
                "width": params.get("width"),
                "height": params.get("height"),
            }
            if "dry_run" in sig.parameters:
                kwargs["dry_run"] = dry_run
            return engine.motor_window(**kwargs)
        if action == "clipboard":
            sig = inspect.signature(engine.motor_clipboard)
            kwargs = {
                "action": str(params.get("action", "read")),
                "text": params.get("text"),
            }
            if "dry_run" in sig.parameters:
                kwargs["dry_run"] = dry_run
            return engine.motor_clipboard(**kwargs)
        return {"ok": False, "error": f"Unknown omni_computer_sense_and_act action '{action}'"}

    def _handle_universal_bridge(self, args: Dict[str, Any]) -> Dict[str, Any]:
        action = str(args.get("action", "peers")).strip().lower()
        if action == "peers":
            from . import peer_bridge

            return peer_bridge.detect_peer_agents(env_path=args.get("env_path"))
        if action == "consult":
            from . import peer_bridge

            return peer_bridge.consult_peer(
                str(args.get("peer", "auto")),
                str(args.get("prompt", "")),
                context=str(args.get("context", "")),
                mode=str(args.get("mode", "review")),
                model=args.get("model"),
                dry_run=bool(args.get("dry_run", False)),
                timeout=int(args.get("timeout", 60)),
                env_path=args.get("env_path"),
                omni_home=self.engine.omni_home,
            )
        if action == "sync_instructions":
            from . import peer_bridge

            ws = args.get("workspace_root") or str(self.engine.workspace)
            raw_targets = args.get("targets")
            targets = tuple(raw_targets) if isinstance(raw_targets, (list, tuple)) and raw_targets else ("AGENTS.md", "CLAUDE.md", "GEMINI.md")
            return peer_bridge.sync_agent_instructions(
                ws,
                targets=targets,
                title=str(args.get("title") or "Omni Workspace Agent Instructions"),
                overwrite=bool(args.get("overwrite", False)),
                dry_run=bool(args.get("dry_run", False)),
            )
        if action == "env_discover":
            return self._get_universal_adapter().universal_env_discover()
        if action == "portable_registry":
            return self._get_universal_adapter().universal_portable_registry(output_path=args.get("output_path"))
        return {"ok": False, "error": f"Unknown omni_universal_bridge action '{action}'"}

    def _handle_skill_manage(self, args: Dict[str, Any]) -> Dict[str, Any]:
        from . import starter_skills

        action = str(args.get("action", "list")).strip().lower()
        if action == "list":
            sig = inspect.signature(starter_skills.list_starter_skills)
            if "category" in sig.parameters and args.get("category"):
                skills = starter_skills.list_starter_skills(category=args.get("category"))
            else:
                skills = starter_skills.list_starter_skills()
            return {"ok": True, "count": len(skills), "skills": skills}
        if action == "read":
            return starter_skills.read_starter_skill(str(args.get("name", "")))
        if action == "search":
            return starter_skills.search_starter_skills(
                str(args.get("query", "")),
                limit=int(args.get("limit", 20)),
            )
        if action == "verify":
            return starter_skills.verify_skills_dir(args.get("target_dir"))
        if action == "install":
            sig = inspect.signature(starter_skills.install_starter_skills)
            kwargs: Dict[str, Any] = {
                "target_dir": args.get("target_dir"),
                "clients": args.get("clients") or (),
                "config_root": args.get("config_root"),
                "overwrite": bool(args.get("overwrite", False)),
                "dry_run": bool(args.get("dry_run", False)),
            }
            if "pack" in sig.parameters and args.get("pack") is not None:
                kwargs["pack"] = str(args.get("pack"))
            return starter_skills.install_starter_skills(**kwargs)
        if action == "create":
            name = str(args.get("name", "")).strip()
            description = str(args.get("description", "")).strip()
            body = str(args.get("body", "")).strip()
            category = str(args.get("category") or "custom").strip()
            target_dir = args.get("target_dir") or str(self.engine.skills_dir)
            overwrite = bool(args.get("overwrite", False))
            if hasattr(starter_skills, "create_custom_skill"):
                return starter_skills.create_custom_skill(
                    name,
                    description,
                    body,
                    category=category,
                    target_dir=target_dir,
                    overwrite=overwrite,
                )
            # Clean pure-stdlib fallback if create_custom_skill is not yet present
            if not _SKILL_SLUG_RE.match(name):
                return {"ok": False, "error": f"Invalid skill slug '{name}'. Must match ^[a-z0-9][a-z0-9-]{{1,63}}$."}
            if not description or not body:
                return {"ok": False, "error": "Both 'description' and 'body' are required to create a skill."}
            dest_root = Path(target_dir).expanduser().resolve()
            dest_md = (dest_root / name / "SKILL.md").resolve()
            try:
                dest_md.relative_to(dest_root)
            except ValueError:
                return {"ok": False, "error": "Target skill path escapes destination directory."}
            if dest_md.is_file() and not overwrite:
                return {"ok": False, "error": f"Skill '{name}' already exists at {dest_md}; pass overwrite=True."}
            content = (
                f"---\nname: {name}\ndescription: {description}\ncategory: {category}\nlicense: MIT\n---\n\n{body}\n"
            )
            _atomic_write_text(dest_md, content)
            return {"ok": True, "name": name, "category": category, "path": str(dest_md)}
        return {"ok": False, "error": f"Unknown omni_skill_manage action '{action}'"}

    def _handle_mode_model_control(self, args: Dict[str, Any]) -> Dict[str, Any]:
        from . import collaboration, mcp_profiles

        action = str(args.get("action", "status")).strip().lower()
        config_path = args.get("config_path")
        env_path = args.get("env_path")

        if action == "status":
            prof = mcp_profiles.get_profile_status(config_path=config_path)
            prov = collaboration.list_providers(env_path=env_path)
            return {
                "ok": True,
                "mcp_profile": prof,
                "providers": {
                    "active_provider": prov["active_provider"],
                    "configured_count": prov["configured_count"],
                    "provider_count": prov["provider_count"],
                    "configured_providers": prov["configured_providers"],
                },
            }
        if action == "providers":
            return collaboration.list_providers(env_path=env_path)
        if action == "profiles":
            return {"ok": True, **mcp_profiles.list_profiles(config_path=config_path)}
        if action == "apply_profile":
            profile = str(args.get("profile") or "").strip()
            if not profile:
                return {"ok": False, "error": "profile is required for action='apply_profile'"}
            return mcp_profiles.apply_profile(
                profile,
                packs=args.get("packs"),
                compact_gateway=args.get("compact_gateway"),
                dry_run=bool(args.get("dry_run", False)),
                config_path=config_path,
            )
        if action == "models_discover":
            from . import models as omni_models

            res = omni_models.discover_all_models(
                probe_live_clis=bool(args.get("probe_live_clis", False)),
            )
            limit = int(args.get("limit", 40))
            if limit > 0:
                res = {**res, "models": res["models"][:limit], "truncated": len(res["models"]) > limit}
            return res
        if action == "models_select":
            from . import models as omni_models

            disc = omni_models.discover_all_models(probe_live_clis=False)
            prov_name = str(args.get("provider") or "any")
            mod_name = str(args.get("model") or "auto")
            eff_name = str(args.get("effort") or "auto")
            return omni_models.select_adaptive_model(
                disc["models"],
                tier=str(args.get("tier") or "balanced"),
                capability=str(args.get("capability") or "any"),
                provider=None if prov_name == "any" else prov_name,
                explicit_model=None if mod_name == "auto" else mod_name,
                requested_effort=None if eff_name == "auto" else eff_name,
                prefer_family=str(args.get("family") or "auto"),
                privacy=str(args.get("privacy") or "any"),
            )
        if action == "auth_detect":
            from . import models as omni_models

            return omni_models.detect_auth_and_backends(omni_home=self.engine.omni_home)
        if action == "course_correct":
            from . import models as omni_models

            return omni_models.plan_course_correction(
                tier=str(args.get("tier") or "balanced"),
                capability=str(args.get("capability") or "any"),
                task_kind=str(args.get("task_kind") or "llm_reasoning"),
                privacy=str(args.get("privacy") or "any"),
                prefer_model=str(args.get("model") or "auto"),
                failed_backend=args.get("failed_backend"),
                error_signal=args.get("error_signal"),
                omni_home=self.engine.omni_home,
            )
        return {"ok": False, "error": f"Unknown omni_mode_model_control action '{action}'"}

    def _handle_session_handoff(self, args: Dict[str, Any]) -> Dict[str, Any]:
        from . import handoff

        action = str(args.get("action", "governor")).strip().lower()
        merged = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
        for k, v in args.items():
            if k not in ("action", "params") and k not in merged:
                merged[k] = v

        try:
            if action == "create":
                goal = str(merged.get("goal") or "").strip()
                if not goal:
                    return {"ok": False, "error": "goal is required for omni_session_handoff action='create'"}
                return handoff.generate_phase_handoff(
                    goal=goal,
                    workspace=merged.get("workspace") or str(self.engine.workspace),
                    extra_repos=merged.get("extra_repos"),
                    completed_phase=str(merged.get("completed_phase") or ""),
                    approved_scope=str(merged.get("approved_scope") or ""),
                    needs_approval=str(
                        merged.get("needs_approval")
                        or "commits, pushes, destructive ops, deploys, paid calls"
                    ),
                    settled=merged.get("settled"),
                    dead_ends=merged.get("dead_ends"),
                    lesson_candidates=merged.get("lesson_candidates"),
                    file_map=merged.get("file_map"),
                    checks=merged.get("checks"),
                    unverified=merged.get("unverified"),
                    next_step=str(merged.get("next_step") or ""),
                    done_criterion=str(merged.get("done_criterion") or ""),
                    execution_mode=str(merged.get("execution_mode") or "execute immediately"),
                    tokens_used=merged.get("tokens_used"),
                    quota_note=str(merged.get("quota_note") or ""),
                    output_dir=merged.get("output_dir"),
                    output_path=merged.get("output_path"),
                    dry_run=bool(merged.get("dry_run", False)),
                    max_words=int(merged.get("max_words", handoff.HARD_WORD_CAP)),
                )

            if action == "governor":
                return handoff.evaluate_quota_governor(
                    current_tokens=int(merged.get("current_tokens", 0)),
                    seconds_since_last_turn=int(merged.get("seconds_since_last_turn", 0)),
                    files_in_task=int(merged.get("files_in_task", 0)),
                    consecutive_retries=int(merged.get("consecutive_retries", 0)),
                    compact_threshold=merged.get("compact_threshold"),
                    target_convo_cap=merged.get("target_convo_cap"),
                    cache_ttl_seconds=int(merged["cache_ttl_seconds"])
                    if merged.get("cache_ttl_seconds") is not None
                    else None,
                    context_window=int(merged.get("context_window", 1_000_000)),
                    per_prompt_compact=bool(merged.get("per_prompt_compact", False)),
                    preset=merged.get("preset"),
                    max_files_per_task=int(merged["max_files_per_task"])
                    if merged.get("max_files_per_task") is not None
                    else None,
                    max_retries=int(merged["max_retries"]) if merged.get("max_retries") is not None else None,
                )

            if action == "adaptive":
                return handoff.compute_adaptive_policy(
                    model=str(merged.get("model") or "auto"),
                    context_window=int(merged["context_window"]) if merged.get("context_window") is not None else None,
                    plan_tier=str(merged.get("plan_tier") or "pro"),
                    remaining_quota_pct=float(merged.get("remaining_quota_pct", 100.0)),
                    task_mode=str(merged.get("task_mode") or "coding"),
                    current_tokens=int(merged.get("current_tokens", 0)),
                    avg_turn_tokens=int(merged.get("avg_turn_tokens", 8_000)),
                    seconds_since_last_turn=int(merged.get("seconds_since_last_turn", 0)),
                    files_in_task=int(merged.get("files_in_task", 0)),
                    consecutive_retries=int(merged.get("consecutive_retries", 0)),
                    cache_ttl_seconds=int(merged["cache_ttl_seconds"])
                    if merged.get("cache_ttl_seconds") is not None
                    else None,
                    is_subagent=bool(merged.get("is_subagent", False)),
                    per_prompt_compact=bool(merged.get("per_prompt_compact", False)),
                )

            if action == "compact_threshold":
                mode = str(merged.get("mode") or "").strip().lower()
                if mode == "presets":
                    return {
                        "ok": True,
                        "default_preset": handoff.DEFAULT_COMPACT_PRESET,
                        "presets_available": list(handoff.COMPACT_PRESETS.keys()),
                        "presets": {k: dict(v) for k, v in handoff.COMPACT_PRESETS.items()},
                    }
                unset_flag = bool(merged.get("unset", False)) or mode == "unset"
                preset_val = None if unset_flag else merged.get("preset")
                if mode == "preset" and not preset_val:
                    preset_val = merged.get("spec", merged.get("value"))
                    if not preset_val:
                        return {"ok": False, "error": "preset is required when mode='preset'"}
                spec_val = None if (unset_flag or mode == "preset") else merged.get("spec", merged.get("value"))
                if mode == "set" and (spec_val is None or str(spec_val).strip() == ""):
                    return {"ok": False, "error": "spec is required when mode='set'"}
                claude_pct_val = None if unset_flag else merged.get("claude_pct")
                return handoff.configure_auto_compact(
                    spec=spec_val,
                    preset=preset_val,
                    claude_pct=claude_pct_val,
                    context_window=int(merged.get("context_window", 1_000_000)),
                    env_path=merged.get("env_path"),
                    unset=unset_flag,
                )

            if action == "validate":
                target_path = str(merged.get("path") or merged.get("handoff_path") or "").strip()
                if not target_path:
                    return {"ok": False, "error": "path is required for omni_session_handoff action='validate'"}
                return handoff.validate_handoff_file(target_path)

            if action == "auto_continue":
                from . import auto_handoff

                return auto_handoff.execute_auto_handoff(
                    surface=str(merged.get("surface") or "antigravity"),
                    conversation_id=merged.get("conversation_id"),
                    transcript_path=merged.get("transcript_path") or merged.get("transcript"),
                    handoff_file=merged.get("handoff_file"),
                    goal=merged.get("goal"),
                    completed_phase=merged.get("completed_phase"),
                    next_step=merged.get("next_step"),
                    workspace=merged.get("workspace"),
                    output_dir=merged.get("output_dir"),
                    title=merged.get("title"),
                    mode_override=merged.get("mode_override") or merged.get("mode"),
                    active_tokens=int(merged["active_tokens"]) if merged.get("active_tokens") is not None else None,
                    chain_depth=int(merged["chain_depth"]) if merged.get("chain_depth") is not None else None,
                    force=bool(merged.get("force", False)),
                    dry_run=bool(merged.get("dry_run", False)),
                    config_path=merged.get("config_path"),
                    omni_home=merged.get("omni_home") or self.engine.omni_home,
                )

            if action == "history":
                from . import auto_handoff

                return auto_handoff.list_handoff_history(
                    limit=int(merged.get("limit", 25)),
                    omni_home=merged.get("omni_home") or self.engine.omni_home,
                )

            if action == "unlock":
                from . import auto_handoff

                return auto_handoff.clear_handoff_lock(
                    conversation_id=merged.get("conversation_id"),
                    clear_all=bool(merged.get("clear_all", False)),
                    reset_cooldown=bool(merged.get("reset_cooldown", False)),
                    omni_home=merged.get("omni_home") or self.engine.omni_home,
                )

            if action == "rescue":
                from . import rescue as omni_rescue

                tpath = str(merged.get("transcript_path") or merged.get("transcript") or merged.get("path") or "").strip()
                if not tpath:
                    return {"ok": False, "error": "transcript_path is required for action='rescue'"}
                return omni_rescue.rescue_transcript(
                    tpath,
                    conversation_id=merged.get("conversation_id"),
                    surface=str(merged.get("surface") or "antigravity"),
                    workspace=merged.get("workspace"),
                    output_dir=merged.get("output_dir"),
                    artifact_dir=merged.get("artifact_dir"),
                    config_path=merged.get("config_path"),
                    omni_home=merged.get("omni_home") or self.engine.omni_home,
                    dry_run=bool(merged.get("dry_run", False)),
                    spawn=bool(merged.get("spawn", False)),
                    force_spawn=bool(merged.get("force", False)),
                )

            if action == "rescue_all":
                from . import rescue as omni_rescue

                return omni_rescue.rescue_all_sessions(
                    home_dir=merged.get("home_dir"),
                    brain_dir=merged.get("brain_dir"),
                    min_active_tokens=int(merged["min_active_tokens"]) if merged.get("min_active_tokens") is not None else None,
                    min_cumulative_tokens=int(merged["min_cumulative_tokens"]) if merged.get("min_cumulative_tokens") is not None else None,
                    output_dir=merged.get("output_dir"),
                    limit=int(merged.get("limit", 50)),
                    dry_run=bool(merged.get("dry_run", False)),
                    spawn=bool(merged.get("spawn", False)),
                    config_path=merged.get("config_path"),
                    omni_home=merged.get("omni_home") or self.engine.omni_home,
                )

            if action == "mission_status":
                from . import rescue as omni_rescue

                cid = str(merged.get("conversation_id") or "").strip()
                if not cid:
                    return {"ok": False, "error": "conversation_id is required for action='mission_status'"}
                return {"ok": True, **omni_rescue.load_mission_ledger(cid, omni_home=merged.get("omni_home") or self.engine.omni_home)}

            if action == "simulate":
                from . import rescue as omni_rescue

                return omni_rescue.run_simulation(str(merged.get("scenario") or "all"))

        except (ValueError, FileExistsError, FileNotFoundError) as exc:
            return {"ok": False, "error": str(exc)}

        return {"ok": False, "error": f"Unknown omni_session_handoff action '{action}'"}

    def _handle_recursive_harness(self, args: Dict[str, Any]) -> Dict[str, Any]:
        from . import prompts_and_recursion

        action = str(args.get("action", "patterns")).strip().lower()
        merged = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
        for k, v in args.items():
            if k not in ("action", "params") and k not in merged:
                merged[k] = v

        omni_home = merged.get("omni_home") or self.engine.omni_home

        try:
            if action == "patterns":
                pattern_id = merged.get("pattern_id") or merged.get("id")
                if pattern_id:
                    return prompts_and_recursion.get_prompt_pattern(str(pattern_id))
                return prompts_and_recursion.list_prompt_patterns(category=merged.get("category"))

            if action == "expert_rewrite":
                return prompts_and_recursion.rewrite_as_top_expert(
                    str(merged.get("request") or ""),
                    role=str(merged.get("role") or "principal systems engineer"),
                    domain=str(merged.get("domain") or "software engineering"),
                    constraints=merged.get("constraints"),
                    include_gap_questions=bool(merged.get("include_gap_questions", True)),
                    anti_goodhart=bool(merged.get("anti_goodhart", True)),
                )

            if action == "verify_constraints":
                if "text" not in merged or merged.get("text") is None:
                    return {"ok": False, "error": "text is required for action='verify_constraints'"}
                return prompts_and_recursion.verify_instruction_constraints(
                    str(merged.get("text")),
                    max_words=merged.get("max_words"),
                    min_words=merged.get("min_words"),
                    required_sections=merged.get("required_sections"),
                    required_keywords=merged.get("required_keywords"),
                    forbidden_keywords=merged.get("forbidden_keywords"),
                    must_be_json=bool(merged.get("must_be_json", False)),
                    max_bullets=merged.get("max_bullets"),
                    require_code_block=bool(merged.get("require_code_block", False)),
                    no_secrets=bool(merged.get("no_secrets", True)),
                )

            if action == "harness_init":
                return prompts_and_recursion.init_harness_snapshot(
                    name=str(merged.get("name") or "default"),
                    components=merged.get("components"),
                    omni_home=omni_home,
                    overwrite=bool(merged.get("overwrite", False)),
                )

            if action == "recurse":
                return prompts_and_recursion.propose_probe_compose(
                    task=str(merged.get("task") or ""),
                    base_harness=str(merged.get("base_harness") or "default"),
                    mode=str(merged.get("mode") or "parallel"),
                    k=merged.get("k", 2),
                    candidate_edits=merged.get("candidate_edits"),
                    probe_observations=merged.get("probe_observations"),
                    domain=str(merged.get("domain") or ""),
                    omni_home=omni_home,
                    dry_run=bool(merged.get("dry_run", False)),
                )

            if action == "reflect":
                return prompts_and_recursion.reflect_and_update_library(
                    task=str(merged.get("task") or ""),
                    run_id=str(merged.get("run_id") or ""),
                    adopted_harness=str(merged.get("adopted_harness") or ""),
                    lessons=merged.get("lessons"),
                    evidence=str(merged.get("evidence") or ""),
                    domain=str(merged.get("domain") or ""),
                    omni_home=omni_home,
                )

            if action == "library":
                return prompts_and_recursion.query_improvement_library(
                    query=str(merged.get("query") or ""),
                    domain=str(merged.get("domain") or ""),
                    limit=int(merged.get("limit", 10)),
                    omni_home=omni_home,
                )

            if action == "validate_channel":
                return prompts_and_recursion.validate_channel_model(
                    str(merged.get("channel") or ""),
                    str(merged.get("model") or ""),
                )

            if action == "encode_interchange":
                if "data" not in merged:
                    return {"ok": False, "error": "data is required for action='encode_interchange'"}
                fmt = str(merged.get("format") or merged.get("fmt") or "toon").strip().lower()
                rendered = prompts_and_recursion.format_structured_interchange(merged.get("data"), fmt=fmt)
                return {
                    "ok": True,
                    "format": fmt,
                    "rendered": rendered,
                    "bytes": len(rendered.encode("utf-8")),
                }

            if action == "symbol_map":
                target_file = str(merged.get("file_path") or merged.get("path") or "").strip()
                if not target_file:
                    return {"ok": False, "error": "file_path is required for action='symbol_map'"}
                return prompts_and_recursion.extract_symbol_map(
                    target_file,
                    rel_to=merged.get("rel_to"),
                )

        except (ValueError, KeyError, FileNotFoundError, TypeError) as exc:
            return {"ok": False, "error": str(exc)}

        return {"ok": False, "error": f"Unknown omni_recursive_harness action '{action}'"}

    def _handle_parity_workflow(self, args: Dict[str, Any]) -> Dict[str, Any]:
        from . import parity

        action = str(args.get("action", "parity_matrix")).strip().lower()
        merged = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
        for k, v in args.items():
            if k not in ("action", "params") and k not in merged:
                merged[k] = v

        omni_home = merged.get("omni_home") or self.engine.omni_home
        default_ws = str(self.engine.workspace)

        try:
            if action == "checkpoint_create":
                return parity.checkpoint_create(
                    merged.get("workspace") or default_ws,
                    merged.get("files") or [],
                    session_id=str(merged.get("session_id") or "default"),
                    label=str(merged.get("label") or ""),
                    state_snapshot=merged.get("state_snapshot"),
                    omni_home=omni_home,
                )

            if action == "checkpoint_list":
                return parity.checkpoint_list(
                    session_id=str(merged.get("session_id") or "default"),
                    omni_home=omni_home,
                )

            if action == "checkpoint_diff":
                cp_id = str(merged.get("checkpoint_id") or "").strip()
                if not cp_id:
                    return {"ok": False, "error": "checkpoint_id is required for action='checkpoint_diff'"}
                return parity.checkpoint_diff(
                    merged.get("workspace") or default_ws,
                    cp_id,
                    session_id=str(merged.get("session_id") or "default"),
                    omni_home=omni_home,
                )

            if action == "checkpoint_rewind":
                cp_id = str(merged.get("checkpoint_id") or "").strip()
                if not cp_id:
                    return {"ok": False, "error": "checkpoint_id is required for action='checkpoint_rewind'"}
                return parity.checkpoint_rewind(
                    merged.get("workspace") or default_ws,
                    cp_id,
                    mode=str(merged.get("mode") or "restore_code"),
                    session_id=str(merged.get("session_id") or "default"),
                    dry_run=bool(merged.get("dry_run", False)),
                    omni_home=omni_home,
                )

            if action == "worktree_create":
                wt_name = str(merged.get("name") or "").strip()
                if not wt_name:
                    return {"ok": False, "error": "name is required for action='worktree_create'"}
                return parity.worktree_create(
                    merged.get("repo_path") or merged.get("workspace") or default_ws,
                    wt_name,
                    base_ref=str(merged.get("base_ref") or "HEAD"),
                    worktrees_root=merged.get("worktrees_root"),
                    dry_run=bool(merged.get("dry_run", False)),
                    omni_home=omni_home,
                )

            if action == "worktree_list":
                return parity.worktree_list(
                    merged.get("repo_path") or merged.get("workspace") or default_ws,
                )

            if action == "worktree_diff":
                wt_path = merged.get("worktree_path") or merged.get("workspace") or default_ws
                return parity.worktree_diff(
                    wt_path,
                    base_ref=str(merged.get("base_ref") or "HEAD"),
                )

            if action == "worktree_remove":
                wt_path = str(merged.get("worktree_path") or "").strip()
                if not wt_path:
                    return {"ok": False, "error": "worktree_path is required for action='worktree_remove'"}
                return parity.worktree_remove(
                    merged.get("repo_path") or merged.get("workspace") or default_ws,
                    wt_path,
                    force=bool(merged.get("force", False)),
                    delete_branch=bool(merged.get("delete_branch", False)),
                )

            if action == "review_diff":
                return parity.review_diff(
                    merged.get("repo_path") or merged.get("workspace") or default_ws,
                    mode=str(merged.get("mode") or "uncommitted"),
                    base_ref=str(merged.get("base_ref") or "main"),
                    commit_ref=str(merged.get("commit_ref") or "HEAD"),
                    custom_focus=str(merged.get("custom_focus") or ""),
                    max_files_warn=int(merged.get("max_files_warn", 5)),
                )

            if action == "session_create":
                return parity.session_create(
                    str(merged.get("title") or ""),
                    harness=str(merged.get("harness") or "omni"),
                    workspace=str(merged.get("workspace") or ""),
                    metadata=merged.get("metadata"),
                    omni_home=omni_home,
                )

            if action == "session_list":
                return parity.session_list(
                    include_archived=bool(merged.get("include_archived", False)),
                    omni_home=omni_home,
                )

            if action == "session_fork":
                sid = str(merged.get("session_id") or "").strip()
                if not sid:
                    return {"ok": False, "error": "session_id is required for action='session_fork'"}
                return parity.session_fork(
                    sid,
                    new_title=str(merged.get("new_title") or merged.get("title") or ""),
                    omni_home=omni_home,
                )

            if action == "session_export":
                sid = str(merged.get("session_id") or "").strip()
                if not sid:
                    return {"ok": False, "error": "session_id is required for action='session_export'"}
                return parity.session_export(
                    sid,
                    output_path=merged.get("output_path"),
                    omni_home=omni_home,
                )

            if action == "session_import":
                bpath = str(merged.get("bundle_path") or merged.get("path") or "").strip()
                if not bpath:
                    return {"ok": False, "error": "bundle_path is required for action='session_import'"}
                return parity.session_import(bpath, omni_home=omni_home)

            if action == "session_archive":
                sid = str(merged.get("session_id") or "").strip()
                if not sid:
                    return {"ok": False, "error": "session_id is required for action='session_archive'"}
                return parity.session_archive(
                    sid,
                    archived=bool(merged.get("archived", True)),
                    omni_home=omni_home,
                )

            if action == "parity_matrix":
                return parity.compute_parity_matrix(omni_home=omni_home)

        except Exception as exc:
            return {"ok": False, "error": str(exc)}

        return {"ok": False, "error": f"Unknown omni_parity_workflow action '{action}'"}

    def _handle_automation_workflow(self, args: Dict[str, Any]) -> Dict[str, Any]:
        from . import automation, guard

        action = str(args.get("action", "acp_discover")).strip().lower()
        merged = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
        for k, v in args.items():
            if k not in ("action", "params") and k not in merged:
                merged[k] = v

        omni_home = merged.get("omni_home") or self.engine.omni_home

        try:
            if action == "stuck_check":
                return automation.detect_stuck_loop(
                    merged.get("events") or [],
                    thresholds=merged.get("thresholds"),
                )

            if action == "condense":
                return automation.condense_event_view(
                    merged.get("events") or [],
                    keep_last=int(merged.get("keep_last", 8)),
                    deduplicate_observations=bool(merged.get("deduplicate_observations", True)),
                )

            if action == "automation_create":
                return automation.automation_create(
                    str(merged.get("name") or ""),
                    str(merged.get("trigger_type") or "manual"),
                    merged.get("schedule_or_filter", ""),
                    str(merged.get("prompt_template") or merged.get("prompt") or ""),
                    enabled=bool(merged.get("enabled", True)),
                    tags=merged.get("tags"),
                    omni_home=omni_home,
                )

            if action == "automation_list":
                return automation.automation_list(
                    enabled_only=bool(merged.get("enabled_only", False)),
                    omni_home=omni_home,
                )

            if action == "automation_trigger":
                aid = str(merged.get("automation_id") or "").strip()
                if not aid:
                    return {"ok": False, "error": "automation_id is required for action='automation_trigger'"}
                return automation.automation_trigger(
                    aid,
                    event_payload=merged.get("event_payload"),
                    dry_run=bool(merged.get("dry_run", False)),
                    omni_home=omni_home,
                )

            if action == "run_phase":
                rid = str(merged.get("run_id") or "").strip()
                if not rid:
                    return {"ok": False, "error": "run_id is required for action='run_phase'"}
                return automation.run_report_phase(
                    rid,
                    str(merged.get("phase_message") if "phase_message" in merged else merged.get("message", "")),
                    omni_home=omni_home,
                )

            if action == "run_finish":
                rid = str(merged.get("run_id") or "").strip()
                if not rid:
                    return {"ok": False, "error": "run_id is required for action='run_finish'"}
                return automation.run_finish(
                    rid,
                    str(merged.get("status") or "COMPLETED"),
                    summary=str(merged.get("summary") or ""),
                    critic_result=merged.get("critic_result"),
                    omni_home=omni_home,
                )

            if action == "run_list":
                return automation.run_list(
                    automation_id=merged.get("automation_id"),
                    limit=int(merged.get("limit", 20)),
                    omni_home=omni_home,
                )

            if action == "kv_get":
                return automation.kv_get(
                    str(merged.get("automation_id") or ""),
                    str(merged.get("key") or ""),
                    omni_home=omni_home,
                )

            if action == "kv_set":
                return automation.kv_set(
                    str(merged.get("automation_id") or ""),
                    str(merged.get("key") or ""),
                    merged.get("value"),
                    ttl_seconds=merged.get("ttl_seconds"),
                    omni_home=omni_home,
                )

            if action == "kv_list":
                return automation.kv_list(
                    str(merged.get("automation_id") or ""),
                    prefix=str(merged.get("prefix") or ""),
                    omni_home=omni_home,
                )

            if action == "kv_increment":
                raw_delta = merged.get("delta", 1)
                delta = int(raw_delta) if isinstance(raw_delta, int) or (isinstance(raw_delta, float) and raw_delta.is_integer()) else float(raw_delta)
                return automation.kv_increment(
                    str(merged.get("automation_id") or ""),
                    str(merged.get("key") or ""),
                    delta=delta,
                    omni_home=omni_home,
                )

            if action == "critic_eval":
                return automation.evaluate_critic(
                    diff_text=str(merged.get("diff_text") or ""),
                    tests_passed=bool(merged.get("tests_passed", True)),
                    syntax_errors=int(merged.get("syntax_errors", 0)),
                    secret_hits=int(merged.get("secret_hits", 0)),
                    max_iterations=int(merged.get("max_iterations", 3)),
                    iteration=int(merged.get("iteration", 1)),
                    success_threshold=float(merged.get("success_threshold", 0.7)),
                )

            if action == "acp_discover":
                return automation.discover_acp_agents()

            if action == "risk_analyze":
                return guard.analyze_command_risk(
                    str(merged.get("command") or ""),
                    policy=str(merged.get("policy") or "confirm_risky"),
                    threshold=str(merged.get("threshold") or "HIGH"),
                    confirm_unknown=bool(merged.get("confirm_unknown", True)),
                )

            if action == "match_skills":
                from .starter_skills import match_skill_triggers

                prompt_txt = str(
                    merged.get("prompt_text")
                    if "prompt_text" in merged
                    else (merged.get("prompt") or merged.get("query") or "")
                )
                return match_skill_triggers(
                    prompt_txt,
                    active_files=merged.get("active_files", merged.get("files")),
                    limit=int(merged.get("limit", 5)),
                )

            if action == "validate_extension":
                manifest_val = merged.get("manifest")
                if manifest_val is None:
                    return {"ok": False, "error": "manifest is required for action='validate_extension'"}
                return automation.validate_extension_manifest(
                    manifest_val,
                    kind=str(merged.get("kind") or "auto"),
                )

        except Exception as exc:
            return {"ok": False, "error": str(exc)}

        return {"ok": False, "error": f"Unknown omni_automation_workflow action '{action}'"}

    def _handle_surface_wire(self, args: Dict[str, Any]) -> Dict[str, Any]:
        from . import guard, wire

        action = str(args.get("action", "discover")).strip().lower()
        merged = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
        for k, v in args.items():
            if k not in ("action", "params") and k not in merged:
                merged[k] = v

        omni_home = merged.get("omni_home") or self.engine.omni_home
        raw_clients = merged.get("clients", ("auto",))
        if isinstance(raw_clients, str):
            clients_val: Any = raw_clients
        elif isinstance(raw_clients, (list, tuple)):
            clients_val = tuple(str(c) for c in raw_clients)
        else:
            clients_val = ("auto",)

        try:
            if action == "discover":
                return wire.discover_surfaces(
                    config_root=merged.get("config_root"),
                    workspace_root=merged.get("workspace_root"),
                )

            if action == "wire_all":
                return wire.wire_all_surfaces(
                    clients=clients_val,
                    config_root=merged.get("config_root"),
                    workspace_root=merged.get("workspace_root"),
                    omni_home=omni_home,
                    profile=str(merged.get("profile") or "core-coding"),
                    dry_run=bool(merged.get("dry_run", False)),
                    include_mcp=bool(merged.get("include_mcp", True)),
                    include_hooks=bool(merged.get("include_hooks", True)),
                    include_rules=bool(merged.get("include_rules", True)),
                    include_skills=bool(merged.get("include_skills", False)),
                    include_permissions=merged.get("include_permissions"),
                    permission_profile=merged.get("permission_profile"),
                )

            if action == "sync_rules":
                return wire.sync_discipline_rules(
                    config_root=merged.get("config_root"),
                    workspace_root=merged.get("workspace_root"),
                    dry_run=bool(merged.get("dry_run", False)),
                    clients=clients_val,
                    include_precision=bool(merged.get("include_precision", True)),
                )

            if action == "watchdog":
                return wire.inspect_context_and_swarm_health(
                    brain_dir=merged.get("brain_dir"),
                    context_warn_tokens=int(merged.get("context_warn_tokens", 150000)),
                    context_critical_tokens=int(merged.get("context_critical_tokens", 180000)),
                    monitor_turn_limit=int(merged.get("monitor_turn_limit", 50)),
                    stale_minutes=int(merged.get("stale_minutes", 15)),
                    stage_handoff=bool(merged.get("stage_handoff", False)),
                    omni_home=omni_home,
                )

            if action == "install_hooks":
                hook_clients = (clients_val,) if isinstance(clients_val, str) else clients_val
                return guard.install_guard_hooks(
                    clients=hook_clients,
                    config_root=merged.get("config_root"),
                    dry_run=bool(merged.get("dry_run", False)),
                    all_events=bool(merged.get("all_events", True)),
                    hook_command_override=merged.get("hook_command_override"),
                )

            if action.startswith("config_"):
                from . import config as omni_config

                cfg_path = merged.get("config_path")
                if action == "config_show":
                    return omni_config.load_config(
                        config_path=cfg_path,
                        omni_home=omni_home,
                        apply_env=bool(merged.get("apply_env", True)),
                        include_sources=True,
                    )
                if action == "config_get":
                    key = str(merged.get("key") or "").strip()
                    if not key:
                        return {"ok": False, "error": "key is required for action='config_get'"}
                    return omni_config.get_option(key, config_path=cfg_path, omni_home=omni_home)
                if action == "config_set":
                    key = str(merged.get("key") or "").strip()
                    if not key or "value" not in merged:
                        return {"ok": False, "error": "key and value are required for action='config_set'"}
                    return omni_config.set_option(key, merged.get("value"), config_path=cfg_path, omni_home=omni_home)
                if action == "config_reset":
                    return omni_config.reset_config(
                        section=merged.get("section"),
                        config_path=cfg_path,
                        omni_home=omni_home,
                    )
                if action == "config_preset":
                    pname = str(merged.get("preset") or merged.get("name") or "").strip()
                    if not pname:
                        return {"ok": False, "error": "preset is required for action='config_preset'"}
                    return omni_config.apply_preset(pname, config_path=cfg_path, omni_home=omni_home)
                if action == "config_schema":
                    return omni_config.get_config_schema()
                if action == "config_export":
                    return omni_config.export_config(
                        merged.get("output_path"),
                        config_path=cfg_path,
                        omni_home=omni_home,
                        include_env=bool(merged.get("include_env", False)),
                    )
                if action == "config_import":
                    src = str(merged.get("source_path") or merged.get("path") or "").strip()
                    if not src:
                        return {"ok": False, "error": "source_path is required for action='config_import'"}
                    return omni_config.import_config(
                        src,
                        config_path=cfg_path,
                        omni_home=omni_home,
                        merge=bool(merged.get("merge", False)),
                    )
                if action == "config_validate":
                    loaded_cfg = omni_config.load_config(config_path=cfg_path, omni_home=omni_home, apply_env=True)
                    return omni_config.validate_config(loaded_cfg)

            if action in (
                "permissions_status",
                "permissions_discover",
                "permissions_sync",
                "run_elevated",
                "open_elevated_terminal",
            ):
                from . import permissions as omni_perms

                cfg_path = merged.get("config_path")
                if action == "permissions_status":
                    return omni_perms.inspect_elevation_status(config_path=cfg_path, omni_home=omni_home)
                if action == "permissions_discover":
                    return omni_perms.discover_permissions(
                        config_root=merged.get("config_root"),
                        config_path=cfg_path,
                        omni_home=omni_home,
                    )
                if action == "permissions_sync":
                    raw_targets = merged.get("targets", ("auto",))
                    targets_val: Any = raw_targets if isinstance(raw_targets, (str, list, tuple)) else ("auto",)
                    return omni_perms.sync_permissions(
                        profile=merged.get("permission_profile") or merged.get("profile") if merged.get("permission_profile") or merged.get("profile") in omni_perms.PERMISSION_PROFILES else None,
                        targets=targets_val,
                        config_root=merged.get("config_root"),
                        config_path=cfg_path,
                        omni_home=omni_home,
                        dry_run=bool(merged.get("dry_run", False)),
                        update_agents=merged.get("update_agents"),
                        update_ides=merged.get("update_ides"),
                        update_terminals=merged.get("update_terminals"),
                        elevate_default_terminal=merged.get("elevate_default_terminal"),
                        powershell_policy=merged.get("powershell_policy"),
                    )
                if action == "run_elevated":
                    return omni_perms.run_elevated(
                        merged.get("command") or "",
                        shell=str(merged.get("shell") or "powershell"),  # nosec B604
                        cwd=merged.get("cwd"),
                        timeout=float(merged.get("timeout", 60.0)),
                        dry_run=bool(merged.get("dry_run", False)),
                        wait=bool(merged.get("wait", True)),
                        show_window=bool(merged.get("show_window", False)),
                        # Enforce trusted server omni_home policy (never let caller swap policy file)
                        omni_home=self.engine.omni_home,
                    )
                if action == "open_elevated_terminal":
                    return omni_perms.open_elevated_terminal(
                        terminal=str(merged.get("terminal") or "auto"),
                        shell=str(merged.get("shell") or "powershell"),  # nosec B604
                        cwd=merged.get("cwd"),
                        command=merged.get("command"),
                        dry_run=bool(merged.get("dry_run", False)),
                        omni_home=self.engine.omni_home,
                    )
            if action in ("lineage_graph", "lineage_recall", "lineage_should_consult"):
                from . import lineage as omni_lineage

                if action == "lineage_graph":
                    ws = merged.get("workspace")
                    roots = [Path(ws)] if ws and Path(str(ws)).is_dir() else None
                    return omni_lineage.build_kinship_graph(
                        target_id=merged.get("target_id"),
                        workspace=ws,
                        workspace_roots=roots,
                        omni_home=self.engine.omni_home,
                    )
                if action == "lineage_recall":
                    ws = merged.get("workspace")
                    roots = [Path(ws)] if ws and Path(str(ws)).is_dir() else None
                    return omni_lineage.recall_kin(
                        target_id=merged.get("target_id"),
                        relations=merged.get("relations"),
                        query=str(merged.get("query") or ""),
                        workspace=ws,
                        workspace_roots=roots,
                        max_tokens=merged.get("max_tokens"),
                        omni_home=self.engine.omni_home,
                    )
                return omni_lineage.should_consult_kin(
                    conversation_id=str(merged.get("conversation_id") or ""),
                    event=str(merged.get("event") or "turn"),
                    error_streak=int(merged.get("error_streak") or 0),
                    error_family=str(merged.get("error_family") or ""),
                    touched_files=merged.get("touched_files"),
                    kin_owned_files=merged.get("kin_owned_files"),
                    user_prompt=str(merged.get("user_prompt") or merged.get("prompt") or ""),
                    cloud_drift_detected=bool(merged.get("cloud_drift_detected", False)),
                    hop_depth=int(merged.get("hop_depth") or 0),
                    omni_home=self.engine.omni_home,
                )
            if action in ("forge_resolve", "forge_routes", "forge_scaffold", "forge_verify"):
                from . import forge as omni_forge

                if action == "forge_routes":
                    pdir = Path(str(merged["project_dir"])) if merged.get("project_dir") else None
                    return omni_forge.discover_subscription_routes(
                        project_dir=pdir,
                        omni_home=self.engine.omni_home,
                    )
                if action == "forge_resolve":
                    pdir = Path(str(merged["project_dir"])) if merged.get("project_dir") else None
                    return omni_forge.resolve_capability(
                        str(merged.get("scenario") or ""),
                        scope=str(merged.get("scope") or "universal"),
                        project_dir=pdir,
                        omni_home=self.engine.omni_home,
                    )
                if action == "forge_scaffold":
                    odir = Path(str(merged["output_dir"])) if merged.get("output_dir") else None
                    return omni_forge.forge_capability(
                        str(merged.get("scenario") or ""),
                        name=merged.get("name"),
                        scope=str(merged.get("scope") or "universal"),
                        side_effect_class=str(merged.get("side_effect_class") or "read_only"),
                        output_dir=odir,
                        omni_home=self.engine.omni_home,
                    )
                return omni_forge.verify_forged_capability(Path(str(merged.get("quarantine_dir") or "")))
            if action in (
                "bots_roster",
                "bots_create",
                "bots_route",
                "bots_drop",
                "bots_playbooks",
                "bots_sandbox",
                "bots_usage",
            ):
                from . import bots as omni_bots

                if action == "bots_roster":
                    return omni_bots.list_bots(
                        omni_home=self.engine.omni_home,
                        auto_seed=bool(merged.get("seed", False)),
                    )
                if action == "bots_create":
                    return omni_bots.create_bot(
                        name=str(merged.get("name") or ""),
                        role=str(merged.get("role") or ""),
                        slug=merged.get("slug"),
                        provider=str(merged.get("provider") or "auto"),
                        model=str(merged.get("model") or "auto"),
                        effort=str(merged.get("effort") or "medium"),
                        billing_policy=merged.get("billing_policy"),
                        playbooks=merged.get("playbooks"),
                        omni_home=self.engine.omni_home,
                        overwrite=bool(merged.get("overwrite", False)),
                    )
                if action == "bots_route":
                    return omni_bots.route_bot_model(
                        str(merged.get("bot") or ""),
                        provider=merged.get("provider"),
                        model=merged.get("model"),
                        effort=merged.get("effort"),
                        billing_policy=merged.get("billing_policy"),
                        omni_home=self.engine.omni_home,
                    )
                if action == "bots_drop":
                    return omni_bots.drop_context(
                        str(merged.get("bot") or ""),
                        text=str(merged.get("text") or ""),
                        files=merged.get("files"),
                        channel=str(merged.get("channel") or "cli"),
                        tags=merged.get("tags"),
                        omni_home=self.engine.omni_home,
                    )
                if action == "bots_sandbox":
                    return omni_bots.plan_docker_sandbox(
                        str(merged.get("bot") or ""),
                        workspace=merged.get("workspace") or merged.get("workspace_root"),
                        command=merged.get("command"),
                        image=str(merged.get("image") or "python:3.12-slim"),
                        network=str(merged.get("network") or "none"),
                        cpus=str(merged.get("cpus") or "2.0"),
                        memory=str(merged.get("memory") or "2g"),
                        pids_limit=int(merged.get("pids_limit", 128)),
                        read_only_workspace=bool(merged.get("read_only_workspace", True)),
                        dry_run=bool(merged.get("dry_run", True)),
                        timeout=int(merged.get("timeout", 120)),
                        omni_home=self.engine.omni_home,
                    )
                if action == "bots_usage":
                    return omni_bots.usage_summary(
                        bot_slug=merged.get("bot") or merged.get("bot_slug"),
                        provider=merged.get("provider"),
                        omni_home=self.engine.omni_home,
                    )
                return omni_bots.list_playbooks(
                    category=merged.get("category"),
                    query=str(merged.get("query") or ""),
                )
            if action in ("schema_codegen", "schema_validate"):
                from . import schema_and_audit

                schema_src = merged.get("schema")
                if schema_src is None:
                    schema_src = merged.get("schema_path") or merged.get("path") or ""
                if action == "schema_codegen":
                    return schema_and_audit.generate_schema_code(
                        schema_src,
                        target=str(merged.get("target") or "python"),
                    )
                return schema_and_audit.validate_entity_payload(
                    schema_src,
                    str(merged.get("entity_name") or merged.get("entity") or ""),
                    merged.get("payload") or {},
                )
            if action == "guard_inspect_rights":
                from . import guard as omni_guard

                target_path = merged.get("target_path") or merged.get("path") or merged.get("workspace_root") or ""
                return omni_guard.inspect_source_rights(str(target_path))
            if action == "guard_audit_purity":
                from . import guard as omni_guard

                target_path = merged.get("target_path") or merged.get("path") or merged.get("workspace_root") or ""
                return omni_guard.audit_code_purity(
                    str(target_path),
                    strict=bool(merged.get("strict", False)),
                    forbid_terms=merged.get("forbid_terms"),
                    check_user_paths=bool(merged.get("check_user_paths", True)),
                    check_pycache=bool(merged.get("check_pycache", True)),
                )
            if action in (
                "cua_detect",
                "cua_plan",
                "cua_consent_list",
                "cua_consent_set",
                "cua_translate",
                "cua_five_controls",
                "kinetic_plan",
            ):
                from . import cua as omni_cua

                if action == "cua_detect":
                    return omni_cua.detect_cua_backends(omni_home=self.engine.omni_home)
                if action == "cua_consent_list":
                    return omni_cua.list_app_consents(omni_home=self.engine.omni_home)
                if action == "cua_consent_set":
                    return omni_cua.set_app_consent(
                        str(merged.get("app_id") or merged.get("app") or ""),
                        str(merged.get("decision") or ""),
                        reason=str(merged.get("reason") or ""),
                        omni_home=self.engine.omni_home,
                    )
                if action == "cua_plan":
                    return omni_cua.plan_cua_action(
                        str(merged.get("app_id") or merged.get("app") or ""),
                        str(merged.get("cua_action") or merged.get("op") or ""),
                        element_token=merged.get("element_token"),
                        x=merged.get("x"),
                        y=merged.get("y"),
                        text=merged.get("text"),
                        key=merged.get("key"),
                        hold_ms=int(merged.get("hold_ms", 0)),
                        window_bounds=merged.get("window_bounds"),
                        screenshot_id=merged.get("screenshot_id"),
                        session_id=str(merged.get("session_id") or "default"),
                        consent_mode=merged.get("consent_mode"),
                        omni_home=self.engine.omni_home,
                    )
                if action == "cua_translate":
                    return omni_cua.translate_cua_action(
                        str(merged.get("provider") or "cua_driver"),
                        str(merged.get("cua_action") or merged.get("op") or ""),
                        element_token=merged.get("element_token"),
                        x=merged.get("x"),
                        y=merged.get("y"),
                        viewport_width=int(merged.get("viewport_width", 1920)),
                        viewport_height=int(merged.get("viewport_height", 1080)),
                        text=merged.get("text"),
                        key=merged.get("key"),
                        hold_ms=int(merged.get("hold_ms", 0)),
                        state_id=merged.get("state_id"),
                    )
                if action == "cua_five_controls":
                    raw_payload = merged.get("payload")
                    return omni_cua.evaluate_cua_five_controls(
                        str(merged.get("app_id") or merged.get("app") or ""),
                        str(merged.get("cua_action") or merged.get("op") or ""),
                        payload=raw_payload if isinstance(raw_payload, dict) else {},
                        state_id=merged.get("state_id"),
                        expected_state_id=merged.get("expected_state_id"),
                        window_bounds=merged.get("window_bounds") if isinstance(merged.get("window_bounds"), dict) else None,
                        expected_bounds_hash=merged.get("expected_bounds_hash"),
                        previous_attempt_status=merged.get("previous_attempt_status") or merged.get("previous_status"),
                        reconciled=bool(merged.get("reconciled", False)),
                        require_approval=bool(merged.get("require_approval", False)),
                        approved_fingerprint=merged.get("approved_fingerprint"),
                        sandbox_isolated=bool(merged.get("sandbox_isolated", True)),
                        claiming_completion=bool(merged.get("claiming_completion", False)),
                        evidence_refs=merged.get("evidence_refs"),
                        omni_home=self.engine.omni_home,
                    )
                return omni_cua.plan_kinetic_project(
                    str(merged.get("project_id") or merged.get("id") or ""),
                    str(merged.get("title") or ""),
                    video_format=str(merged.get("format") or merged.get("video_format") or "horizontal"),
                    duration_seconds=int(merged.get("duration_seconds", 180)),
                )
            if action in (
                "workspace_stats",
                "workspace_policy_eval",
                "workspace_pr_plan",
                "workspace_canvas",
                "workspace_completion",
                "workspace_plugin_list",
                "workspace_plugin_register",
            ):
                from . import workspace as omni_ws

                if action == "workspace_stats":
                    return omni_ws.collect_workspace_stats(omni_home=self.engine.omni_home)
                if action == "workspace_policy_eval":
                    return omni_ws.evaluate_tool_policy(
                        str(merged.get("tool") or ""),
                        str(merged.get("arg") or merged.get("argument") or ""),
                        allow_rules=merged.get("allow_rules"),
                        deny_rules=merged.get("deny_rules"),
                        default_effect=str(merged.get("default_effect") or "ask"),
                    )
                if action == "workspace_pr_plan":
                    return omni_ws.plan_pr_review(
                        int(merged.get("pr_number") or merged.get("number") or 0),
                        repo=str(merged.get("repo") or ""),
                        workspace=merged.get("workspace") or merged.get("workspace_root"),
                    )
                if action == "workspace_canvas":
                    op = str(merged.get("op") or "list").strip().lower()
                    if op == "save":
                        return omni_ws.canvas_save(
                            str(merged.get("artifact_id") or merged.get("id") or ""),
                            str(merged.get("content") or ""),
                            title=str(merged.get("title") or ""),
                            kind=str(merged.get("kind") or "markdown"),
                            note=str(merged.get("note") or ""),
                            omni_home=self.engine.omni_home,
                        )
                    if op == "diff":
                        return omni_ws.canvas_diff(
                            str(merged.get("artifact_id") or merged.get("id") or ""),
                            from_rev=merged.get("from_rev"),
                            to_rev=merged.get("to_rev"),
                            omni_home=self.engine.omni_home,
                        )
                    if op == "rollback":
                        return omni_ws.canvas_rollback(
                            str(merged.get("artifact_id") or merged.get("id") or ""),
                            int(merged.get("target_rev") or merged.get("rev") or 1),
                            omni_home=self.engine.omni_home,
                        )
                    return omni_ws.canvas_list(omni_home=self.engine.omni_home)
                if action == "workspace_completion":
                    return omni_ws.generate_shell_completion(str(merged.get("shell") or "powershell"))
                if action == "workspace_plugin_list":
                    return omni_ws.plugin_list(omni_home=self.engine.omni_home)
                return omni_ws.plugin_register(
                    str(merged.get("name") or ""),
                    str(merged.get("path") or merged.get("source_path") or ""),
                    enabled=bool(merged.get("enabled", True)),
                    omni_home=self.engine.omni_home,
                )
            if action in ("radar_scan", "radar_verify", "radar_premortem"):
                from . import radar as omni_radar

                if action == "radar_scan":
                    return omni_radar.scan_ecosystem(
                        omni_home=self.engine.omni_home,
                        repo_paths=merged.get("repo_paths"),
                    )
                if action == "radar_verify":
                    target_path = merged.get("target_path") or merged.get("path") or merged.get("workspace_root") or ""
                    return omni_radar.verify_repository(
                        str(target_path),
                        strict_purity=bool(merged.get("strict_purity", merged.get("strict", True))),
                        run_ruff=bool(merged.get("run_ruff", True)),
                        run_bandit=bool(merged.get("run_bandit", False)),
                        run_ty=bool(merged.get("run_ty", False)),
                        run_mypy=bool(merged.get("run_mypy", False)),
                        run_vulture=bool(merged.get("run_vulture", False)),
                        deep=bool(merged.get("deep", False)),
                        forbid_terms=merged.get("forbid_terms"),
                    )
                return omni_radar.generate_premortem(
                    str(merged.get("task") or ""),
                    domain=str(merged.get("domain") or "software_engineering"),
                    files=merged.get("files"),
                    risk_level=str(merged.get("risk_level") or merged.get("risk") or "high"),
                )
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

        return {"ok": False, "error": f"Unknown omni_surface_wire action '{action}'"}

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        args = dict(arguments or {})

        if name == "omni_execute_command":
            return self.engine.execute_command_sync(
                str(args.get("command", "")),
                cwd=args.get("cwd"),
                timeout=int(args.get("timeout", 60)),
                compress_output=bool(args.get("compress_output", True)),
                max_lines=int(args.get("max_lines", 120)),
                label=str(args.get("label", "")),
                elevate=bool(args.get("elevate", False)),
                shell=str(args.get("shell", "powershell")),  # nosec B604
            )
        if name == "omni_read_file":
            return self.engine.read_file(
                str(args.get("path", "")),
                start_line=args.get("start_line"),
                end_line=args.get("end_line"),
            )
        if name == "omni_write_file":
            return self.engine.write_file(
                str(args.get("path", "")),
                str(args.get("content", "")),
                expected_sha256=args.get("expected_sha256"),
            )
        if name == "omni_patch_file":
            return self.engine.patch_file(
                str(args.get("path", "")),
                str(args.get("target", "")),
                str(args.get("replacement", "")),
                expected_sha256=args.get("expected_sha256"),
                replace_all=bool(args.get("replace_all", False)),
            )
        if name == "omni_search_symbols":
            return self.engine.search_symbols(
                str(args.get("query", "")),
                root=args.get("root"),
                limit=int(args.get("limit", 50)),
            )
        if name == "omni_token_optimizer":
            mode = str(args.get("mode", ""))
            sub_args = args.get("arguments")
            if not isinstance(sub_args, dict):
                sub_args = {k: v for k, v in args.items() if k != "mode"}
            return run_token_optimizer(self.engine, mode, sub_args)
        if name == "omni_memory_recall":
            return self.engine.memory_recall(
                str(args.get("query", "")),
                tags=args.get("tags"),
                limit=int(args.get("limit", 20)),
            )
        if name == "omni_memory_remember":
            return self.engine.memory_remember(
                str(args.get("key", "")),
                str(args.get("content", "")),
                tags=args.get("tags"),
                source=str(args.get("source", "agent")),
            )
        if name == "omni_todo_write":
            return self.engine.todo_write(
                todos=args.get("todos"),
                action=str(args.get("action", "list")),
            )
        if name == "omni_skill_search":
            return self.engine.skill_search(str(args.get("query", "")), limit=int(args.get("limit", 20)))
        if name == "omni_skill_read":
            return self.engine.skill_read(str(args.get("name", "")))
        if name == "omni_context_guard":
            action = str(args.get("action", "estimate")).lower()
            messages = args.get("messages") or []
            max_tok = int(args.get("max_tokens", 128_000))
            if action == "estimate":
                return {"ok": True, **self.guard.estimate_messages(messages, max_tokens=max_tok)}
            if action == "trim":
                trimmed, stats = self.guard.trim_messages(
                    messages, max_tokens=max_tok, keep_recent=int(args.get("keep_recent", 4))
                )
                return {"ok": True, "messages": trimmed, "stats": stats}
            if action == "openai_to_anthropic":
                return {"ok": True, **OmniDialectTranslator.openai_to_anthropic(messages)}
            if action == "anthropic_to_openai":
                return {
                    "ok": True,
                    "messages": OmniDialectTranslator.anthropic_to_openai(messages, system=args.get("system")),
                }
            return {"ok": False, "error": f"Unknown context_guard action '{action}'"}
        if name == "omni_local_harnesses":
            return detect_local_harnesses()
        if name == "omni_system_status":
            return {
                "ok": True,
                "version": __version__,
                "workspace": str(self.engine.workspace),
                "omni_home": str(self.engine.omni_home),
                "tool_count": len(TOOL_DEFINITIONS),
                "tools": [t["name"] for t in TOOL_DEFINITIONS],
                "telemetry": get_telemetry_summary(recent_limit=5, include_mcp_profile=False),
            }

        # --- v1.3.0 Expanded Tools (15..27) ---
        if name == "omni_pty_send":
            return self._handle_pty_send(args)
        if name == "omni_pty_read":
            return self._handle_pty_read(args)
        if name == "omni_codex_apply_patch":
            from . import decoupled

            ws = args.get("workspace_root") or str(self.engine.workspace)
            patch_text = str(args.get("patch_text") if "patch_text" in args else args.get("patch", ""))
            try:
                return decoupled.codex_apply_patch(ws, patch_text, dry_run=bool(args.get("dry_run", False)))
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
        if name == "omni_lcu_computer_use":
            from . import decoupled

            action = str(args.get("action", "doctor"))
            params = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
            for k, v in args.items():
                if k not in ("action", "params") and k not in params:
                    params[k] = v
            return decoupled.lcu_computer_use(action=action, params=params, sensory=self._get_sensory())
        if name == "omni_computer_sense_and_act":
            return self._handle_sense_and_act(args)
        if name == "omni_browser_harness":
            from . import decoupled

            action = str(args.get("action", "status"))
            params = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
            for k, v in args.items():
                if k not in ("action", "params") and k not in params:
                    params[k] = v
            try:
                return decoupled.browser_harness_action(action=action, params=params)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
        if name == "omni_long_horizon_loop":
            from . import decoupled

            ws = args.get("workspace_root") or str(self.engine.workspace)
            action = str(args.get("action", "status"))
            params = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
            try:
                return decoupled.long_horizon_loop(ws, action=action, params=params, omni_home=self.engine.omni_home)
            except (ValueError, FileNotFoundError, FileExistsError) as exc:
                return {"ok": False, "error": str(exc)}
        if name == "omni_rea_deconstruct":
            from . import decoupled

            try:
                return decoupled.rea_deconstruct(
                    target_path=str(args.get("target_path", "")),
                    action=str(args.get("action", "deconstruct")),
                    max_files=int(args.get("max_files", 500)),
                    query=str(args.get("query", "")),
                    symptom=str(args.get("symptom", "")),
                    limit=int(args.get("limit", 20)),
                )
            except (ValueError, FileNotFoundError) as exc:
                return {"ok": False, "error": str(exc)}
        if name == "omni_pixelworld_peap":
            from . import decoupled

            action = str(args.get("action", "status"))
            params = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
            try:
                return decoupled.pixelworld_peap(action=action, params=params, omni_home=self.engine.omni_home)
            except (ValueError, FileNotFoundError) as exc:
                return {"ok": False, "error": str(exc)}
        if name == "omni_universal_bridge":
            return self._handle_universal_bridge(args)
        if name == "omni_skill_manage":
            return self._handle_skill_manage(args)
        if name == "omni_harness_audit":
            from . import peer_bridge

            return peer_bridge.audit_harnesses(omni_home=self.engine.omni_home, env_path=args.get("env_path"))
        if name == "omni_mode_model_control":
            return self._handle_mode_model_control(args)
        # --- v1.4.0 Session Handoff & Cache-TTL Quota Governor (Tool 28) ---
        if name == "omni_session_handoff":
            return self._handle_session_handoff(args)
        # --- v1.5.0 Recursive Harness^2 & Expert Prompt Synthesizer (Tool 29) ---
        if name == "omni_recursive_harness":
            return self._handle_recursive_harness(args)
        # --- v1.6.0 Clean-Room Cross-Harness Parity Core (Tool 30) ---
        if name == "omni_parity_workflow":
            return self._handle_parity_workflow(args)
        # --- v1.7.0 Automation, Resilience & Protocol Core (Tool 31) ---
        if name == "omni_automation_workflow":
            return self._handle_automation_workflow(args)
        # --- v1.8.0 Cross-Surface Auto-Wiring, Discipline Rules & Watchdog (Tool 32) ---
        if name == "omni_surface_wire":
            return self._handle_surface_wire(args)

        return {"ok": False, "error": f"Unknown tool '{name}'"}

    def handle_jsonrpc(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = message.get("id")
        method = str(message.get("method", ""))
        params = message.get("params") if isinstance(message.get("params"), dict) else {}

        if method.startswith("notifications/") or (req_id is None and method == "initialized"):
            return None

        try:
            if method == "initialize":
                result: Dict[str, Any] = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "omni-harness", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOL_DEFINITIONS}
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "prompts/list":
                result = {"prompts": []}
            elif method == "tools/call":
                p_dict: Dict[str, Any] = params if isinstance(params, dict) else {}
                tname = str(p_dict.get("name", ""))
                _raw_targs = p_dict.get("arguments")
                targs: Dict[str, Any] = _raw_targs if isinstance(_raw_targs, dict) else {}
                payload = self.call_tool(tname, targs)
                result = {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
                    "isError": not bool(payload.get("ok", True)),
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}

    def build_openapi_spec(self, server_url: str = "http://127.0.0.1:8765") -> Dict[str, Any]:
        paths: Dict[str, Any] = {
            "/health": {
                "get": {
                    "operationId": "healthCheck",
                    "summary": "Health check",
                    "responses": {"200": {"description": "Server healthy"}},
                }
            },
            "/api/v1/tools": {
                "get": {
                    "operationId": "listHarnessTools",
                    "summary": f"List all {len(TOOL_DEFINITIONS)} available harness tools",
                    "responses": {"200": {"description": "Tool catalog"}},
                }
            },
        }
        for tool in TOOL_DEFINITIONS:
            paths[f"/api/v1/tools/{tool['name']}"] = {
                "post": {
                    "summary": tool["description"],
                    "operationId": tool["name"],
                    "requestBody": {
                        "required": False,
                        "content": {"application/json": {"schema": tool["inputSchema"]}},
                    },
                    "responses": {
                        "200": {
                            "description": "Tool execution result",
                            "content": {
                                "application/json": {
                                    "schema": {"type": "object", "additionalProperties": True}
                                }
                            },
                        }
                    },
                }
            }
        return {
            "openapi": "3.1.0",
            "info": {"title": "Omni Suite Harness API", "version": __version__},
            "servers": [{"url": (server_url or "http://127.0.0.1:8765").rstrip("/")}],
            "paths": paths,
        }

    def serve_stdio(
        self,
        in_stream: Optional[BinaryIO] = None,
        out_stream: Optional[BinaryIO] = None,
    ) -> int:
        reader = in_stream or sys.stdin.buffer
        writer = out_stream or sys.stdout.buffer
        try:
            while True:
                line = reader.readline()
                if not line:
                    break
                stripped = line.strip()
                if not stripped:
                    continue
                use_cl = False
                if stripped.lower().startswith(b"content-length:"):
                    use_cl = True
                    length = int(stripped.split(b":", 1)[1].strip())
                    while True:
                        hdr = reader.readline()
                        if not hdr or hdr in (b"\r\n", b"\n"):
                            break
                    raw_body = reader.read(length)
                else:
                    raw_body = stripped
                try:
                    msg = json.loads(raw_body.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
                    self._emit(writer, err, use_cl)
                    continue
                if not isinstance(msg, dict):
                    continue
                resp = self.handle_jsonrpc(msg)
                if resp is not None:
                    self._emit(writer, resp, use_cl)
            return 0
        finally:
            self.close()

    @staticmethod
    def _emit(writer: BinaryIO, payload: Dict[str, Any], use_cl: bool) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if use_cl:
            writer.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
        else:
            writer.write(encoded + b"\n")
        writer.flush()

    def create_http_server(
        self,
        host: str = "127.0.0.1",
        port: int = 8765,
        *,
        auth_token: Optional[str] = None,
        allow_http_elevation: bool = False,
    ) -> ThreadingHTTPServer:
        parent = self
        effective_token = (
            auth_token.strip()
            if isinstance(auth_token, str) and auth_token.strip()
            else os.environ.get("OMNI_HARNESS_TOKEN", "").strip() or None
        )
        _privileged_wire_actions = frozenset(
            {
                "permissions_sync",
                "run_elevated",
                "open_elevated_terminal",
                "forge_scaffold",
                "bots_create",
                "bots_sandbox",
                "cua_consent_set",
                "workspace_plugin_register",
            }
        )

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
                body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _check_auth(self) -> bool:
                if not effective_token:
                    return True
                hdr = self.headers.get("Authorization", "").strip()
                if not hdr.lower().startswith("bearer "):
                    self._send_json(401, {"ok": False, "error": "Unauthorized: Bearer token required"})
                    return False
                supplied = hdr[7:].strip()
                if not hmac.compare_digest(supplied, effective_token):
                    self._send_json(401, {"ok": False, "error": "Unauthorized: invalid Bearer token"})
                    return False
                return True

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path == "/health":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "status": "healthy",
                            "version": __version__,
                            "tool_count": len(TOOL_DEFINITIONS),
                            "workspace": str(parent.engine.workspace),
                            "auth_enabled": bool(effective_token),
                            "http_elevation_enabled": bool(allow_http_elevation and effective_token),
                        },
                    )
                elif parsed.path == "/openapi.json":
                    host_hdr = self.headers.get("Host", "").strip()
                    srv_url = f"http://{host_hdr}" if host_hdr else f"http://{host}:{port}"
                    self._send_json(200, parent.build_openapi_spec(server_url=srv_url))
                elif parsed.path == "/api/v1/tools":
                    if not self._check_auth():
                        return
                    self._send_json(200, {"ok": True, "count": len(TOOL_DEFINITIONS), "tools": TOOL_DEFINITIONS})
                else:
                    self._send_json(404, {"ok": False, "error": "Not found"})

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                prefix = "/api/v1/tools/"
                if not parsed.path.startswith(prefix):
                    self._send_json(404, {"ok": False, "error": "Not found"})
                    return
                if not self._check_auth():
                    return
                tool_name = parsed.path[len(prefix) :].strip("/")
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8", errors="replace")) if raw.strip() else {}
                except json.JSONDecodeError:
                    self._send_json(400, {"ok": False, "error": "Invalid JSON request body"})
                    return
                if not isinstance(body, dict):
                    self._send_json(400, {"ok": False, "error": "Request body must be a JSON object"})
                    return
                known = {t["name"] for t in TOOL_DEFINITIONS}
                if tool_name not in known:
                    self._send_json(404, {"ok": False, "error": f"Unknown tool '{tool_name}'"})
                    return

                # Fail closed on privileged elevation / permission-write operations over HTTP
                is_privileged = (
                    (tool_name == "omni_execute_command" and bool(body.get("elevate", False)))
                    or (
                        tool_name == "omni_surface_wire"
                        and str(body.get("action", "")).strip().lower() in _privileged_wire_actions
                    )
                )
                if is_privileged and not (allow_http_elevation and effective_token):
                    self._send_json(
                        403,
                        {
                            "ok": False,
                            "blocked": True,
                            "error": (
                                "Elevated execution and permission writes over HTTP are disabled by default. "
                                "Configure a Bearer auth token and allow_http_elevation=True explicitly."
                            ),
                        },
                    )
                    return

                result = parent.call_tool(tool_name, body)
                self._send_json(200, result)

        return ThreadingHTTPServer((host, int(port)), _Handler)


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(prog="omni-harness", description="Omni Suite MCP & HTTP OpenAPI Harness Server")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--omni-home", default=None, dest="omni_home")
    parser.add_argument("--list-tools", action="store_true", dest="list_tools")
    parser.add_argument("--openapi", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    server = OmniHarnessServer(workspace=args.workspace, omni_home=args.omni_home)
    if args.list_tools:
        try:
            if args.as_json:
                print(json.dumps({"ok": True, "count": len(TOOL_DEFINITIONS), "tools": TOOL_DEFINITIONS}, indent=2))
            else:
                print(f"Omni Harness tools ({len(TOOL_DEFINITIONS)}):")
                for tool in TOOL_DEFINITIONS:
                    print(f"  - {tool['name']}: {tool['description']}")
            return 0
        finally:
            server.close()

    if args.openapi:
        try:
            print(json.dumps(server.build_openapi_spec(server_url=f"http://{args.host}:{args.port}"), indent=2))
            return 0
        finally:
            server.close()

    if args.transport == "stdio":
        return server.serve_stdio()

    httpd = server.create_http_server(host=args.host, port=args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        server.close()
    return 0


__all__ = ["PROTOCOL_VERSION", "TOOL_DEFINITIONS", "OmniHarnessServer", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
