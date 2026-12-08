# Legal Autoformalization Thesis — Research Reproduction Package

**Private research repository.** Benchmark construction, reference-guided source preparation (RGSA), and complexity measurement. Frozen formalization inputs: **v5.0.12.2**. The two formalization strategies and their final evaluation are not yet included.

## Start here

Python 3.11+, Linux (relative symbolic links and SQLite FTS5). Use a Git clone rather than a GitHub source ZIP to preserve the symbolic links. Install the Python dependencies in a virtual environment:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python scripts/verify_research_package.py
```

This offline command verifies the freeze and original sources, repeats benchmark conversion/domain checks, runs both regression suites, checks all 81 RGSA initial request fingerprints without API calls, and reproduces all complexity measurements. Add `--full-compression` to reconstruct all compressed graphs and compare them against the original compact reference results. Full Drools re-execution is optional and described in [benchmark/README.md](benchmark/README.md). Node.js and Maven are only needed for the additional FEEL AST checks and fresh Java builds, respectively.

## Repository map

| Directory | Contents |
|---|---|
| `sources/` | Canonical Graus XML, legislative sources, source indexes and verification evidence. Identical source files share one canonical copy; legal editions remain separate. |
| `benchmark/` | DMN-to-JSON converter, JSON/FEEL engine, domain extraction, streaming Cartesian generator, Drools 10.1.0 Java runner, differential comparator, compact-grid creation and static validation. |
| `rgsa/` | Graph compression and verification, joint grounding, retrieval, adaptations, prompts and tests. |
| `dataset/formalization_inputs/` | The three permitted model-specific generation artifacts: legal corpus, external I/O contract, reference adaptations. |
| `dataset/private/` | Private reference and audit evidence, including original domains, compact golden arrays, converted JSON models, original comparison report and development/held-out split. |
| `complexity/` | Deterministic STL, TTL, NDC, SIC and supplementary metrics; [measurement instructions](complexity/README.md). |
| `provenance/` | Source and implementation provenance, checksums, approval records and package verification results. |
| `docs/` | Two workflow figures. |

## Benchmark and dataset

98 source DMN models are retained, of which 81 are included in the benchmark (10 development, 71 held-out for formalization). The original finite domains contain 11,378,864 scenarios; STTR constraints restrict 20 previously varying Boolean domains, and projection removes 37 fixed inputs in total (644 → 607), leaving 8,802,601 scenarios. All 81 stored compressed graphs have been reconstructed and checked against the compact Drools-derived reference outputs with zero final-output mismatches. The original exhaustive paired-comparison report records 501,821,478 matching decision evaluations over the initial grid. That historical report is not a new full intermediate-level Drools execution.

The approved freeze contains 243 JSON artifacts, 795 legislative fragment inclusions, 560 normative adaptations and 55 synthetic norms. The final v5.0.12.2 amendment removes one appendix from SR Permit - PropaanOpslaan; it is not a new LLM audit. Human approval is acceptance for experimental use, not proof of legal correctness or semantic completeness. The held-out separation applies to formalization strategy development, not the preceding reference-guided dataset preparation. All behavioural claims are restricted to the constructed finite domains.

## Implementation refactoring and experimental provenance

The RGSA implementation was consolidated after dataset preparation. Obsolete workflows, redundant implementations and unused historical development files were removed. The original experimental artifacts and logs retain their original implementation version identifiers and configuration fingerprints. The benchmark now has one streaming scenario generator and one parallel differential-comparison CLI; the complexity measurements use one source-counter implementation and one retained result set. Historical helpers retained inside the immutable private audit are evidence, not current entry points. The current module names and hashes may differ; the explicit `rgsa/refactor_bindings.json` binds the reviewed refactored modules to their historical receipt identifiers. Original fingerprints are not rewritten. Regression tests, initial context comparisons, deterministic source and graph checks, and metric reproduction assess preservation of behaviour. Exact reproduction of individual LLM responses is not guaranteed. A complete historical LLM replay has not been rerun as part of this consolidation.

The v5.0.11 full audit plus v5.0.12 seven-model patch constitute the retained run evidence. Original logs are distributed separately as `thesis_run_evidence_v512.zip` (SHA-256 in `provenance/original_archives.json`); the 10.6 GB raw Drools JSONL and partial per-decision arrays are omitted. All 81 compact final-output grids, their codebooks, axis metadata and original intermediate distribution inventory are retained in one canonical ZIP. See [RGSA instructions](rgsa/README.md), [benchmark instructions](benchmark/README.md), and [complexity measurement](complexity/README.md).

## Experimental isolation and licensing

For formalization, mount only `dataset/formalization_inputs/models/<model_id>/` for that model. Do not mount this complete repository, any reference graphs, execution arrays, or RGSA internal evidence into a formalization agent. SIC = NDC + NAC + SNC; TTL measures substantive text, not actual prompt tokens. NDC and SIC are observable proxies, not validated cognitive-load measures. The Graus source attribution and CC BY 4.0 notice are in `sources/graus/LICENSE` and `UPSTREAM_README.md`. Other source redistribution rights and secrets must be reviewed before public release; this packaging step assigns no new repository-wide license.
