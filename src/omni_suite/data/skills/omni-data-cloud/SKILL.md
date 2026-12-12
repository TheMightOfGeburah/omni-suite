---
name: omni-data-cloud
description: Build reproducible data pipelines and cloud deployments across SQL/SQLite, Docker, Cloudflare, GCP, and AWS with strict cost, schema, and secret hygiene.
category: engineering
license: MIT
---

# Omni Data & Cloud Engineering

Design deterministic data transformations and cloud infrastructure that are easy to test locally, audit in version control, and operate safely at scale.

## Reproducible Data Pipelines

1. **Schema Validation**: Enforce explicit column names, types, nullability, and primary keys at ingestion boundaries before downstream transformations run.
2. **Idempotent Transforms**: Design SQL/SQLite and batch ETL jobs so re-running a partition produces identical rows without duplicates.
3. **Local-First Verification**: Prototype and unit-test queries against representative local SQLite or containerized databases (`mcp-server-sqlite`) before targeting cloud warehouses.

## Cloud Infrastructure (Cloudflare / GCP / AWS / Docker)

- **Infrastructure as Code**: Track workers, services, buckets, IAM roles, and container specs in version-controlled manifests with dry-run/plan diffs before applying.
- **Least-Privilege IAM**: Grant scoped read/write permissions per service account or API token; avoid wildcard admin roles and never commit credentials to git.
- **Edge & Container Efficiency**: Keep container images slim with multi-stage builds, configure health checks, and set explicit memory/timeout limits on serverless functions and workers.

## Observability & Cost Guardrails

- Emit structured JSON logs with correlation IDs and redact PII or bearer tokens before logging.
- Set explicit query byte caps, billing alerts, and retention policies on logs and object storage buckets.
