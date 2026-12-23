"""Omni Recursive Harness^2 & Expert Prompt Synthesizer (``omni-prompt``).

Clean-room MIT implementation inspired by recursive harness optimization concepts
(Google Research Harness^2, arXiv:2610.14224), combining:

- Twelve structured, battle-tested practitioner prompt patterns (``OMNI_PROMPT_PATTERNS``).
- Pre-task expert gap auditing and request rewriting (``rewrite_as_top_expert``)
  with anti-Goodhart proxy-metric guardrails.
- Deterministic IFEval-inspired instruction constraint verification
  (``verify_instruction_constraints``) with zero LLM-judge guesswork.
- Cross-channel model identifier validation (``validate_channel_model``).
- Eight-component harness manifest snapshots (``init_harness_snapshot``).
- Task-level Propose -> Probe -> Compose contrastive refinement without ground truth
  in parallel and sequential topologies (``propose_probe_compose``).
- Harnessing-level evidence-backed reflection and ranked BM25 Improvement Library
  persistence under ``$OMNI_HOME/state/harness2/`` (``reflect_and_update_library``,
  ``query_improvement_library``).

Pure Python >=3.10 standard library core with zero required runtime dependencies
and full Windows ``PYTHONUTF8=0`` UTF-8 stdio safety.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import hashlib
import json
import math
import os
import re
import secrets
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from . import configure_utf8_stdio, get_omni_home, interchange

HARNESS_COMPONENTS: Tuple[str, ...] = (
    "system_prompt",
    "guardrails",
    "memory",
    "skills",
    "tool_guidance",
    "scripts",
    "subagents",
    "plugins",
)

SUPPORTED_CHANNELS: Tuple[str, ...] = (
    "antigravity",
    "claude_cli",
    "codex",
    "opencode",
    "gemini_cli",
    "router",
)

GOODHART_PROXY_TERMS: Tuple[str, ...] = (
    "benchmark",
    "evaluation",
    "grader",
    "rubric",
    "score",
    "leaderboard",
)

_HARNESS_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")

_COMPONENT_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "system_prompt": (
        "prompt",
        "role",
        "persona",
        "objective",
        "instruction",
        "tone",
        "format",
        "specification",
        "rewrite",
    ),
    "guardrails": (
        "security",
        "privacy",
        "pii",
        "secret",
        "safe",
        "validate",
        "boundary",
        "rollback",
        "policy",
        "sandbox",
        "guardrail",
        "encoding",
        "utf-8",
    ),
    "memory": (
        "memory",
        "handoff",
        "state",
        "ledger",
        "lesson",
        "history",
        "persist",
        "context",
        "cache",
        "reflect",
    ),
    "skills": (
        "skill",
        "playbook",
        "workflow",
        "pattern",
        "checklist",
        "sop",
        "template",
        "procedure",
    ),
    "tool_guidance": (
        "tool",
        "mcp",
        "cli",
        "api",
        "command",
        "shell",
        "http",
        "json",
        "schema",
        "channel",
        "model",
    ),
    "scripts": (
        "script",
        "automation",
        "build",
        "test",
        "ci",
        "compile",
        "smoke",
        "audit",
        "lint",
        "migration",
    ),
    "subagents": (
        "subagent",
        "swarm",
        "delegate",
        "parallel",
        "peer",
        "deliberation",
        "multi-model",
        "review",
        "coordinator",
    ),
    "plugins": (
        "plugin",
        "extension",
        "mcp-server",
        "adapter",
        "bridge",
        "connector",
        "integration",
        "router",
    ),
}

_DEFAULT_COMPONENT_BLUEPRINTS: Dict[str, Dict[str, Any]] = {
    "system_prompt": {
        "summary": "Direct practitioner framing focused on real engineering outcomes and verifiable behavior.",
        "rules": [
            "Lead with observable facts, explicit assumptions, and concrete completion criteria.",
            "Optimize for real user and production reliability rather than synthetic proxy metrics.",
        ],
        "revision": 1,
    },
    "guardrails": {
        "summary": "Zero-secret, path-safe, cross-OS UTF-8 boundaries with atomic persistence.",
        "rules": [
            "Reject path traversal, unvalidated identifiers, secrets, and hardcoded personal paths.",
            "Force UTF-8 with errors='replace' across file, pipe, and stdio boundaries.",
        ],
        "revision": 1,
    },
    "memory": {
        "summary": "Evidence-backed persistent lessons and concise phase handoffs.",
        "rules": [
            "Record only verified findings and dead ends with reproducible evidence.",
            "Keep handoffs concise (<=500 words) and avoid stale speculative state.",
        ],
        "revision": 1,
    },
    "skills": {
        "summary": "Modular domain playbooks loaded on demand to protect context budgets.",
        "rules": [
            "Consult relevant playbooks before editing unfamiliar subsystems.",
            "Codify repeated multi-step procedures as versioned, testable templates.",
        ],
        "revision": 1,
    },
    "tool_guidance": {
        "summary": "Deterministic CLI and MCP invocation with structured error envelopes.",
        "rules": [
            "Validate channel/model formats and tool schemas before dispatching calls.",
            "Prefer bounded, read-only inspection before mutating workspace state.",
        ],
        "revision": 1,
    },
    "scripts": {
        "summary": "Pure-stdlib verification, compilation, and release-audit scripts.",
        "rules": [
            "Run syntax checks, release privacy audits, and isolated live smoke tests before sign-off.",
            "Avoid platform-specific shell assumptions; keep scripts portable across OSes.",
        ],
        "revision": 1,
    },
    "subagents": {
        "summary": "Bounded parallel delegation with strict file ownership and clear done criteria.",
        "rules": [
            "Assign disjoint file ownership to concurrent workers to eliminate merge conflicts.",
            "Require every subagent to return concrete verification evidence, not status-only claims.",
        ],
        "revision": 1,
    },
    "plugins": {
        "summary": "Clean adapter boundaries for external tools, model channels, and MCP extensions.",
        "rules": [
            "Fail gracefully with actionable diagnostics when optional adapters are unavailable.",
            "Keep core runtime zero-dependency and isolate optional integrations behind lazy imports.",
        ],
        "revision": 1,
    },
}

_INVARIANT_CANDIDATE_BANK: Tuple[Dict[str, str], ...] = (
    {
        "component": "guardrails",
        "proposed_rule": "Enforce strict input validation, path containment, and UTF-8 errors='replace' across every boundary.",
        "rationale": "Eliminates Windows cp1252 crashes, path escapes, and malformed-input edge failures.",
    },
    {
        "component": "scripts",
        "proposed_rule": "Verify every edit slice with deterministic compilation, isolated smoke execution, and privacy auditing.",
        "rationale": "Prevents silent regressions and accidental PII or secret leakage before shipping.",
    },
    {
        "component": "system_prompt",
        "proposed_rule": "State explicit assumptions, rollback path, and concrete done criteria prior to mutating state.",
        "rationale": "Reduces requirement drift and ensures verifiable completion without relying on ground truth.",
    },
    {
        "component": "tool_guidance",
        "proposed_rule": "Return structured {ok, error} envelopes on expected validation failures rather than raw tracebacks.",
        "rationale": "Keeps MCP and CLI consumers resilient and simplifies automated recovery.",
    },
    {
        "component": "memory",
        "proposed_rule": "Capture concise evidence-backed lessons and rejected dead ends after each refinement cycle.",
        "rationale": "Prevents repeating failed hypotheses across sessions and compounds harness quality.",
    },
    {
        "component": "subagents",
        "proposed_rule": "Stop after 2 failed retries on the same hypothesis, record evidence, and pivot strategy.",
        "rationale": "Prevents runaway token spend and thrashing loops on misdiagnosed root causes.",
    },
    {
        "component": "skills",
        "proposed_rule": "Scope implementation slices to fewer than 5 files with explicit Re-plan if triggers.",
        "rationale": "Keeps diffs reviewable, preserves prompt-cache locality, and isolates blast radius.",
    },
    {
        "component": "plugins",
        "proposed_rule": "Lazy-load optional modules and validate external channel/model contracts upfront.",
        "rationale": "Preserves fast startup, zero core dependency footprint, and early contract errors.",
    },
)

OMNI_PROMPT_PATTERNS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "expert-gap-audit",
        "title": "Expert Gap Audit & Request Rewriter",
        "category": "prompt-synthesis",
        "when_to_use": (
            "Before starting any non-trivial engineering, architecture, or operational task "
            "where blind spots, missing constraints, or implicit risks could derail execution."
        ),
        "template": (
            "Before executing this task, answer as a top {role} in {domain}: "
            "What would a top professional do here that I am not asking for? "
            "Rewrite my request the way an expert would execute the job.\n\n"
            "Original Request:\n{request}\n\n"
            "Produce:\n"
            "1. Unprompted top-professional checks (edge cases, security/privacy, cross-OS UTF-8 portability, "
            "error boundaries, verification & rollback).\n"
            "2. A <5-file execution plan with explicit Re-plan if triggers.\n"
            "3. Concrete done criteria grounded in real user behavior (not proxy scores).\n"
            "4. Explicit assumptions and high-leverage clarifying questions."
        ),
        "guardrails": [
            "Reject empty or ambiguous requests without surfacing explicit assumptions.",
            "Avoid Goodhart proxy optimization (do not game scores, graders, or rubrics).",
            "Anchor every added check to a real failure mode rather than generic boilerplate.",
        ],
    },
    {
        "id": "propose-probe-compose",
        "title": "Harness^2 Propose -> Probe -> Compose Refinement",
        "category": "recursive-harness",
        "when_to_use": (
            "When refining an 8-component agent harness for a demanding task without access to "
            "ground-truth labels, balancing general invariants against domain-specific adaptations."
        ),
        "template": (
            "Run a Harness^2 task-level refinement cycle for:\n"
            "- Task: {task}\n"
            "- Base Harness: {base_harness}\n"
            "- Topology: {mode} (k={k})\n\n"
            "1. Propose: Generate contrastive candidate edits split between invariant engineering "
            "rigor and domain-specific specialization.\n"
            "2. Probe: Evaluate contrastive behavioral signals, failure modes, and component coverage "
            "without assuming ground-truth answers.\n"
            "3. Compose: Synthesize non-conflicting improvements into version+1 with explicit component diffs."
        ),
        "guardrails": [
            "Separate invariant general rules from domain-specific adaptations before composing.",
            "Never overfit harness edits to a single synthetic metric or evaluator rubric.",
            "Support dry-run inspection before mutating persisted harness snapshots.",
        ],
    },
    {
        "id": "experience-reflector",
        "title": "Harness^2 Experience Reflector & Improvement Library",
        "category": "recursive-harness",
        "when_to_use": (
            "After completing or aborting a task run, to distill verified behavioral observations "
            "into durable, deduplicated lessons for future harness cycles."
        ),
        "template": (
            "Reflect on completed run `{run_id}` for task: {task}\n"
            "Adopted Harness: {adopted_harness}\n"
            "Observed Evidence: {evidence}\n\n"
            "Extract concise, falsifiable lessons that:\n"
            "1. Name the exact failure mode or reliability gain observed.\n"
            "2. Map to one or more of the 8 harness components.\n"
            "3. State the concrete behavioral rule to apply in future runs."
        ),
        "guardrails": [
            "Require concrete observational evidence; discard speculative or vague platitudes.",
            "Deduplicate against existing Improvement Library entries before persisting.",
            "Flag and strip any lesson phrased around gaming a grader, rubric, or leaderboard.",
        ],
    },
    {
        "id": "first-principles-architect",
        "title": "First-Principles <5-File Slice Architect",
        "category": "architecture",
        "when_to_use": (
            "When decomposing a complex feature, refactor, or system change into small, "
            "independently verifiable slices that preserve cache efficiency and rollback safety."
        ),
        "template": (
            "Decompose the following objective from first principles into reviewable <5-file slices:\n"
            "Objective: {objective}\n"
            "Constraints: {constraints}\n\n"
            "For each slice, specify:\n"
            "- Owned files (<5) and public contracts/interfaces.\n"
            "- Primary invariants and edge-case failure modes.\n"
            "- Verification command proving the slice works end-to-end.\n"
            "- Re-plan if: concrete trigger conditions that invalidate this design."
        ),
        "guardrails": [
            "Keep every implementation slice strictly under 5 modified files.",
            "Define explicit Re-plan if triggers before writing production code.",
            "Inspect actual callers, callees, and schemas before proposing interface changes.",
        ],
    },
    {
        "id": "adversarial-red-team",
        "title": "Adversarial Evidence-First Red-Team Reviewer",
        "category": "verification",
        "when_to_use": (
            "When reviewing diffs, release candidates, MCP servers, or parsers for security bugs, "
            "encoding breaks, PII leaks, or subtle contract drift."
        ),
        "template": (
            "Act as an adversarial principal reviewer auditing: {target}\n\n"
            "Hunt systematically for:\n"
            "1. Functional bugs, off-by-one boundaries, and unhandled error paths.\n"
            "2. Security & privacy leaks (path traversal, command injection, secrets, personal paths).\n"
            "3. Cross-OS encoding hazards (Windows PYTHONUTF8=0 / cp1252 stdio, CRLF/LF, atomic writes).\n"
            "4. Contract drift between docstrings, CLI flags, MCP schemas, and runtime outputs.\n\n"
            "Report only evidence-backed findings with file/line references, impact, and minimal fix."
        ),
        "guardrails": [
            "Cite concrete code locations or execution outputs for every finding.",
            "Do not invent speculative issues unsupported by the codebase.",
            "Prioritize severe correctness, security, and portability defects over style nits.",
        ],
    },
    {
        "id": "root-cause-debugger",
        "title": "Falsifiable Root-Cause Debugger (2-Try Stop)",
        "category": "debugging",
        "when_to_use": (
            "When diagnosing failing tests, flaky runtime errors, encoding crashes, or regressions "
            "without falling into blind trial-and-error loops."
        ),
        "template": (
            "Diagnose the observed failure systematically:\n"
            "Symptom: {symptom}\n"
            "Reproduction: {repro}\n\n"
            "Workflow:\n"
            "1. Capture exact error output and minimal reproduction.\n"
            "2. Form 1-3 falsifiable root-cause hypotheses ranked by evidence.\n"
            "3. Run the cheapest diagnostic check that disproves or confirms the top hypothesis.\n"
            "4. Apply the minimal root-cause fix and re-run verification.\n"
            "Anti-thrash rule: After 2 failed fix attempts on the same hypothesis, STOP, record dead ends, "
            "and switch investigation angle."
        ),
        "guardrails": [
            "Enforce the 2-try anti-thrash stop rule on repeated failing edits.",
            "Fix root causes rather than masking symptoms with broad try/except blocks.",
            "Always verify with the original reproduction plus a regression check.",
        ],
    },
    {
        "id": "curator-handoff-loop",
        "title": "Curator Supervisor & <=500-Word Phase Handoff",
        "category": "orchestration",
        "when_to_use": (
            "When closing a phase, approaching prompt-cache or context-window thresholds, or "
            "transferring work cleanly to a fresh agent session or human supervisor."
        ),
        "template": (
            "Produce an immutable <=500-word phase handoff for:\n"
            "Goal: {goal}\n"
            "Completed Phase: {completed_phase}\n\n"
            "Include exactly six concise sections:\n"
            "1. Goal & Scope (approved scope + actions requiring explicit approval)\n"
            "2. Repo State (branch, dirty files, head commit)\n"
            "3. Decisions & Dead Ends (settled choices + rejected paths)\n"
            "4. Active File Map (only files relevant to next slice)\n"
            "5. Checks & Open Gaps (verified commands vs unverified items)\n"
            "6. Next Step & Quota Snapshot (single concrete next action + token/cache status)"
        ),
        "guardrails": [
            "Stay strictly at or under 500 words so the receiving session starts lean.",
            "Scrub secrets, tokens, and personal user-profile paths before writing.",
            "Distinguish verified checks from unverified assumptions clearly.",
        ],
    },
    {
        "id": "multi-model-deliberation",
        "title": "Multi-Model Synthesis (KEEP / EXPLORE / CHALLENGE / CORE / SHIFT)",
        "category": "orchestration",
        "when_to_use": (
            "When synthesizing independent analyses from multiple models or peer reviewers on "
            "high-stakes architecture, trade-offs, or debugging decisions."
        ),
        "template": (
            "Synthesize independent model/reviewer perspectives on: {topic}\n"
            "Inputs: {perspectives}\n\n"
            "Classify every substantive point into five explicit buckets:\n"
            "- KEEP: Convergent, evidence-backed decisions to adopt immediately.\n"
            "- EXPLORE: Promising hypotheses needing a cheap spike or probe.\n"
            "- CHALLENGE: Contradictions or hidden risks requiring adversarial verification.\n"
            "- CORE: Non-negotiable invariants and hard constraints.\n"
            "- SHIFT: Assumptions that changed based on new evidence.\n\n"
            "End with a single committed decision and next verifiable action."
        ),
        "guardrails": [
            "Weight claims by concrete evidence rather than model confidence or verbosity.",
            "Preserve minority objections in CHALLENGE until disproved with facts.",
            "Avoid circular re-delegation when acting inside a nested review pass.",
        ],
    },
    {
        "id": "reverse-engineer-triage",
        "title": "Evidence-Bundle Static Binary & Protocol Triage",
        "category": "reverse-engineering",
        "when_to_use": (
            "When safely analyzing binaries, archives, Electron bundles, or undocumented file "
            "formats using read-only static inspection."
        ),
        "template": (
            "Perform bounded static triage on artifact: {target_path}\n\n"
            "Build an evidence bundle containing:\n"
            "1. File identity: size, SHA-256, magic headers, container/archive inventory.\n"
            "2. Structural map: entry points, symbol tables, manifest metadata, string anchors.\n"
            "3. Protocol/format hypotheses: field offsets, encodings, framing, checksums.\n"
            "4. Open unknowns & safe next static probes (read-only)."
        ),
        "guardrails": [
            "Stay strictly read-only; never execute untrusted binaries during triage.",
            "Record byte offsets, hashes, and exact signatures to back every claim.",
            "Bound file scans and output sizes to protect context and memory.",
        ],
    },
    {
        "id": "spec-to-tdd-ship",
        "title": "Contract-First TDD & Deterministic Ship Checklist",
        "category": "delivery",
        "when_to_use": (
            "When implementing a new module, CLI, or MCP tool from an explicit contract and "
            "requiring deterministic proof before sign-off."
        ),
        "template": (
            "Execute contract-first delivery for: {feature}\n"
            "Contract: {contract}\n\n"
            "Steps:\n"
            "1. Enumerate every public symbol, CLI subcommand, schema field, and error condition.\n"
            "2. Design minimal failing tests or deterministic smoke assertions covering happy paths and edge cases.\n"
            "3. Implement clean, stdlib-first production code satisfying the exact contract.\n"
            "4. Verify with syntax compilation (-W error::SyntaxWarning), privacy audit, and isolated "
            "PYTHONUTF8=0 live smoke runs."
        ),
        "guardrails": [
            "Never claim completion without running real verification commands.",
            "Test both valid inputs and expected validation error paths.",
            "Verify UTF-8 safety under PYTHONUTF8=0 and zero-PII compliance before reporting done.",
        ],
    },
    {
        "id": "paper-orchestra-research",
        "title": "Evidence-Verified Technical Paper & Report Pipeline",
        "category": "research",
        "when_to_use": (
            "When authoring a technical report, architecture RFC, or research paper that requires "
            "multi-stage literature gathering, claim-to-evidence traceability, and independent critique."
        ),
        "template": (
            "Run a multi-stage evidence-verified authoring pipeline for: {topic}\n"
            "Audience & Scope: {scope}\n"
            "Primary Sources / Artifacts: {sources}\n\n"
            "Execute five gated stages:\n"
            "1. Evidence Gather: Collect primary citations, code/file anchors, metrics, and exact measurements.\n"
            "2. Structured Outline: Map thesis, methodology, claims, and explicit evidence slots per section.\n"
            "3. Claim-Verified Draft: Write each section citing concrete observations; flag any unsupported claim.\n"
            "4. Independent Reviewer Critique: Audit logical gaps, missing ablations, unstated assumptions, and clarity.\n"
            "5. Targeted Revision: Resolve every critique item with traceable edits and a final verification log."
        ),
        "guardrails": [
            "Every quantitative or architectural claim must link to a verified artifact, measurement, or citation.",
            "Separate the drafting pass from the adversarial reviewer critique pass to prevent confirmation bias.",
            "Flag open limitations and negative results explicitly instead of smoothing them over.",
        ],
    },
    {
        "id": "scientific-tuning-playbook",
        "title": "Controlled Single-Variable Scientific Tuning Playbook",
        "category": "optimization",
        "when_to_use": (
            "When tuning model hyperparameters, prompt/harness configurations, retrieval parameters, "
            "or system performance where confounding changes hide true causal effects."
        ),
        "template": (
            "Execute controlled scientific tuning for: {system}\n"
            "Target Objective & Guardrail Metrics: {objective}\n\n"
            "Protocol:\n"
            "1. Lock Baseline: Record exact config, seed/environment, and reproducible baseline measurements.\n"
            "2. Diagnostic Logging First: Instrument latency, failure modes, and intermediate distributions before tuning.\n"
            "3. Single-Variable Ablation: Vary one factor per experiment with explicit hypothesis and expected direction.\n"
            "4. Statistical & Practical Decision: Promote a change only when it beats baseline cleanly without regressions.\n"
            "5. Update Playbook: Persist winning settings, rejected ablations, and boundary regimes."
        ),
        "guardrails": [
            "Never change multiple independent knobs in one run when attributing causal lift.",
            "Always capture diagnostic telemetry before proposing speculative tuning edits.",
            "Guard against overfitting to a narrow probe set; check generalization and worst-case slices.",
        ],
    },
)

_PATTERNS_BY_ID: Dict[str, Dict[str, Any]] = {p["id"]: p for p in OMNI_PROMPT_PATTERNS}


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace", newline="\n") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_json_file(path: Path) -> Dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def _resolve_harness2_root(omni_home: Optional[Union[str, Path]] = None) -> Path:
    base = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()
    return base / "state" / "harness2"


def _validate_harness_name(name: str) -> str:
    cleaned = str(name or "").strip()
    if not _HARNESS_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Invalid harness name '{name}'. Must match ^[a-z0-9][a-z0-9_-]{{0,63}}$ "
            "(lowercase ASCII letters, digits, '_' or '-', no spaces or path separators)."
        )
    return cleaned


def _detect_goodhart_warnings(texts: Iterable[str]) -> List[str]:
    combined = "\n".join(str(t or "") for t in texts)
    warnings: List[str] = []
    for term in GOODHART_PROXY_TERMS:
        if re.search(rf"(?i)\b{re.escape(term)}s?\b", combined):
            warnings.append(
                f"Anti-Goodhart notice: proxy term '{term}' detected. Anchor optimization on real "
                f"practitioner outcomes, observable reliability, and user value rather than gaming '{term}' metrics."
            )
    return warnings


def _infer_touched_components(text: str, *, include_defaults: bool = True) -> List[str]:
    lowered = str(text or "").lower()
    matched: List[str] = []
    for comp in HARNESS_COMPONENTS:
        keywords = _COMPONENT_KEYWORDS.get(comp, ())
        if any(kw in lowered for kw in keywords):
            matched.append(comp)
    if include_defaults:
        for base_comp in ("system_prompt", "guardrails"):
            if base_comp not in matched:
                matched.append(base_comp)
    # Preserve canonical HARNESS_COMPONENTS order
    return [c for c in HARNESS_COMPONENTS if c in matched]


def _normalize_component_entry(comp_name: str, raw_val: Any) -> Dict[str, Any]:
    default_entry = copy.deepcopy(_DEFAULT_COMPONENT_BLUEPRINTS[comp_name])
    if raw_val is None:
        return default_entry
    if isinstance(raw_val, str):
        text = raw_val.strip()
        if not text:
            return default_entry
        return {"summary": text, "rules": [text], "revision": 1}
    if isinstance(raw_val, (list, tuple)):
        rules = [str(item).strip() for item in raw_val if str(item).strip()]
        if not rules:
            return default_entry
        return {"summary": rules[0], "rules": rules, "revision": 1}
    if isinstance(raw_val, dict):
        summary = str(raw_val.get("summary") or default_entry["summary"]).strip()
        raw_rules = raw_val.get("rules")
        if isinstance(raw_rules, (list, tuple)):
            rules = [str(item).strip() for item in raw_rules if str(item).strip()]
        elif isinstance(raw_rules, str) and raw_rules.strip():
            rules = [raw_rules.strip()]
        else:
            rules = list(default_entry["rules"])
        rev_raw = raw_val.get("revision", 1)
        try:
            revision = max(1, int(rev_raw))
        except (TypeError, ValueError):
            revision = 1
        out: Dict[str, Any] = {"summary": summary, "rules": rules, "revision": revision}
        for extra_k, extra_v in raw_val.items():
            if extra_k not in out:
                out[extra_k] = copy.deepcopy(extra_v)
        return out
    raise ValueError(f"Unsupported value type for harness component '{comp_name}': {type(raw_val).__name__}")


def _compute_snapshot_sha256(name: str, version: int, components: Dict[str, Any]) -> str:
    canonical = json.dumps(
        {"name": name, "version": version, "components": components},
        sort_keys=True,
        ensure_ascii=False,
    )
    return _sha256_text(canonical)


def _build_snapshot_dict(
    name: str,
    *,
    version: int = 1,
    components: Optional[Dict[str, Any]] = None,
    created_at: Optional[str] = None,
    updated_at: Optional[str] = None,
) -> Dict[str, Any]:
    if components is not None:
        if not isinstance(components, dict):
            raise ValueError("components must be a JSON object mapping harness component names to values.")
        unknown = sorted(set(components.keys()) - set(HARNESS_COMPONENTS))
        if unknown:
            raise ValueError(
                f"Unknown harness component(s): {', '.join(unknown)}. "
                f"Valid components: {', '.join(HARNESS_COMPONENTS)}."
            )
    normalized: Dict[str, Dict[str, Any]] = {}
    for comp in HARNESS_COMPONENTS:
        raw_val = components.get(comp) if isinstance(components, dict) and comp in components else None
        normalized[comp] = _normalize_component_entry(comp, raw_val)
    now = _utc_now_iso()
    snap = {
        "schema_version": 1,
        "name": name,
        "version": int(version),
        "created_at": created_at or now,
        "updated_at": updated_at or now,
        "components": normalized,
    }
    snap["sha256"] = _compute_snapshot_sha256(name, int(str(snap["version"])), normalized)
    return snap


def list_prompt_patterns(category: Optional[str] = None) -> Dict[str, Any]:
    """List bundled Omni practitioner prompt patterns, optionally filtered by category."""
    all_categories = sorted({p["category"] for p in OMNI_PROMPT_PATTERNS})
    cat_filter = str(category).strip().lower() if category is not None and str(category).strip() else None
    if cat_filter:
        matched = [copy.deepcopy(p) for p in OMNI_PROMPT_PATTERNS if p["category"].lower() == cat_filter]
    else:
        matched = [copy.deepcopy(p) for p in OMNI_PROMPT_PATTERNS]
    return {
        "ok": True,
        "count": len(matched),
        "categories": all_categories,
        "patterns": matched,
    }


def get_prompt_pattern(pattern_id: str) -> Dict[str, Any]:
    """Fetch a single structured prompt pattern by ID."""
    key = str(pattern_id or "").strip().lower()
    if not key or key not in _PATTERNS_BY_ID:
        available = ", ".join(p["id"] for p in OMNI_PROMPT_PATTERNS)
        raise KeyError(f"Unknown prompt pattern '{pattern_id}'. Available patterns: {available}")
    return {
        "ok": True,
        "pattern": copy.deepcopy(_PATTERNS_BY_ID[key]),
    }


def rewrite_as_top_expert(
    request: str,
    *,
    role: str = "principal systems engineer",
    domain: str = "software engineering",
    constraints: Optional[Sequence[str]] = None,
    include_gap_questions: bool = True,
    anti_goodhart: bool = True,
) -> Dict[str, Any]:
    """Perform a pre-task top-professional gap audit and expert request rewrite."""
    req_clean = str(request or "").strip()
    if not req_clean:
        raise ValueError("request must be a non-empty string.")

    role_clean = str(role or "").strip() or "principal systems engineer"
    domain_clean = str(domain or "").strip() or "software engineering"

    if constraints is None:
        constraint_list: List[str] = []
    elif isinstance(constraints, str):
        constraint_list = [constraints.strip()] if constraints.strip() else []
    else:
        constraint_list = [str(c).strip() for c in constraints if str(c).strip()]

    expert_gap_prompt = (
        f"Before executing this task, answer as a top {role_clean} in {domain_clean}: "
        "What would a top professional do here that I am not asking for? "
        "Rewrite my request the way an expert would execute the job, explicitly surfacing "
        "unasked edge cases, security/privacy boundaries, cross-OS UTF-8 portability hazards, "
        "error-handling and rollback requirements, a <5-file verifiable execution plan with "
        "Re-plan if triggers, concrete done criteria, and explicit assumptions.\n\n"
        f"Original request:\n{req_clean}"
    )
    if constraint_list:
        expert_gap_prompt += "\n\nHard constraints:\n" + "\n".join(f"- {c}" for c in constraint_list)

    missing_professional_checks: List[str] = [
        "Edge cases & input boundaries: validate empty/whitespace inputs, malformed identifiers, path traversal, and idempotent re-runs.",
        "Security & privacy hygiene: enforce zero secrets, zero PII, no hardcoded personal paths, and least-privilege defaults.",
        "Cross-OS & UTF-8 portability: guarantee safe execution on Windows PYTHONUTF8=0 (cp1252) with UTF-8 errors='replace' and atomic writes.",
        "Error boundaries & anti-thrash discipline: return actionable typed errors, preserve partial state cleanly, and stop/re-plan after 2 failed retries.",
        "Verification & rollback plan: prove behavior with deterministic tests/smoke checks and keep mutations dry-runnable or safely reversible.",
    ]

    req_lower = req_clean.lower()
    if any(tok in req_lower for tok in ("mcp", "api", "cli", "tool", "http", "schema")):
        missing_professional_checks.append(
            "Interface contract parity: keep CLI flags, MCP input schemas, and structured JSON envelopes strictly aligned."
        )
    if any(tok in req_lower for tok in ("state", "file", "json", "storage", "persist", "memory", "database")):
        missing_professional_checks.append(
            "Crash-safe persistence: write temporary files in the target directory, fsync, and commit via atomic os.replace."
        )
    if any(tok in req_lower for tok in ("model", "agent", "swarm", "channel", "router", "llm")):
        missing_professional_checks.append(
            "Channel & context governance: validate channel-specific model ID formats and guard against prompt-cache invalidation."
        )

    goodhart_warnings = _detect_goodhart_warnings([req_clean, *constraint_list]) if anti_goodhart else []
    touched_components = _infer_touched_components(
        " ".join([req_clean, domain_clean, *constraint_list]),
        include_defaults=True,
    )

    constraints_block = (
        "\n".join(f"- {c}" for c in constraint_list)
        if constraint_list
        else "- Preserve existing public contracts, zero-dependency stdlib portability, and clean rollback boundaries."
    )
    checks_block = "\n".join(f"- {chk}" for chk in missing_professional_checks)

    rewritten_sections: List[str] = [
        f"## Objective\nAct as a top {role_clean} in {domain_clean} to deliver: {req_clean}",
        f"## Unprompted Top-Professional Checks\n{checks_block}\n\n### Explicit Constraints\n{constraints_block}",
        (
            "## <5-File Execution Plan\n"
            "1. Inspect existing callers, schemas, and adjacent modules before editing.\n"
            "2. Implement the core change in a focused slice touching fewer than 5 files.\n"
            "3. Exercise happy paths, invalid-input error paths, and cross-OS UTF-8 boundaries.\n"
            "4. Run compilation, release privacy/secret audit, and isolated live smoke verification.\n"
            "- Re-plan if: scope expands beyond 5 files, an upstream contract conflicts with requirements, "
            "or 2 consecutive verification attempts fail on the same root cause."
        ),
        (
            "## Concrete Done Criteria\n"
            "- All contract functions, schemas, and error paths are verified by deterministic automated checks.\n"
            "- Isolated live smoke succeeds with PYTHONUTF8=0 and zero untracked secret/PII findings.\n"
            "- All mutations are atomic, reversible, and leave existing behavior intact."
        ),
        (
            "## Explicit Assumptions\n"
            f"- Domain context is {domain_clean} executed by a {role_clean}.\n"
            "- Target environment may be Windows, macOS, or Linux with non-UTF-8 default console encoding.\n"
            "- Real practitioner reliability takes precedence over any synthetic proxy metric."
        ),
    ]

    if include_gap_questions:
        rewritten_sections.append(
            "## High-Leverage Gap Questions\n"
            "1. Which failure mode is most costly in production (silent corruption, breaking an existing caller, or latency)?\n"
            "2. Are there non-negotiable backwards-compatibility contracts or external consumers that must not change?\n"
            "3. What deterministic smoke test or acceptance check should gate sign-off?"
        )

    if goodhart_warnings:
        rewritten_sections.append(
            "## Anti-Goodhart Guardrails\n" + "\n".join(f"- {w}" for w in goodhart_warnings)
        )

    rewritten_prompt = "\n\n".join(rewritten_sections)

    return {
        "ok": True,
        "role": role_clean,
        "domain": domain_clean,
        "original_request": req_clean,
        "expert_gap_prompt": expert_gap_prompt,
        "rewritten_prompt": rewritten_prompt,
        "missing_professional_checks": missing_professional_checks,
        "touched_components": touched_components,
        "goodhart_warnings": goodhart_warnings,
    }


def _normalize_str_sequence(values: Optional[Union[str, Sequence[str]]]) -> List[str]:
    if values is None:
        return []
    if isinstance(values, str):
        cleaned = values.strip()
        return [cleaned] if cleaned else []
    out: List[str] = []
    for item in values:
        cleaned = str(item or "").strip()
        if cleaned:
            out.append(cleaned)
    return out


def _validate_non_negative_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a non-negative integer.")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a non-negative integer.") from exc
    if parsed < 0:
        raise ValueError(f"{name} must be >= 0; got {parsed}.")
    return parsed


def _count_bullets_and_code_blocks(text: str) -> Tuple[int, int]:
    """Deterministically count markdown bullet items (outside fences) and complete fenced code blocks."""
    bullet_re = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)\S")
    fence_re = re.compile(r"^\s*(```+|~~~+)")
    in_fence_char: Optional[str] = None
    in_fence_len = 0
    bullet_count = 0
    code_block_count = 0

    for line in text.splitlines():
        m_fence = fence_re.match(line)
        if m_fence:
            marker = m_fence.group(1)
            f_char = marker[0]
            f_len = len(marker)
            if in_fence_char is None:
                in_fence_char = f_char
                in_fence_len = f_len
            elif f_char == in_fence_char and f_len >= in_fence_len:
                code_block_count += 1
                in_fence_char = None
                in_fence_len = 0
            continue
        if in_fence_char is None and bullet_re.match(line):
            bullet_count += 1

    return bullet_count, code_block_count


def verify_instruction_constraints(
    text: str,
    *,
    max_words: Optional[int] = None,
    min_words: Optional[int] = None,
    required_sections: Optional[Sequence[str]] = None,
    required_keywords: Optional[Sequence[str]] = None,
    forbidden_keywords: Optional[Sequence[str]] = None,
    must_be_json: bool = False,
    max_bullets: Optional[int] = None,
    require_code_block: bool = False,
    no_secrets: bool = True,
) -> Dict[str, Any]:
    """Deterministically verify structural, lexical, formatting, and secret-hygiene constraints.

    Clean-room MIT verifier inspired by verifiable instruction-following evaluation (IFEval),
    eliminating subjective LLM-judge guesswork.
    """
    if text is None or not isinstance(text, str):
        raise ValueError("text must be a string.")

    max_w = _validate_non_negative_int(max_words, "max_words") if max_words is not None else None
    min_w = _validate_non_negative_int(min_words, "min_words") if min_words is not None else None
    if max_w is not None and min_w is not None and min_w > max_w:
        raise ValueError(f"min_words ({min_w}) cannot exceed max_words ({max_w}).")
    max_b = _validate_non_negative_int(max_bullets, "max_bullets") if max_bullets is not None else None

    req_sections = _normalize_str_sequence(required_sections)
    req_keywords = _normalize_str_sequence(required_keywords)
    forb_keywords = _normalize_str_sequence(forbidden_keywords)

    word_count = len(text.split())
    bullet_count, code_block_count = _count_bullets_and_code_blocks(text)
    lower_text = text.lower()

    checks: List[Dict[str, Any]] = []

    if max_w is not None:
        ok_w = word_count <= max_w
        checks.append(
            {
                "constraint": "max_words",
                "passed": ok_w,
                "detail": f"word_count={word_count} {'<=' if ok_w else '>'} max_words={max_w}",
            }
        )

    if min_w is not None:
        ok_min = word_count >= min_w
        checks.append(
            {
                "constraint": "min_words",
                "passed": ok_min,
                "detail": f"word_count={word_count} {'>=' if ok_min else '<'} min_words={min_w}",
            }
        )

    for sec in req_sections:
        sec_esc = re.escape(sec)
        heading_pat = re.compile(
            rf"(?im)^[ \t]*(?:#{{1,6}}[ \t]+.*{sec_esc}|(?:\d+[.)][ \t]+)?(?:\*\*|__)?{sec_esc}(?:\*\*|__)?[ \t]*:?[ \t]*$)"
        )
        found = bool(heading_pat.search(text))
        checks.append(
            {
                "constraint": f"required_section:{sec}",
                "passed": found,
                "detail": f"Section '{sec}' {'found' if found else 'not found'}.",
            }
        )

    for kw in req_keywords:
        found = kw.lower() in lower_text
        checks.append(
            {
                "constraint": f"required_keyword:{kw}",
                "passed": found,
                "detail": f"Keyword '{kw}' {'present' if found else 'missing'}.",
            }
        )

    for kw in forb_keywords:
        present = kw.lower() in lower_text
        checks.append(
            {
                "constraint": f"forbidden_keyword:{kw}",
                "passed": not present,
                "detail": f"Forbidden keyword '{kw}' {'detected' if present else 'absent'}.",
            }
        )

    if must_be_json:
        stripped = text.strip()
        try:
            json.loads(stripped)
            json_ok = True
            json_detail = "Payload is valid JSON."
        except json.JSONDecodeError as exc:
            json_ok = False
            json_detail = f"Invalid JSON: {exc.msg} (line {exc.lineno}, col {exc.colno})."
        checks.append(
            {
                "constraint": "must_be_json",
                "passed": json_ok,
                "detail": json_detail,
            }
        )

    if max_b is not None:
        ok_b = bullet_count <= max_b
        checks.append(
            {
                "constraint": "max_bullets",
                "passed": ok_b,
                "detail": f"bullet_count={bullet_count} {'<=' if ok_b else '>'} max_bullets={max_b}",
            }
        )

    if require_code_block:
        ok_cb = code_block_count >= 1
        checks.append(
            {
                "constraint": "require_code_block",
                "passed": ok_cb,
                "detail": f"Found {code_block_count} complete fenced code block(s).",
            }
        )

    if no_secrets:
        from . import handoff

        redacted = handoff.redact_sensitive_text(text)
        clean_ok = redacted == text
        checks.append(
            {
                "constraint": "no_secrets",
                "passed": clean_ok,
                "detail": (
                    "No secrets, credentials, or hardcoded OS home paths detected."
                    if clean_ok
                    else "Detected redactable secret, credential, or hardcoded OS home path."
                ),
            }
        )

    failed_constraints = [c["constraint"] for c in checks if not c["passed"]]
    passed = len(failed_constraints) == 0
    pass_rate = round(sum(1 for c in checks if c["passed"]) / len(checks), 4) if checks else 1.0

    return {
        "ok": True,
        "passed": passed,
        "pass_rate": pass_rate,
        "word_count": word_count,
        "bullet_count": bullet_count,
        "checks": checks,
        "failed_constraints": failed_constraints,
    }


def validate_channel_model(channel: str, model: str) -> Dict[str, Any]:
    """Validate that a channel name and model identifier match channel-specific formatting rules."""
    chan = str(channel or "").strip().lower()
    if chan not in SUPPORTED_CHANNELS:
        raise ValueError(
            f"Unsupported channel '{channel}'. Supported channels: {', '.join(SUPPORTED_CHANNELS)}."
        )

    mod = str(model or "").strip()
    if not mod:
        raise ValueError("model must be a non-empty string.")
    if any(ch.isspace() for ch in mod):
        raise ValueError(f"Invalid model identifier '{model}': whitespace is not allowed.")

    if chan == "opencode":
        if "/" not in mod or mod.startswith("/") or mod.endswith("/"):
            raise ValueError(
                f"Channel 'opencode' requires a provider-prefixed 'provider/model' identifier; got '{mod}'."
            )
        provider, model_part = mod.split("/", 1)
        if not provider.strip() or not model_part.strip() or model_part.startswith("/"):
            raise ValueError(
                f"Channel 'opencode' requires non-empty provider and model segments in 'provider/model'; got '{mod}'."
            )
    elif chan == "claude_cli":
        if "/" in mod:
            raise ValueError(
                f"Channel 'claude_cli' requires a bare model ID without a provider '/' prefix; got '{mod}'."
            )
    else:
        if mod.startswith("/") or mod.endswith("/") or "//" in mod:
            raise ValueError(f"Invalid model identifier '{mod}' for channel '{chan}'.")

    return {
        "ok": True,
        "channel": chan,
        "model": mod,
        "validated": True,
    }


def init_harness_snapshot(
    name: str = "default",
    *,
    components: Optional[Dict[str, Any]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Atomically initialize or load an 8-component Harness^2 manifest snapshot."""
    slug = _validate_harness_name(name)
    harnesses_dir = _resolve_harness2_root(omni_home) / "harnesses"
    harnesses_dir.mkdir(parents=True, exist_ok=True)
    snap_path = (harnesses_dir / f"{slug}.json").resolve()
    try:
        snap_path.relative_to(harnesses_dir.resolve())
    except ValueError as exc:
        raise ValueError(f"Harness snapshot path escapes harness directory for '{slug}'.") from exc

    if snap_path.is_file() and not overwrite:
        existing = _read_json_file(snap_path)
        existing_comps = existing.get("components") if isinstance(existing.get("components"), dict) else None
        normalized = _build_snapshot_dict(
            slug,
            version=int(existing.get("version", 1)),
            components=existing_comps,
            created_at=str(existing.get("created_at") or _utc_now_iso()),
            updated_at=str(existing.get("updated_at") or _utc_now_iso()),
        )
        return {
            "ok": True,
            "created": False,
            "name": normalized["name"],
            "version": normalized["version"],
            "sha256": normalized["sha256"],
            "components": normalized["components"],
            "path": str(snap_path),
            "snapshot": normalized,
        }

    snap = _build_snapshot_dict(slug, version=1, components=components)
    _atomic_write_json(snap_path, snap)
    return {
        "ok": True,
        "created": True,
        "name": snap["name"],
        "version": snap["version"],
        "sha256": snap["sha256"],
        "components": snap["components"],
        "path": str(snap_path),
        "snapshot": snap,
    }


