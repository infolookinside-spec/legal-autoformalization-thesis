# Deterministic complexity measurement

The primary thesis indicators are Total Text Length (TTL) and Semantic Integration Complexity (SIC = NDC + NAC + SNC). All measurements use the frozen v5.0.12.2 inputs, with no LLM calls, internal decision logic or reference execution results.

## Reproduction

From the repository root:

```sh
python scripts/reproduce_metrics.py
# Optionally retain a new set of results:
python scripts/reproduce_metrics.py --out work/metrics
```

This reconstructs all structural metadata from `sources/`, recomputes all 18 result files in a fresh directory, and compares them with the retained results. It also checks that all 243 model-specific JSON files exactly match the original frozen input ZIP in `dataset/private/`. The original ZIP is retained once because its container hash is part of the recorded measurement provenance. The unpacked model inputs are retained separately to allow isolated formalization.

## Implementation and outputs

| Module | Purpose | Reference results |
|---|---|---|
| `legal_complexity.py`, `source_metrics.py` | Original lexical rules and source-only metrics | `results/source/` |
| `ndc.py` | Structural reference resolution and definition dependencies | `results/source/` |
| `full_task.py` | Adaptation/interface text counts and task-level statistics | `results/task/` |
| `sic.py` | SIC candidates, ranks and legislative-anchor audit | `results/sic/` |

`legal_complexity.py` is the canonical shared tokenizer and source counter; RGSA and its frozen audit snapshot have relative aliases to these exact bytes. `inputs/model_split.csv` records the fixed split and adaptation counts. `inputs/metadata.json` is the original structural metadata used for comparison, not an independently added source of law. Its source paths retain the historical archive identifiers; the corresponding snapshots now reside in `sources/verification/` and `sources/graus/`. The original rulesets remain `nl-source-complexity-candidates-0.1` and `nl-address-dependencies-0.2`.

The main tables for downstream evaluation are `results/task/full_task_metrics.csv` and `results/sic/sic_model_metrics.csv`. The source-level results retain the complete occurrence, definition and dependency inventories, while the task and SIC results contain the counted-field and adaptation-link audits. Descriptive statistics and correlations are provided overall and by subset.

## Interpretation

- STL is the original legislative word count; CC and RC count observable conditional and reference occurrences. CD and RD are counts per 100 words.
- NDC counts unique directed internal dependencies supported by explicit references, contextual references or definition matching with scope rules. Repeated mentions or evidence types do not create duplicate edges. External, unresolved and partially covered references are recorded separately. Incoming and outgoing degrees describe the same edges.
- ATL counts adaptation instructions. ITL counts input/output `definition`, `value_definitions[].definition` and `semantic_constraints[]` fields. TTL = STL + ATL + ITL. Technical metadata, JSON syntax, identifiers and structured domain values are excluded; the original tokenizer is unchanged. TTL measures substantive prose, not actual prompt tokens.
- NAC and SNC count normative adaptations and synthetic norms; AC = NAC + SNC. ADC counts distinct adaptation-to-source anchors in the retained corpus. These anchors need not represent modification targets. VIC/PIC describe recorded value-sensitive/presence-only classifications.
- SIC1 = NDC + NAC; SIC2 = NDC + NAC + SNC (selected SIC); SIC3 = NDC + ADC + SNC. Equal weights are an operational assumption. Pearson's r, Spearman's rho (average ranks for ties), and R² = r² describe associations, not prediction of formalization outcomes.

The 304 observable dependency candidates, CC/RC and SIC are not exhaustive or validated measures of legal semantics or LLM cognitive effort. Reproduction establishes deterministic consistency, not semantic completeness. The preserved metrics are unchanged by implementation consolidation.
