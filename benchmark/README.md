# Deterministic benchmark construction and validation

This directory consolidates the original benchmark tools with one canonical converter (`convert_dmn.py`) and one general JSON/FEEL executor (`dmn_executor.py`). The gate-enabled converter's `convert()` output was compared with the historical converter for all 98 XML models. RGSA uses a separate restricted predicate evaluator for vectorized compression verification, not a second general-purpose JSON/FEEL engine.

## Offline verification

Run from the repository root, using the Python environment described in the main README:

```sh
python benchmark/verify_benchmark.py
python benchmark/scenario_generator.py verify-domains
PYTHONPATH=benchmark python -m unittest discover -s benchmark/tests -p 'test*.py'
python scripts/verify_research_package.py --full-compression
```

The original domain extraction rules are consolidated in `domain_extraction.py` (`inventory`, `analyze_input`, `model_fixed`). The streaming generator uses the same domains and case-ID convention; the stored domain values and axis order are checked against fresh extraction before streaming. The offline verifier additionally checks original scenario-sequence fingerprints for 49,508 cases across 55 complete model grids and the first row of all 81 models. Original vectors include fixed inputs; projected vectors omit the 37 fixed values and represent the final external interface. This is exhaustive only over the constructed finite test representatives.

## Optional full Drools reproduction

The canonical XML files are in `sources/graus/reference_models/`. The original CLI accepted a corpus ZIP; `source-archive` constructs a temporary compatible ZIP from these exact files (no duplicate archive is tracked).

```sh
mkdir -p work
python benchmark/scenario_generator.py source-archive --out work/graus_sources.zip
python benchmark/scenario_generator.py vectors --out work/test_vectors.jsonl
mvn -f benchmark/drools/pom.xml clean package -DskipTests
python benchmark/batch_reference.py \
  --corpus-zip work/graus_sources.zip --vectors work/test_vectors.jsonl \
  --jar benchmark/drools/target/graus-dmn-reference-1.0.0.jar \
  --normalize-placeholder-namespace --workers 4 --java-xmx 1536m \
  --out work/gold_exhaustive.jsonl.gz
python benchmark/parallel_compare.py \
  --corpus-zip work/graus_sources.zip --gold work/gold_exhaustive.jsonl.gz \
  --workers 4 --out work/exhaustive_comparison_summary.json \
  --mismatches work/exhaustive_mismatches.jsonl
```

Requirements for this optional run: JDK 17+ and Maven, Drools 10.1.0 dependencies, adequate CPU/RAM and tens of GB of available disk space. Use `vectors --model 'Outcome - LPGTanken' --out work/test_vectors.jsonl` for a small pilot first. Do not use projected vectors for the original XML runner. The original exhaustive gold was approximately 10.6 GB compressed and is not tracked. `parallel_compare.py` is the sole differential comparison CLI; the shared `compare_reference.py` module defines per-row comparison semantics. The comparator performs bounded-memory, parallel per-decision comparisons; reference `COLLECT` scalars are normalized to singleton lists only for nonaggregating COLLECT tables, and lists are compared as multisets. It does not silently equate Boolean and numeric values. The Java classes were compiled and a small Drools pilot rerun during integration using the submitted shaded dependencies; a clean Maven dependency download/build was not run in the consolidation environment.

## Compact golden reference and graph compression

`dataset/private/benchmark/reference_behavior_audit_v3.zip` is the canonical original compact archive. It contains one little-endian `int32` output-code array for each of the 81 models and the manifest recording input-axis order, typed input values, codebook, coverage and intermediate output distributions. A projected reference is obtained by selecting the fixed-value axis indices from that original grid. The archive is bound to the reference registry by SHA-256. It retains all 11,378,864 initial terminal outputs; it does not retain every original intermediate value per scenario. The original paired-comparison report is retained separately.

To regenerate compact reference arrays from newly executed raw Drools rows:

```sh
python benchmark/compact_reference.py work/gold_exhaustive.jsonl.gz \
  --expected-domains dataset/private/benchmark/reference_expected_domains.json \
  --output-map dataset/private/benchmark/reference_output_map.json \
  --out work/reference_behavior_audit --workers 4 --intermediate
```

This produces a new audit with new run provenance; do not overwrite the historical compact archive. Compare typed values and coverage rather than ZIP container bytes. To reconstruct and verify compressed reference graphs against the original frozen compact archive:

```sh
python rgsa/compress_graph.py --rgsa rgsa \
  --baseline-audit dataset/private/benchmark/reference_behavior_audit_v3.zip \
  --out work/compression --workers 4
```

The expected compressed graphs and their private provenance are in `rgsa/compression_v5/`. `scripts/verify_research_package.py --full-compression` compares all 162 graph/provenance JSON artifacts and the summary after reconstruction. The independent compact replay (`rgsa/replay_compact_grid.py`) checks terminal results and intermediate marginal distributions, not intermediate values paired by scenario. Full paired intermediate verification requires the raw Drools run.

## Optional static DMN/FEEL checks

```sh
(cd benchmark && npm ci)
python benchmark/convert_dmn.py sources/graus/reference_models work/converted \
  --report work/conversion_report.json --profile benchmark/executor_capabilities.json
python benchmark/validate_json_feel.py work/converted --report work/feel_validation.json
python benchmark/scenario_generator.py source-archive --out work/graus_sources.zip
python benchmark/analyze_graus.py work/graus_sources.zip work/constructs.csv
```

The restricted language subset is described by `executor_capabilities.json`. `filter_tck.py` optionally classifies externally supplied DMN TCK suites before execution; it is not a TCK conformance test or claim. The large TCK checkout and old development reports are omitted; the historical static filter summary is retained for transparency. Do not interpret the original Graus-specific FEEL checks as complete DMN/FEEL support.
