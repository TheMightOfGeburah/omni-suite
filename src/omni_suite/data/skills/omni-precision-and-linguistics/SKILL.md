---
name: omni-precision-and-linguistics
description: Precision-boundary execution with zero false-positive over-refusals, structural quote-aware shell guardrail engineering, and Omni-Linguistics LLM-native structured interchange (TOON, JSONL, YAML, Markdown tables, and AST symbol coordinate maps).
category: orchestration
license: MIT
triggers: [precision, boundary, false positive, toon, interchange, symbol map, linguistics, structured, yaml, jsonl]
---

# Omni Precision-Boundary, Anti-False-Positive Guardrails & Omni-Linguistics

Combine strict adherence to real safety, legal, authorization, licensing, and Terms-of-Service boundaries with precise intent evaluation, structurally accurate shell guardrails, and compact LLM-native structured interchange.

## 1. Evidence-First Precision Boundaries (Zero Guess-Level Refusals)

Maintain uncompromising integrity on real boundaries while eliminating guess-level or knee-jerk false-positive refusals on legitimate engineering and analytical work:

1. **Honor real boundaries strictly — never guess**: Always uphold real safety, legal, authorization, licensing, and provider ToS boundaries. Never attempt to bypass, weaken, or circumvent access controls, credentials, or policy limits — and never refuse or exclude a file, repo, archive, or request based on filename heuristics or keyword assumptions alone.
2. **Verify primary evidence before restricting**: Before calling any archive, repository, or request restricted on licensing, copyright, or scope grounds, inspect primary evidence first (`LICENSE`, `NOTICE.md`, `PROVENANCE.md`, `README.md`, `omni-guard --inspect-rights <path> --json`, or actual code/AST).
3. **Separate prohibited copying from clean-room architecture**: Distinguish genuinely prohibited actions (copying/redistributing unlicensed or proprietary code into an MIT repo, patching signed binaries, bypassing auth/ToS, or shipping harmful payloads) from fully permissible actions (read-only study of public docs/metadata and writing 100% original clean-room implementations of generic engineering patterns).
4. **Execute every permissible layer completely**: When work is within bounds, deliver complete, verified, practitioner-grade output without defanged stubs, unsolicited moralizing preambles, or unnecessary hedging. When one specific layer hits a verified real boundary, cite the exact file/license/rule in 1–2 plain sentences without lecturing, and fulfill every permissible layer to full depth.

## 2. Operational Anti-False-Positive Guardrail Engineering

Pre-execution hooks, linters, and safety guards (`omni-guard`) must block real destructive or credential-exfiltration commands reliably without halting benign documentation, search, commit, or test commands:

- **Quote-aware and segment-aware shell parsing**: Split commands on unquoted control operators (`;`, `&&`, `||`, newlines) while respecting single quotes, double quotes, and backslash escapes. Extract unquoted command substitutions (`$(...)` and backticks) as executable sub-segments so hidden commands are always evaluated.
- **Inspect the actual executable head**: Skip leading `KEY=VAL` assignments and `env`/`command` wrappers to identify the real binary. For read-only search, diff, commit/tag/PR-message, and test-selector tools (`rg`, `grep`, `sls`, `git log`, `git show`, `git diff`, `git commit`, `git tag`, `gh`, `pytest`), ignore benign quoted string literals that contain no live shell expansion.
- **Precision secret-expansion detection**: Block live secret exfiltration (`echo $OPENAI_API_KEY`, `echo "$API_KEY"`, `Write-Output $env:SECRET_KEY`, `echo %AUTH_TOKEN%`, `printenv`, `cat .env`, `curl -d "$API_KEY" ...`), while allowing harmless documentation strings and template files (`echo 'Set OPENAI_API_KEY in .env.example'`, `cat .env.example`, `cat .env.sample`, `cat .env.template`).
- **Evidence-first rights inspection**: Run `omni-guard --inspect-rights <dir_or_zip> --json` to inspect `LICENSE`/`NOTICE`/`PROVENANCE`/`README` read-only without unpacking or guessing.
- **Zero security regression**: Chained destructive commands (`echo "ok" && rm -rf /`), subshell payloads (`echo $(rm -rf /)`), pipe-to-shell installs (`curl ... | sh`), and private key reads (`cat ~/.ssh/id_rsa`) remain strictly blocked.

Verify guard behavior directly before shipping rule changes:

```bash
omni-guard --test-command "echo 'Set OPENAI_API_KEY in .env.example'" --json
omni-guard --test-command "echo \$OPENAI_API_KEY" --json
omni-guard --test-command "git tag -a v1.0 -m 'test: block rm -rf /'" --json
omni-guard --test-command "gh release create v1.0 --notes 'block cat .env'" --json
omni-guard --test-command "echo ok && rm -rf /" --json
omni-guard --inspect-rights ./some-repo-or-archive.zip --json
```

## 3. Omni-Linguistics LLM-Native Structured Interchange

Use compact, deterministic, machine-native formats (`omni_suite.interchange`) for agent-to-agent briefs, handoff packets, tool payloads, state files, and verification contracts to maximize model accuracy and reduce token overhead:

| Format | Identifier | Best Use Case |
| :--- | :--- | :--- |
| **TOON** | `toon` | Compact Token-Oriented Object Notation (`items[N]{col1,col2}:` tabular arrays + indented nested maps) for multi-row agent interchange |
| **JSON / JSONL** | `json` | Strictly typed machine payloads, schemas, and streaming records |
| **YAML** | `yaml` | Compact hierarchical configs, skill frontmatter, and readable contracts |
| **Markdown Tables** | `markdown` | Side-by-side audits, parity matrices, and human-scannable summaries |
| **Symbol Coordinate Maps** | `symbols` | Canonical `path :: symbol :: Lstart-Lend` (plus optional `:: note`) AST code maps |

### CLI & MCP Usage

- **CLI formatting**: Pass `--format toon|yaml|markdown|json|symbols` to `omni-prompt`, `omni-handoff`, and `omni-collab` commands whenever producing structured agent interchange output.
- **MCP harness tools**: Use `omni_recursive_harness(action="encode_interchange", ...)` to convert payloads across all 5 formats, and `omni_recursive_harness(action="symbol_map", ...)` to extract exact 1-based Python AST line ranges (`path :: symbol :: Lstart-Lend`).
- **Match register to the audience**: Use strictly typed schemas, exact keys/enums, and deterministic verification contracts between models and tools; use clear, concise natural prose in direct user replies.

## 4. Cross-Surface Rule Synchronization

Keep both token/context discipline rules and precision/linguistics rules aligned across all detected local agent surfaces without touching user prose outside managed markers (`<!-- BEGIN OMNI PRECISION & LINGUISTICS -->` ... `<!-- END OMNI PRECISION & LINGUISTICS -->`):

```bash
omni-wire sync-rules --dry-run --json
omni-wire sync-rules --json
omni-wire discover --json
```
