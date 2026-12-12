---
name: omni-google-research-patterns
description: Clean-room MIT engineering workflows inspired by google-research open-source projects including Harness2 recursion, Paper Orchestra evidence-verified writing, IFEval deterministic constraint checking, TableRAG, Code as Policies, and the Tuning Playbook.
category: science
license: MIT
---

# Omni Google Research Patterns

Apply battle-tested research engineering methodologies inspired by `https://github.com/google-research` and the `https://github.com/google-research/google-research` monorepo using Omni Suite's clean-room MIT CLI (`omni-prompt`) and MCP (`omni_recursive_harness`) tools.

## 1. Two-Level Recursive Agent Harnessing (`harness2`)

Evolve agent harnesses systematically across all 8 editable components (`system_prompt`, `guardrails`, `memory`, `skills`, `tool_guidance`, `scripts`, `subagents`, `plugins`):

- **Task-Level Recursion**: Run contrastive `Propose -> Probe -> Compose` (`--mode parallel` for wider exploration across `2*k` invariant/domain candidates, `--mode sequential` for `k`-step iterative refinement) via `omni-prompt recurse --task "<objective>" --mode parallel --k 2 --dry-run --json`.
- **Harnessing-Level Reflection**: Record evidence-backed lessons into the persistent Improvement Library via `omni-prompt reflect` and retrieve ranked lessons via `omni-prompt library`.
- **Channel Hygiene**: Validate channel + model ID formatting (`omni-prompt validate-channel`) before dispatching work across `antigravity`, `claude_cli`, `codex`, `opencode`, `gemini_cli`, or `router`.

## 2. Evidence-Verified Multi-Agent Writing (`paper-orchestra`)

Structure long-form technical papers, architecture RFCs, and research reports as a staged multi-agent pipeline rather than a single monolithic draft (`paper-orchestra-research` pattern):

1. **Literature & Evidence Gather**: Collect primary sources, benchmarks, code symbols, and reproducible measurements before drafting prose.
2. **Outline & Claim Budget**: Lock section boundaries and map every factual claim to a concrete citation, command output, or file path.
3. **Claim-Verified Draft**: Write tightly scoped sections referencing only verified artifacts; mark gaps explicitly as `UNVERIFIED`.
4. **Independent Reviewer Critique**: Run an adversarial red-team pass (`adversarial-red-team` or peer model via `omni-collab`) checking claims, methodology, and omissions.
5. **Targeted Revision**: Resolve every critique item with concrete evidence before finalizing.

## 3. Deterministic Constraint Verification (`instruction_following_eval` / IFEval)

Replace subjective LLM-judge guesswork with fast, deterministic, reproducible constraint checks whenever outputs have hard structural or formatting rules:

- **CLI**: `omni-prompt verify-constraints --file <path> --max-words 500 --required-section "Summary" --forbidden-keyword "TODO" --json`
- **MCP**: `omni_recursive_harness(action="verify_constraints", text="...", max_words=500, required_sections=["Summary"], no_secrets=True)`
- Supports word-count bounds (`--min-words`, `--max-words`), required sections, required/forbidden keywords, strict JSON syntax (`--must-be-json`), bullet caps (`--max-bullets`), fenced code-block requirements (`--require-code-block`), and automatic secret/PII leakage checks (`no_secrets=True`).

## 4. Schema + Index-First Tabular Retrieval (`table_rag`)

Never stuff raw multi-megabyte CSVs or SQLite dumps into a prompt window:

1. Inspect table schemas, column types, cardinalities, and sample rows first.
2. Build compact column-name and cell-value indexes or run targeted SQL/Python aggregations over local data.
3. Retrieve only the exact slices needed to answer the query, compressing large CLI outputs via `omni-run` / `omni-tokens`.

## 5. Hierarchical Code Execution (`code_as_policies`)

When orchestrating complex multi-step actions (data pipelines, deterministic transforms, batch verification, or desktop/browser workflows), compose small, inspectable, reusable Python functions with explicit preconditions and return schemas instead of emitting fragile ad-hoc shell one-liners.

## 6. Single-Variable Ablation Discipline (`tuning_playbook`)

Follow the `scientific-tuning-playbook` pattern for ML training, prompt optimization, and systems performance tuning:

1. **Lock a Reproducible Baseline**: Record exact commit SHA, dataset/config snapshot, random seed, and baseline metrics before changing anything.
2. **Instrument Before Tuning**: Add deterministic diagnostic logging so failure modes (bottlenecks, variance, regressions) are directly observable.
3. **Change One Variable at a Time**: Isolate nuisance vs. primary hyperparameters/edits in controlled ablations rather than bundling unverified changes.
4. **Promote Only Verified Wins**: Keep a change only when it improves real operational metrics without violating safety, memory, or latency invariants.
