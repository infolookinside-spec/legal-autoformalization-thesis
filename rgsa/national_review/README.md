# RGSA national-source review update

**Status: UNREVIEWED_NOT_PROMPT_READY.** This is a source inventory and candidate preparation update, not completed legal validation, an approved corpus, or frozen complexity metrics.

## Contents
- `candidate_external_catalog.json`: 50 numbered article candidates; 44 previously extracted from user-provided files, six transcribed from user-provided historical text. Historical dates and origins are recorded as supplied/identified, not certified independently. `historical/` contains the six cleaned transcriptions; Wm has its original Markdown as well. A digest on a historical transcription hashes that transcription, not the original official publication.
- `structural_candidate_catalog.json`, `structural/`, `structural_review.csv`, `structural_renumbering.json`: 12 original structural targets, with text or repeal markers for 11, and two renumbered successor excerpts from the 2024 Omgevingsregeling. The chapter extract is only a lookup resource; not a model corpus. Structural digests identify the converted text file, not raw source bytes. RTF/PDF conversions may lose table structure, formulas and images. Ob Bijlage V is now extracted from the user-supplied consolidated PDF (pages 100–117), with original table layout preserved in a separate PDF. All 12 structural targets have source material or successor candidates.
- `model_supplements/`: 81 model-specific candidate packages, with candidate article records and review recommendations; `model_source_review.csv` contains the 186 model–target associations. `reference_evidence_context.csv` contains 299 evidence rows, including local legal-source context where accessible.
- `next_hop_reference_candidates.csv`: 163 detected next-hop candidate rows in the 50 article texts. Unqualified authorities and out-of-catalog targets are not resolved automatically; these rows are not an exhaustive dependency closure. They are review leads only.
- `complexity_metrics_all_articles.csv` / `complexity_occurrences_all_articles.csv`: existing deterministic heuristic CC, RC, STL, CD, RD on initial local sources plus all candidate article roots. In this diagnostic scenario alternative Bbl versions can both occur. Structural candidates are deliberately excluded to avoid overlap and indiscriminate inclusion of large annexes.
- `complexity_metrics_sensitivity.csv` / `complexity_occurrences_sensitivity.csv`: hypothetical sensitivity scenario: exclude Abm 6.43 repeal list; for models with historical Bbl 2.15f use the selected activity-specific subdivision plus lead-in when mapped, and omit 2.29 if both are present. This is not a validated substitute for the original source scope; the old-version and subdivision choice is diagnostic, not approved for formalization. Scope must be reviewed from legal sources and administrative interface, without relying on gold behavior or reference DMN internals for final model generation. All occurrences are heuristic candidates. The existing ruleset has not been frozen on the development subset.
- `summary.json`, `article_extraction_report.csv`, `remaining_source_checks.csv`, `test_results.log`: coverage, statuses and test results. No paid LLM calls were made.

## Reproduction
From RGSA root (where `rgsa.py` and `prepared/` live):

```bash
python national_review/update_sources.py --rgsa . --previous national_review/previous --work /path/to/law_work --out national_review
python national_review/enrich_review.py --rgsa . --review national_review
```

`law_work/text/` must contain the same UTF-8 exports used previously (RTF converted to text, PDF `pdftotext -layout`), with unchanged file names. The required user-supplied historical transcriptions are bundled in `national_review/historical/`. Old extracts and prior manifests are preserved. Rebuilding writes `prepared_review_packages/` as a staging folder; it does not overwrite `prepared/`. The packaged `prepared/packages/` already contains candidate review pointers in `audit_only` and corresponding updated package SHA-256 values in `prepared/manifest.json`. Original local legal corpus, source catalogue, legal XML, reference DMNs and runtime code are unchanged. Rebuilding is not approval; do not silently overwrite the prepared manifest with staged packages.

## Use in RGSA
The original pipeline accepts explicit external source and seed arguments. Only use the following command as a **dry run** for candidate inspection:

```bash
python rgsa.py audit --prepared prepared --out candidate_dry_run --select 'Outcome - Dakkapel' --model gpt-6.1-terra --external-sources national_review/candidate_external_catalog.json --external-seeds national_review/candidate_model_seed_sources.json --dry-run
```

Do not remove `--dry-run` on the unreviewed full candidate seed map without deciding on an audit protocol. Structural catalogue is separate; existing RGSA seed interface only accepts article roots. All 81 packages remain unapproved and non-prompt-ready. The purpose of the candidate stage is to support review and exact source requests, not to make all referenced provisions automatically necessary. After approval/export, recalculate metrics on approved `legal_corpus.json` using `legal_complexity.py --approved ... --out ...`, then apply and freeze validated occurrence classification rules on development data. Never present candidate counts as final.

## Ob annex follow-up
Run `python national_review/add_ob_annex.py /path/to/omgevingsbesluit-tekst-bij-inwerkingtreding-.pdf` after the original reproduction steps. The annex remains lookup-only; candidate complexity values intentionally unchanged.
