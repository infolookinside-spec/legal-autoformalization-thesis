# Legal Autoformalization Thesis — Research Reproduction Package

**PRIVATE WORKING REPOSITORY — do not publish before evaluation and rights review.**

This snapshot consolidates the available research code and evidence for benchmark preparation, Reference-Guided Source Preparation (RGSA), and deterministic complexity measurement. Runtime v5.0.12; frozen formalization inputs v5.0.12.2. The benchmark contains 81 models (10 development, 71 held-out for formalization). The freeze includes 243 model-specific JSON artifacts, 795 legislative fragment inclusions, 560 normative adaptations and 55 synthetic norms. The final corpus amendment removes one appendix from SR Permit - PropaanOpslaan; it is not a new LLM audit.

## Layout

- `benchmark/`: stage 1 inventory and known missing original components.
- `rgsa/`: retained runtime, prompts, source catalogues, reference graphs, verification evidence and cumulative regression tests. Superseded inventories and original release notes are kept under `provenance/rgsa_history/`. This includes private material. Historical run ZIPs are delivered separately to avoid GitHub file-size limits.
- `dataset/formalization_inputs/`: ONLY permitted model-specific generation inputs (legal corpus, interface contract, adaptations).
- `dataset/private/`: withheld evidence; never pass to generation.
- `complexity/source_and_task/`: deterministic source and full-task measurement, baselines, inputs and results.
- `complexity/sic/`: SIC candidate comparison and adaptation source-link audit.
- `evaluation/`: placeholder for subsequent strategy implementations.
- `provenance/`: original approval/audit records and archive hashes; historical records are not updated approvals.
- `docs/`: workflow figures.

## Reproduce metrics (Python 3.10+, standard library)

```sh
python3 scripts/reproduce_metrics.py
```

No network, API credentials or LLM calls are needed for metrics. The wrapper runs all three stages in temporary output/work directories and compares saved results. SIC2 = NDC + NAC + SNC; TTL measures substantive text, not actual prompt tokens. NDC is an observable candidate count pending semantic calibration; SIC is not a validated cognitive-load measure.

## Verify frozen inputs

```sh
(cd dataset && sha256sum -c SHA256SUMS)
```

## RGSA replay

Read `rgsa/README.md` for the targeted v5.0.12 patch and run instructions. The current directory checksum manifest covers its tracked files; the original release manifest and notes are in `provenance/rgsa_history/rgsa/`. For exact original tree verification, restore the original tree from commit `8922a5d` and the omitted run archives from `thesis_run_evidence_v512.zip` (archive prefix `rgsa_v512/runs/`). The v5.0.11 full audit plus v5.0.12 seven-model patch constitute the retained run evidence. LLM replay requires the original environment, model availability and local API configuration; it is not deterministic. Do not commit credentials.

## Scope and limitations

This is a consolidation of the available artifacts, not yet a complete reproduction of the entire thesis. The standalone original benchmark construction project and both formalization strategies are not included. The original source and data redistribution licenses must be checked before public release; no license is assigned by this packaging step. The private repository itself contains reference answers and must never be mounted wholesale into a formalization agent. Use only a per-model allowlist of the three generation artifacts.