def _tokenize_for_bm25(text: str) -> List[str]:
    return [tok for tok in _TOKEN_RE.findall(str(text or "").lower()) if len(tok) >= 2]


def query_improvement_library(
    query: str = "",
    *,
    domain: str = "",
    limit: int = 10,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Search the persisted Harness^2 Improvement Library using stdlib BM25 ranking."""
    library_path = _resolve_harness2_root(omni_home) / "library" / "improvement_library.json"
    query_clean = str(query or "").strip()
    domain_clean = str(domain or "").strip()
    limit_val = max(1, min(200, int(limit)))

    if not library_path.is_file():
        return {
            "ok": True,
            "query": query_clean,
            "domain": domain_clean,
            "count": 0,
            "total_lessons": 0,
            "library_path": str(library_path),
            "results": [],
            "lessons": [],
        }

    data = _read_json_file(library_path)
    _raw_all_lessons = data.get("lessons")
    all_lessons: List[Any] = _raw_all_lessons if isinstance(_raw_all_lessons, list) else []

    filtered: List[Dict[str, Any]] = []
    dom_lower = domain_clean.lower()
    for entry in all_lessons:
        if not isinstance(entry, dict):
            continue
        if dom_lower:
            entry_dom = str(entry.get("domain") or "").lower()
            if dom_lower not in entry_dom:
                continue
        filtered.append(entry)

    if not filtered:
        return {
            "ok": True,
            "query": query_clean,
            "domain": domain_clean,
            "count": 0,
            "total_lessons": len(all_lessons),
            "library_path": str(library_path),
            "results": [],
            "lessons": [],
        }

    if not query_clean:
        recent = list(reversed(filtered))[:limit_val]
        ranked = [{**copy.deepcopy(item), "score": 1.0} for item in recent]
        return {
            "ok": True,
            "query": query_clean,
            "domain": domain_clean,
            "count": len(ranked),
            "total_lessons": len(all_lessons),
            "library_path": str(library_path),
            "results": ranked,
            "lessons": ranked,
        }

    query_tokens = _tokenize_for_bm25(query_clean)
    if not query_tokens:
        return {
            "ok": True,
            "query": query_clean,
            "domain": domain_clean,
            "count": 0,
            "total_lessons": len(all_lessons),
            "library_path": str(library_path),
            "results": [],
            "lessons": [],
        }

    docs_tokens: List[List[str]] = []
    doc_freqs: Counter[str] = Counter()
    for entry in filtered:
        comp_str = " ".join(entry.get("components") or []) if isinstance(entry.get("components"), list) else ""
        blob = " ".join(
            [
                str(entry.get("lesson") or ""),
                str(entry.get("task") or ""),
                str(entry.get("evidence") or ""),
                str(entry.get("domain") or ""),
                comp_str,
            ]
        )
        toks = _tokenize_for_bm25(blob)
        docs_tokens.append(toks)
        for unique_tok in set(toks):
            doc_freqs[unique_tok] += 1

    num_docs = len(filtered)
    avgdl = sum(len(t) for t in docs_tokens) / max(1, num_docs)
    k1 = 1.5
    b = 0.75
    query_lower = query_clean.lower()

    scored: List[Tuple[float, int, Dict[str, Any]]] = []
    for idx, (entry, toks) in enumerate(zip(filtered, docs_tokens, strict=True)):
        tf_counts = Counter(toks)
        doc_len = max(1, len(toks))
        bm25_score = 0.0
        for qt in query_tokens:
            tf = tf_counts.get(qt, 0)
            if tf <= 0:
                continue
            df = doc_freqs.get(qt, 0)
            idf = math.log(1.0 + (num_docs - df + 0.5) / (df + 0.5))
            denom = tf + k1 * (1.0 - b + b * (doc_len / max(1.0, avgdl)))
            bm25_score += idf * ((tf * (k1 + 1.0)) / denom)
        lesson_lower = str(entry.get("lesson") or "").lower()
        if query_lower in lesson_lower:
            bm25_score += 0.5
        if bm25_score > 0.0:
            scored.append((round(bm25_score, 4), idx, entry))

    scored.sort(key=lambda item: (-item[0], -item[1]))
    ranked = [{**copy.deepcopy(entry), "score": sc} for sc, _, entry in scored[:limit_val]]
    return {
        "ok": True,
        "query": query_clean,
        "domain": domain_clean,
        "count": len(ranked),
        "total_lessons": len(all_lessons),
        "library_path": str(library_path),
        "results": ranked,
        "lessons": ranked,
    }


def reflect_and_update_library(
    *,
    task: str = "",
    run_id: str = "",
    adopted_harness: str = "",
    lessons: Optional[Sequence[Any]] = None,
    evidence: str = "",
    domain: str = "",
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Distill evidence-backed lessons and atomically persist them into the Improvement Library."""
    if lessons is None:
        raw_items: List[Any] = []
    elif isinstance(lessons, str):
        raw_items = [lessons]
    else:
        raw_items = list(lessons)

    parsed_items: List[Dict[str, Any]] = []
    for item in raw_items:
        if isinstance(item, dict):
            text = str(item.get("lesson") or item.get("text") or "").strip()
            if not text:
                continue
            parsed_items.append(
                {
                    "lesson": text,
                    "evidence": str(item.get("evidence") or evidence or "").strip(),
                    "domain": str(item.get("domain") or domain or "").strip(),
                    "components": item.get("components"),
                }
            )
        else:
            text = str(item or "").strip()
            if not text:
                continue
            parsed_items.append(
                {
                    "lesson": text,
                    "evidence": str(evidence or "").strip(),
                    "domain": str(domain or "").strip(),
                    "components": None,
                }
            )

    if not parsed_items:
        raise ValueError("At least one non-empty lesson is required for reflect_and_update_library.")

    task_clean = str(task or "").strip()
    run_id_clean = str(run_id or "").strip()
    adopted_clean = str(adopted_harness or "").strip()
    evidence_clean = str(evidence or "").strip()
    domain_clean = str(domain or "").strip()

    warnings = _detect_goodhart_warnings(
        [task_clean, evidence_clean, *[p["lesson"] for p in parsed_items], *[p["evidence"] for p in parsed_items]]
    )

    library_path = _resolve_harness2_root(omni_home) / "library" / "improvement_library.json"
    if library_path.is_file():
        existing_data = _read_json_file(library_path)
        _raw_existing_lessons = existing_data.get("lessons")
        existing_lessons: List[Any] = _raw_existing_lessons if isinstance(_raw_existing_lessons, list) else []
    else:
        existing_lessons = []

    seen_normalized = set()
    for entry in existing_lessons:
        if isinstance(entry, dict):
            norm = str(entry.get("normalized") or "").strip()
            if not norm:
                norm = re.sub(r"\s+", " ", str(entry.get("lesson") or "").strip().lower())
            if norm:
                seen_normalized.add(norm)

    now = _utc_now_iso()
    added_entries: List[Dict[str, Any]] = []
    duplicate_count = 0

    for item in parsed_items:
        norm = re.sub(r"\s+", " ", item["lesson"].lower())
        if norm in seen_normalized:
            duplicate_count += 1
            continue
        seen_normalized.add(norm)
        raw_comps = item.get("components")
        if isinstance(raw_comps, (list, tuple)) and raw_comps:
            comps = [str(c).strip() for c in raw_comps if str(c).strip() in HARNESS_COMPONENTS]
        else:
            comps = []
        if not comps:
            comps = _infer_touched_components(
                " ".join([item["lesson"], task_clean, item["evidence"], item["domain"]]),
                include_defaults=True,
            )
        entry = {
            "id": f"les-{_sha256_text(norm)[:12]}",
            "lesson": item["lesson"],
            "normalized": norm,
            "task": task_clean,
            "run_id": run_id_clean,
            "adopted_harness": adopted_clean,
            "evidence": item["evidence"] or evidence_clean,
            "domain": item["domain"] or domain_clean,
            "components": comps,
            "created_at": now,
        }
        existing_lessons.append(entry)
        added_entries.append(entry)

    payload = {
        "schema_version": 1,
        "updated_at": now,
        "total_lessons": len(existing_lessons),
        "lessons": existing_lessons,
    }
    _atomic_write_json(library_path, payload)

    return {
        "ok": True,
        "added_count": len(added_entries),
        "duplicate_count": duplicate_count,
        "total_lessons": len(existing_lessons),
        "library_path": str(library_path),
        "warnings": warnings,
        "added_lessons": added_entries,
    }


def _score_candidate_without_ground_truth(
    candidate: Dict[str, Any],
    *,
    current_components: Dict[str, Dict[str, Any]],
    task_tokens: set[str],
    probe_lookup: Dict[str, Dict[str, Any]],
    prior_lessons_text: str,
) -> Tuple[float, str]:
    """Compute a deterministic contrastive signal using probe observations or structural coverage."""
    cid = candidate["candidate_id"]
    comp = candidate["component"]
    rule = candidate["proposed_rule"]

    obs = probe_lookup.get(cid) or probe_lookup.get(comp)
    if obs is not None:
        raw_signal = obs.get("score", obs.get("delta", obs.get("signal", 0.75)))
        if isinstance(raw_signal, (int, float)):
            score = float(raw_signal)
        elif str(raw_signal).strip().lower() in ("pass", "improved", "positive", "strong", "gain"):
            score = 0.90
        elif str(raw_signal).strip().lower() in ("fail", "regressed", "negative", "reject"):
            score = -0.25
        else:
            score = 0.60
        note = str(obs.get("notes") or obs.get("outcome") or f"Observed probe signal ({raw_signal})").strip()
        return round(score, 4), note

    existing_rules = [r.lower() for r in current_components.get(comp, {}).get("rules", [])]
    norm_rule = re.sub(r"\s+", " ", rule.strip().lower())
    if any(norm_rule == re.sub(r"\s+", " ", er) for er in existing_rules):
        return 0.10, "Duplicate of an existing harness rule; low marginal lift."

    rule_tokens = set(_tokenize_for_bm25(rule))
    overlap = len(rule_tokens & task_tokens) / max(1, min(len(task_tokens), 8))
    coverage_bonus = 0.25 if len(existing_rules) <= 2 else 0.12
    lesson_bonus = 0.15 if prior_lessons_text and (rule_tokens & set(_tokenize_for_bm25(prior_lessons_text))) else 0.0
    goodhart_penalty = 0.35 if _detect_goodhart_warnings([rule]) else 0.0
    track_base = 0.52 if candidate["track"] == "domain" else 0.48

    score = track_base + 0.30 * overlap + coverage_bonus + lesson_bonus - goodhart_penalty
    note = (
        f"Contrastive heuristic: track={candidate['track']}, overlap={overlap:.2f}, "
        f"coverage_bonus={coverage_bonus:.2f}, lesson_bonus={lesson_bonus:.2f}, penalty={goodhart_penalty:.2f}"
    )
    return round(score, 4), note


def _build_probe_lookup(probe_observations: Optional[Sequence[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    lookup: Dict[str, Dict[str, Any]] = {}
    if not probe_observations:
        return lookup
    for item in probe_observations:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("candidate_id") or "").strip()
        comp = str(item.get("component") or "").strip()
        if cid:
            lookup[cid] = item
        elif comp and comp in HARNESS_COMPONENTS:
            lookup[comp] = item
    return lookup


def _generate_contrastive_candidates(
    *,
    task: str,
    domain: str,
    count_per_track: int,
    step_index: int,
    touched_components: List[str],
    prior_lessons: List[Dict[str, Any]],
    user_edits: List[Dict[str, Any]],
    existing_rules_by_comp: Dict[str, set[str]],
) -> List[Dict[str, Any]]:
    """Build ``count_per_track`` invariant + ``count_per_track`` domain candidates (``2 * count_per_track`` total)."""
    candidates: List[Dict[str, Any]] = []
    domain_label = domain or "general engineering"
    task_snippet = task if len(task) <= 120 else task[:117] + "..."

    user_inv = [e for e in user_edits if str(e.get("track") or e.get("kind") or "").lower() == "invariant"]
    user_dom = [e for e in user_edits if str(e.get("track") or e.get("kind") or "").lower() != "invariant"]

    # Invariant (general) candidates
    for i in range(count_per_track):
        cid = f"s{step_index}-inv-{i + 1}"
        if i < len(user_inv):
            edit = user_inv[i]
            comp = str(edit.get("component") or "guardrails").strip()
            if comp not in HARNESS_COMPONENTS:
                raise ValueError(f"Unknown component '{comp}' in candidate_edits.")
            rule = str(edit.get("proposed_rule") or edit.get("rule") or edit.get("proposal") or "").strip()
            if not rule:
                raise ValueError("candidate_edits entries must include a non-empty 'proposed_rule' or 'rule'.")
            rationale = str(edit.get("rationale") or "Caller-supplied invariant refinement.").strip()
        else:
            bank_item = _INVARIANT_CANDIDATE_BANK[(step_index - 1 + i) % len(_INVARIANT_CANDIDATE_BANK)]
            comp = bank_item["component"]
            rule = bank_item["proposed_rule"]
            rationale = bank_item["rationale"]
            if re.sub(r"\s+", " ", rule.lower()) in existing_rules_by_comp.get(comp, set()):
                rule = f"[Step {step_index}] {rule}"
        candidates.append(
            {
                "candidate_id": cid,
                "track": "invariant",
                "component": comp,
                "proposed_rule": rule,
                "rationale": rationale,
            }
        )

    # Domain-specific candidates
    domain_components = touched_components or list(HARNESS_COMPONENTS)
    for i in range(count_per_track):
        cid = f"s{step_index}-dom-{i + 1}"
        if i < len(user_dom):
            edit = user_dom[i]
            comp = str(edit.get("component") or domain_components[i % len(domain_components)]).strip()
            if comp not in HARNESS_COMPONENTS:
                raise ValueError(f"Unknown component '{comp}' in candidate_edits.")
            rule = str(edit.get("proposed_rule") or edit.get("rule") or edit.get("proposal") or "").strip()
            if not rule:
                raise ValueError("candidate_edits entries must include a non-empty 'proposed_rule' or 'rule'.")
            rationale = str(edit.get("rationale") or f"Caller-supplied domain refinement for {domain_label}.").strip()
        else:
            comp = domain_components[(step_index - 1 + i) % len(domain_components)]
            if i < len(prior_lessons):
                lesson_text = str(prior_lessons[i].get("lesson") or "").strip()
                rule = (
                    f"Apply prior {domain_label} lesson to {comp}: {lesson_text} "
                    f"(contextualized for task: {task_snippet})."
                )
                rationale = f"Transfers verified Improvement Library lesson ({prior_lessons[i].get('id', 'prior')}) to current task."
            else:
                focus_angle = (
                    "contract-and-edge-case checks"
                    if (step_index + i) % 2 == 1
                    else "verification-and-observability checks"
                )
                rule = (
                    f"Specialize {comp} for {domain_label} with {focus_angle} "
                    f"targeting: {task_snippet}"
                )
                rationale = f"Domain-specialized adaptation for {domain_label} on component '{comp}'."
        candidates.append(
            {
                "candidate_id": cid,
                "track": "domain",
                "component": comp,
                "proposed_rule": rule,
                "rationale": rationale,
            }
        )

    return candidates


def propose_probe_compose(
    *,
    task: str,
    base_harness: str = "default",
    mode: str = "parallel",
    k: int = 2,
    candidate_edits: Optional[Sequence[Dict[str, Any]]] = None,
    probe_observations: Optional[Sequence[Dict[str, Any]]] = None,
    domain: str = "",
    omni_home: Optional[Union[str, Path]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Execute Harness^2 task-level Propose -> Probe -> Compose refinement without ground truth."""
    task_clean = str(task or "").strip()
    if not task_clean:
        raise ValueError("task must be a non-empty string.")

    harness_slug = _validate_harness_name(base_harness)
    mode_clean = str(mode or "parallel").strip().lower()
    if mode_clean not in ("parallel", "sequential"):
        raise ValueError(f"Unsupported mode '{mode}'. Expected 'parallel' or 'sequential'.")

    if isinstance(k, bool):
        raise ValueError("k must be an integer between 1 and 8.")
    try:
        k_val = int(k)
    except (TypeError, ValueError) as exc:
        raise ValueError("k must be an integer between 1 and 8.") from exc
    if k_val < 1 or k_val > 8:
        raise ValueError(f"k must satisfy 1 <= k <= 8; got {k_val}.")

    domain_clean = str(domain or "").strip()
    harnesses_dir = _resolve_harness2_root(omni_home) / "harnesses"
    snap_path = harnesses_dir / f"{harness_slug}.json"

    if dry_run:
        if snap_path.is_file():
            loaded = _read_json_file(snap_path)
            base_snap = _build_snapshot_dict(
                harness_slug,
                version=int(loaded.get("version", 1)),
                components=loaded.get("components") if isinstance(loaded.get("components"), dict) else None,
                created_at=str(loaded.get("created_at") or _utc_now_iso()),
                updated_at=str(loaded.get("updated_at") or _utc_now_iso()),
            )
        else:
            base_snap = _build_snapshot_dict(harness_slug, version=1)
    else:
        init_res = init_harness_snapshot(harness_slug, omni_home=omni_home, overwrite=False)
        base_snap = copy.deepcopy(init_res["snapshot"])

    base_version = int(base_snap["version"])
    working_components: Dict[str, Dict[str, Any]] = copy.deepcopy(base_snap["components"])
    initial_rules_counts = {c: len(working_components[c]["rules"]) for c in HARNESS_COMPONENTS}

    lib_res = query_improvement_library(query=task_clean, domain=domain_clean, limit=5, omni_home=omni_home)
    prior_lessons_applied: List[Dict[str, Any]] = lib_res["results"]
    prior_lessons_text = " ".join(str(item.get("lesson") or "") for item in prior_lessons_applied)

    touched_components = _infer_touched_components(
        " ".join([task_clean, domain_clean, prior_lessons_text]),
        include_defaults=True,
    )
    task_tokens = set(_tokenize_for_bm25(" ".join([task_clean, domain_clean])))
    probe_lookup = _build_probe_lookup(probe_observations)
    user_edits = [dict(e) for e in (candidate_edits or []) if isinstance(e, dict)]

    all_candidates: List[Dict[str, Any]] = []
    steps: List[Dict[str, Any]] = []
    component_diffs: Dict[str, Dict[str, Any]] = {}

    def _apply_selected(selected_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        adopted_now: List[Dict[str, Any]] = []
        for cand in selected_list:
            comp = cand["component"]
            rule = cand["proposed_rule"]
            norm_rule = re.sub(r"\s+", " ", rule.strip().lower())
            existing_norms = {
                re.sub(r"\s+", " ", r.strip().lower()) for r in working_components[comp]["rules"]
            }
            if norm_rule in existing_norms:
                continue
            working_components[comp]["rules"].append(rule)
            working_components[comp]["revision"] = int(working_components[comp].get("revision", 1)) + 1
            diff_entry = component_diffs.setdefault(
                comp,
                {
                    "component": comp,
                    "before_rule_count": initial_rules_counts[comp],
                    "after_rule_count": initial_rules_counts[comp],
                    "added_rules": [],
                    "tracks": [],
                },
            )
            diff_entry["added_rules"].append(rule)
            diff_entry["after_rule_count"] = len(working_components[comp]["rules"])
            if cand["track"] not in diff_entry["tracks"]:
                diff_entry["tracks"].append(cand["track"])
            adopted_now.append(cand)
        return adopted_now

    if mode_clean == "parallel":
        existing_map = {
            c: {re.sub(r"\s+", " ", r.lower()) for r in working_components[c]["rules"]}
            for c in HARNESS_COMPONENTS
        }
        cands = _generate_contrastive_candidates(
            task=task_clean,
            domain=domain_clean,
            count_per_track=k_val,
            step_index=1,
            touched_components=touched_components,
            prior_lessons=prior_lessons_applied,
            user_edits=user_edits,
            existing_rules_by_comp=existing_map,
        )
        for cand in cands:
            score, note = _score_candidate_without_ground_truth(
                cand,
                current_components=working_components,
                task_tokens=task_tokens,
                probe_lookup=probe_lookup,
                prior_lessons_text=prior_lessons_text,
            )
            cand["contrastive_score"] = score
            cand["probe_signal"] = note
            cand["selected"] = False

        inv_ranked = sorted(
            [c for c in cands if c["track"] == "invariant"],
            key=lambda c: -c["contrastive_score"],
        )
        dom_ranked = sorted(
            [c for c in cands if c["track"] == "domain"],
            key=lambda c: -c["contrastive_score"],
        )
        chosen: List[Dict[str, Any]] = []
        for pool in (inv_ranked, dom_ranked):
            for cand in pool:
                if cand["contrastive_score"] >= 0.45:
                    cand["selected"] = True
                    chosen.append(cand)
        if not chosen and cands:
            best = max(cands, key=lambda c: c["contrastive_score"])
            best["selected"] = True
            chosen.append(best)

        adopted = _apply_selected(chosen)
        all_candidates.extend(cands)
        steps.append(
            {
                "step": 1,
                "topology": "parallel",
                "candidates_evaluated": len(cands),
                "adopted_count": len(adopted),
                "adopted_candidate_ids": [c["candidate_id"] for c in adopted],
                "probe_summary": f"Evaluated {k_val} invariant + {k_val} domain contrastive candidates in parallel.",
            }
        )
    else:
        carried_evidence: List[str] = []
        for step_idx in range(1, k_val + 1):
            existing_map = {
                c: {re.sub(r"\s+", " ", r.lower()) for r in working_components[c]["rules"]}
                for c in HARNESS_COMPONENTS
            }
            step_user_edits = user_edits[(step_idx - 1) * 2 : step_idx * 2] if user_edits else []
            cands = _generate_contrastive_candidates(
                task=task_clean,
                domain=domain_clean,
                count_per_track=1,
                step_index=step_idx,
                touched_components=touched_components,
                prior_lessons=prior_lessons_applied[step_idx - 1 :],
                user_edits=step_user_edits,
                existing_rules_by_comp=existing_map,
            )
            for cand in cands:
                score, note = _score_candidate_without_ground_truth(
                    cand,
                    current_components=working_components,
                    task_tokens=task_tokens,
                    probe_lookup=probe_lookup,
                    prior_lessons_text=prior_lessons_text + " " + " ".join(carried_evidence),
                )
                cand["contrastive_score"] = score
                cand["probe_signal"] = note
                cand["selected"] = False

            selected_step = [c for c in cands if c["contrastive_score"] >= 0.45]
            if not selected_step and cands:
                selected_step = [max(cands, key=lambda c: c["contrastive_score"])]
            for cand in selected_step:
                cand["selected"] = True

            adopted = _apply_selected(selected_step)
            step_summary = (
                f"Step {step_idx}/{k_val}: adopted {len(adopted)}/{len(cands)} contrastive edits "
                f"({', '.join(c['component'] for c in adopted) or 'none'})."
            )
            carried_evidence.append(step_summary)
            all_candidates.extend(cands)
            steps.append(
                {
                    "step": step_idx,
                    "topology": "sequential",
                    "candidates_evaluated": len(cands),
                    "adopted_count": len(adopted),
                    "adopted_candidate_ids": [c["candidate_id"] for c in adopted],
                    "evidence_carried_forward": list(carried_evidence),
                    "probe_summary": step_summary,
                }
            )

    composed_version = base_version + 1
    composed_harness = _build_snapshot_dict(
        harness_slug,
        version=composed_version,
        components=working_components,
        created_at=base_snap["created_at"],
        updated_at=_utc_now_iso(),
    )

    goodhart_warnings = _detect_goodhart_warnings(
        [task_clean, domain_clean, *[c["proposed_rule"] for c in all_candidates]]
    )

    ts_compact = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"h2-{ts_compact}-{secrets.token_hex(4)}"
    run_path: Optional[str] = None

    result: Dict[str, Any] = {
        "ok": True,
        "run_id": run_id,
        "mode": mode_clean,
        "k": k_val,
        "base_harness": harness_slug,
        "base_version": base_version,
        "composed_version": composed_version,
        "candidates_count": len(all_candidates),
        "prior_lessons_applied": prior_lessons_applied,
        "component_diffs": component_diffs,
        "composed_harness": composed_harness,
        "steps": steps,
        "candidates": all_candidates,
        "goodhart_warnings": goodhart_warnings,
        "dry_run": bool(dry_run),
        "run_path": run_path,
    }

    if not dry_run:
        runs_dir = _resolve_harness2_root(omni_home) / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        run_file = (runs_dir / f"{run_id}.json").resolve()
        result["run_path"] = str(run_file)
        _atomic_write_json(run_file, result)
        _atomic_write_json(snap_path, composed_harness)

    return result


def format_structured_interchange(data: Any, fmt: str = "toon") -> str:
    """Render structured data into a compact LLM-native interchange format."""
    return interchange.render_interchange(data, fmt=fmt)


def extract_symbol_map(
    file_path: Union[str, Path],
    *,
    rel_to: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Extract canonical ``path :: symbol :: Lstart-Lend`` coordinates from a Python file."""
    return interchange.extract_python_symbol_map(file_path, rel_to=rel_to)


def _parse_json_arg(raw: Optional[str], arg_name: str) -> Any:
    if raw is None or not str(raw).strip():
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON passed to {arg_name}: {exc}") from exc


def _print_result(
    payload: Dict[str, Any],
    *,
    as_json: bool,
    output_format: Optional[str] = None,
) -> None:
    if output_format:
        print(interchange.render_interchange(payload, fmt=output_format))
        return
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    if "patterns" in payload and isinstance(payload["patterns"], list):
        print(f"Omni Prompt Patterns ({payload['count']}):")
        for pat in payload["patterns"]:
            print(f"  - {pat['id']} [{pat['category']}]: {pat['title']}")
        return
    if "pattern" in payload and isinstance(payload["pattern"], dict):
        pat = payload["pattern"]
        print(f"{pat['id']} — {pat['title']} [{pat['category']}]")
        print(f"When to use: {pat['when_to_use']}\n")
        print(pat["template"])
        return
    if "rewritten_prompt" in payload:
        print(payload["expert_gap_prompt"])
        print("\n" + "=" * 60 + "\n")
        print(payload["rewritten_prompt"])
        return
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point for ``omni-prompt``."""
    configure_utf8_stdio()

    sub_shared = argparse.ArgumentParser(add_help=False)
    sub_shared.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        dest="as_json",
        help="Emit machine-readable JSON output.",
    )
    sub_shared.add_argument(
        "--format",
        choices=list(interchange.INTERCHANGE_FORMATS),
        default=argparse.SUPPRESS,
        dest="output_format",
        help="Emit output in structured interchange format (json, yaml, markdown, toon, symbols).",
    )
    sub_shared.add_argument(
        "--omni-home",
        default=argparse.SUPPRESS,
        dest="omni_home",
        help="Override OMNI_HOME state directory.",
    )

    parser = argparse.ArgumentParser(
        prog="omni-prompt",
        description="Omni Recursive Harness^2 & Expert Prompt Synthesizer CLI.",
    )
    parser.add_argument("--json", action="store_true", default=False, dest="as_json", help="Emit machine-readable JSON output.")
    parser.add_argument(
        "--format",
        choices=list(interchange.INTERCHANGE_FORMATS),
        default=None,
        dest="output_format",
        help="Emit output in structured interchange format (json, yaml, markdown, toon, symbols).",
    )
    parser.add_argument("--omni-home", default=None, dest="omni_home", help="Override OMNI_HOME state directory.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pat = sub.add_parser("patterns", parents=[sub_shared], help="List or inspect bundled prompt patterns.")
    p_pat.add_argument("--category", default=None, help="Filter patterns by category.")
    p_pat.add_argument("--id", default=None, dest="pattern_id", help="Fetch a single pattern by ID.")

    p_exp = sub.add_parser("expert-rewrite", parents=[sub_shared], help="Run top-professional gap audit & request rewriter.")
    p_exp.add_argument("request", nargs="?", default="", help="Original user task request.")
    p_exp.add_argument("--request", dest="request_opt", default=None, help="Original user task request (flag form).")
    p_exp.add_argument("--role", default="principal systems engineer", help="Target top-professional role.")
    p_exp.add_argument("--domain", default="software engineering", help="Target domain.")
    p_exp.add_argument("--constraint", action="append", default=[], dest="constraints", help="Hard constraint (repeatable).")
    p_exp.add_argument("--no-gap-questions", action="store_true", dest="no_gap_questions")
    p_exp.add_argument("--no-anti-goodhart", action="store_true", dest="no_anti_goodhart")

    p_init = sub.add_parser("harness-init", parents=[sub_shared], help="Initialize or load an 8-component harness snapshot.")
    p_init.add_argument("--name", default="default", help="Harness snapshot slug.")
    p_init.add_argument("--components-json", default=None, dest="components_json", help="Optional JSON object of component overrides.")
    p_init.add_argument("--overwrite", action="store_true", help="Overwrite existing snapshot if present.")

    p_rec = sub.add_parser("recurse", parents=[sub_shared], help="Run Harness^2 Propose -> Probe -> Compose refinement.")
    p_rec.add_argument("--task", required=True, help="Task description driving refinement.")
    p_rec.add_argument("--base-harness", default="default", dest="base_harness", help="Base harness slug.")
    p_rec.add_argument("--mode", choices=["parallel", "sequential"], default="parallel", help="Refinement topology.")
    p_rec.add_argument("--k", type=int, default=2, help="Parallel width or sequential depth (1..8).")
    p_rec.add_argument("--domain", default="", help="Optional domain specialization label.")
    p_rec.add_argument("--candidate-edits-json", default=None, dest="candidate_edits_json")
    p_rec.add_argument("--probe-observations-json", default=None, dest="probe_observations_json")
    p_rec.add_argument("--dry-run", action="store_true", dest="dry_run", help="Compute refinement without writing files.")

    p_ref = sub.add_parser("reflect", parents=[sub_shared], help="Record evidence-backed lessons in the Improvement Library.")
    p_ref.add_argument("--task", default="", help="Task context.")
    p_ref.add_argument("--run-id", default="", dest="run_id", help="Associated Harness^2 run ID.")
    p_ref.add_argument("--adopted-harness", default="", dest="adopted_harness", help="Adopted harness slug/version.")
    p_ref.add_argument("--lesson", action="append", default=[], dest="lessons", help="Evidence-backed lesson (repeatable).")
    p_ref.add_argument("--evidence", default="", help="Concrete observed evidence.")
    p_ref.add_argument("--domain", default="", help="Optional domain label.")

    p_lib = sub.add_parser("library", parents=[sub_shared], help="Query persisted Improvement Library lessons.")
    p_lib.add_argument("--query", default="", help="Search query for BM25 ranking.")
    p_lib.add_argument("--domain", default="", help="Optional domain filter.")
    p_lib.add_argument("--limit", type=int, default=10, help="Maximum lessons to return.")

    p_val = sub.add_parser("validate-channel", parents=[sub_shared], help="Validate a channel/model identifier pair.")
    p_val.add_argument("--channel", required=True, help=f"Channel ({', '.join(SUPPORTED_CHANNELS)}).")
    p_val.add_argument("--model", required=True, help="Model identifier to validate.")

    p_ver = sub.add_parser(
        "verify-constraints",
        parents=[sub_shared],
        help="Deterministically verify structural, lexical, JSON, and secret-hygiene constraints.",
    )
    src_grp = p_ver.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--text", default=None, help="Raw text to verify.")
    src_grp.add_argument("--file", default=None, dest="file_path", help="Path to UTF-8 text file to verify.")
    p_ver.add_argument("--max-words", type=int, default=None, dest="max_words")
    p_ver.add_argument("--min-words", type=int, default=None, dest="min_words")
    p_ver.add_argument("--required-section", action="extend", nargs="+", default=[], dest="required_sections")
    p_ver.add_argument("--required-keyword", action="extend", nargs="+", default=[], dest="required_keywords")
    p_ver.add_argument("--forbidden-keyword", action="extend", nargs="+", default=[], dest="forbidden_keywords")
    p_ver.add_argument("--must-be-json", action="store_true", dest="must_be_json")
    p_ver.add_argument("--max-bullets", type=int, default=None, dest="max_bullets")
    p_ver.add_argument("--require-code-block", action="store_true", dest="require_code_block")
    p_ver.add_argument("--allow-secrets", action="store_true", dest="allow_secrets")

    args = parser.parse_args(argv)
    as_json = bool(getattr(args, "as_json", False))
    output_format = getattr(args, "output_format", None)
    omni_home = getattr(args, "omni_home", None)

    try:
        if args.command == "patterns":
            if args.pattern_id:
                res = get_prompt_pattern(args.pattern_id)
            else:
                res = list_prompt_patterns(category=args.category)
        elif args.command == "expert-rewrite":
            req_text = args.request_opt if args.request_opt is not None else args.request
            res = rewrite_as_top_expert(
                req_text,
                role=args.role,
                domain=args.domain,
                constraints=args.constraints,
                include_gap_questions=not args.no_gap_questions,
                anti_goodhart=not args.no_anti_goodhart,
            )
        elif args.command == "harness-init":
            comps = _parse_json_arg(args.components_json, "--components-json")
            res = init_harness_snapshot(
                name=args.name,
                components=comps,
                omni_home=omni_home,
                overwrite=bool(args.overwrite),
            )
        elif args.command == "recurse":
            cand_edits = _parse_json_arg(args.candidate_edits_json, "--candidate-edits-json")
            probe_obs = _parse_json_arg(args.probe_observations_json, "--probe-observations-json")
            res = propose_probe_compose(
                task=args.task,
                base_harness=args.base_harness,
                mode=args.mode,
                k=args.k,
                candidate_edits=cand_edits,
                probe_observations=probe_obs,
                domain=args.domain,
                omni_home=omni_home,
                dry_run=bool(args.dry_run),
            )
        elif args.command == "reflect":
            res = reflect_and_update_library(
                task=args.task,
                run_id=args.run_id,
                adopted_harness=args.adopted_harness,
                lessons=args.lessons,
                evidence=args.evidence,
                domain=args.domain,
                omni_home=omni_home,
            )
        elif args.command == "library":
            res = query_improvement_library(
                query=args.query,
                domain=args.domain,
                limit=args.limit,
                omni_home=omni_home,
            )
        elif args.command == "validate-channel":
            res = validate_channel_model(args.channel, args.model)
        elif args.command == "verify-constraints":
            if args.file_path is not None:
                target_file = Path(args.file_path).expanduser()
                if not target_file.is_file():
                    raise FileNotFoundError(f"File not found: {target_file}")
                content = target_file.read_text(encoding="utf-8", errors="replace")
            else:
                content = args.text if args.text is not None else ""
            res = verify_instruction_constraints(
                content,
                max_words=args.max_words,
                min_words=args.min_words,
                required_sections=args.required_sections or None,
                required_keywords=args.required_keywords or None,
                forbidden_keywords=args.forbidden_keywords or None,
                must_be_json=bool(args.must_be_json),
                max_bullets=args.max_bullets,
                require_code_block=bool(args.require_code_block),
                no_secrets=not bool(args.allow_secrets),
            )
        else:
            raise ValueError(f"Unknown command '{args.command}'")
    except (ValueError, KeyError, FileNotFoundError) as exc:
        err_payload = {"ok": False, "error": str(exc)}
        if output_format:
            print(interchange.render_interchange(err_payload, fmt=output_format))
        elif as_json:
            print(json.dumps(err_payload, indent=2, ensure_ascii=False))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1

    _print_result(res, as_json=as_json, output_format=output_format)
    return 0


__all__ = [
    "HARNESS_COMPONENTS",
    "SUPPORTED_CHANNELS",
    "GOODHART_PROXY_TERMS",
    "OMNI_PROMPT_PATTERNS",
    "list_prompt_patterns",
    "get_prompt_pattern",
    "rewrite_as_top_expert",
    "verify_instruction_constraints",
    "validate_channel_model",
    "init_harness_snapshot",
    "propose_probe_compose",
    "reflect_and_update_library",
    "query_improvement_library",
    "format_structured_interchange",
    "extract_symbol_map",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
