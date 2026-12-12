---
name: omni-ai-ml
description: Design and evaluate LLM applications with multi-provider routing, context-guard trimming, retrieval-augmented generation (RAG), automated evals, and prompt budgets.
category: engineering
license: MIT
---

# Omni AI & ML Engineering

Build reliable, cost-aware LLM workflows using structured routing, deterministic context management, grounded retrieval, and measurable evaluation suites.

## Multi-Provider Routing & Budgets

- Use `omni-collab providers --json` to manage and route across OpenAI, Gemini, Anthropic, OpenRouter, DeepSeek, Groq, xAI, Ollama, and custom local gateways cleanly via environment variables or `$OMNI_HOME/.env`.
- Match model tier and reasoning effort to task complexity—use fast, lightweight models for classification, extraction, and summarization, and reserve heavier reasoning models for complex synthesis.
- Track prompt and completion usage with `omni-tokens stats --json` to spot runaway tool payloads early.

## Context Guard & Retrieval (RAG)

1. **Tool-Pair-Safe Trimming**: Apply `OmniContextGuard` or structured compaction so sliding-window truncation never orphans a tool call from its tool result.
2. **Hybrid Retrieval**: Combine lexical scoring (BM25) with semantic embeddings when indexing documentation or codebases, and include explicit source citations and chunk metadata.
3. **Structured Outputs**: Validate model outputs against strict JSON schemas with deterministic retry/fallback handling rather than brittle regex scraping.

## Evaluation Discipline

- Maintain a versioned golden evaluation set covering happy paths, edge cases, adversarial prompts, and refusal boundaries.
- Measure latency, cost, schema validity, and task accuracy before and after any prompt or model change.
- Never leak credentials, PII, or private training corpora into public evaluation logs or fixtures.
