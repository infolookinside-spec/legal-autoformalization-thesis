# RGSA v5.0.12.2 — deterministic source complexity measurement

Self-contained reproduction package for 81 frozen model-specific corpora (795 source inclusions). Python 3.10+; standard library only. No API credentials, network access or LLM calls required.

## Run

```bash
python3 run_all.py --verify
```

This recalculates CC, RC, STL, CD, RD from the supplied legal texts and then independently extracts observable dependencies. It writes results to `results/` and checks all eight output files against the prior baseline (CSV records compared semantically, JSON as parsed data). Use `--out another_directory` to keep the supplied results untouched. Omit `--verify` to calculate without baseline comparison.

## Inputs and provenance

- `inputs/rgsa_formalization_inputs_v5122_human_approved.zip`: unchanged original frozen public package. Only legal_corpus.json files are used for source metrics.
- `inputs/metadata.json`: previously extracted structural addresses, headings and definition-scope evidence, with text hashes and provenance. Fixed auxiliary input for the NDC resolver. The full RGSA source catalogue is not required for reproduction.
- `inputs/model_split.csv`: fixed model split and adaptation counts carried over as descriptive metadata, not used to extract legal complexity.
- `legal_complexity.py`, `ndc.py`: original deterministic analyzers, rulesets nl-source-complexity-candidates-0.1 and nl-address-dependencies-0.2. The first analyzer uses the exported text as previously measured (no optional external heading catalogue). The NDC analyzer uses its separate structural heading metadata. The wrapper does not change either ruleset.

## Results

- `model_metrics.csv`: unified per-model table, including STL, CC, RC, CD, RD, ERC, CRC, DDC, NDC, NDD, article-level and intra-article NDC, external/unresolved references, partial edges, definition counts, split and descriptive adaptation counts.
- `complexity_metrics.csv`, `complexity_occurrences.csv`: original source-text counts and auditable candidate spans.
- `dependency_edges.csv`: unique directed edges, their evidence and coverage.
- `reference_occurrences.csv`: detected references and definition uses, including unresolved/outside-corpus cases.
- `node_degrees.csv`: incoming/outgoing degrees; do not sum them as a dependency count.
- `definitions.csv`: identified definitions.
- `summary.json`: descriptive statistics and Pearson/Spearman correlations, overall and by split.
- `baseline/`: original eight result files for regression checking.

## Interpretation

STL counts words according to the original tokenizer; CC counts candidate conditional constructions; RC counts candidate legal-reference occurrences. CD=100*CC/STL and RD=100*RC/STL. ERC, CRC and DDC count unique directed edges supported by explicit references, contextual references and definition matching, respectively. NDC is their union, not their sum; repeated mentions and multiple evidence types do not create duplicate edges. NDD=100*NDC/STL. NDC_article aggregates endpoints at article/definition level and excludes self-edges at that level. XRC counts outside-corpus reference occurrences and XRC_unique counts distinct outside-corpus origin/target pairs. Partial target coverage and unresolved cases are retained for audit. Incoming and outgoing degrees describe the same edges from different endpoints.

The 304 NDC edges are observable candidates, not an exhaustive legally verified normative graph. CC and RC also remain candidate counts pending development-set calibration. The wrapper preserves the existing word-count and reference-detection conventions rather than silently revising them. Deterministic reproducibility does not establish semantic accuracy. No reference DMN logic, gold outputs or strategy-generated NUR is used. The frozen public inputs are not modified.
