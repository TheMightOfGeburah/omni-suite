---
name: omni-science-bio
description: Execute reproducible scientific and bioinformatics workflows covering literature synthesis, sequence and molecular structure analysis, and rigorous statistical reporting.
category: science
license: MIT
---

# Omni Science & Bioinformatics

Conduct transparent, reproducible scientific computing and literature analysis with explicit provenance, verified statistical assumptions, and clear uncertainty reporting.

## Reproducible Compute & Data Provenance

1. **Deterministic Pipelines**: Pin software/library versions, record random seeds, keep raw datasets immutable, and express multi-step analyses in versioned scripts rather than untracked manual edits.
2. **Standard Formats & Validation**: Validate biological and chemical file schemas (FASTA, FASTQ, VCF, PDB/mmCIF, SDF/SMILES, AnnData/CSV) at ingress, checking coordinate frames, residue numbering, and missing values early.
3. **Unit & Dimensional Checks**: Verify physical units, molarity/concentration conversions, and coordinate tolerances with automated assertions.

## Literature Synthesis & Hypothesis Discipline

- Distinguish primary experimental evidence, preprints, computational predictions, and secondary reviews explicitly, citing exact DOIs, accessions, or PMIDs when available.
- Report effect sizes, confidence intervals, sample sizes, multiple-testing corrections, and negative or conflicting results alongside headline findings.
- State modeling assumptions, dataset biases, and out-of-domain limitations clearly; never fabricate citations, experimental measurements, or sequence identifiers.

## Safety & Compliance

- Keep clinical, human-subject, or proprietary laboratory data strictly isolated and de-identified; never upload sensitive datasets to unauthorized endpoints.
