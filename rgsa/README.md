# Reference-Guided Source Preparation (RGSA)

Consolidated runtime derived from v5.0.12. Frozen formalization inputs v5.0.12.2 are under `../dataset/`. The final data combine the v5.0.11 full audit, a seven-model v5.0.12 patch and subsequent human-approved amendments. They are not a uniform new v5.0.12 LLM audit.

## Components

| Component | Purpose |
|---|---|
| `rgsa.py`, `pipeline.py`, `runtime.py` | Current CLI, orchestration, API transport and journaling |
| `joint_grounding.py`, `retrieval.py`, `adaptation.py` | Joint grounding/interface analysis, bounded retrieval and local provisions |
| `preflight.py`, `compress_graph.py`, `compression_v5/` | Verified compressed graphs and target inventory |
| `contracts/`, `validation.py` | Active semantic and structural validation contracts |
| `source_paths.py`, `source_policy.py`, `../sources/` | Canonical source paths, source policy, prepared packages and historical legal evidence |
| `prompts/` | Active solver/reviewer prompts, preserved verbatim |
| `verification_v50_preflight/`, `verification_v512/` | Original verification receipts |
| `tests/`, `replay_seeds/`, `adaptation_replay.py` | Regression and retained replay evidence |

The source counter `legal_complexity.py` aliases the canonical implementation under `../complexity/`. The historical release description and manifest remain under `../provenance/rgsa_original_release.*`. Current module names have been consolidated; `refactor_bindings.json` records historical-to-current checksum bindings for receipt validation. Historical logs and immutable experimental artifacts are not edited. Older version identifiers inside evidence, policies and seed provenance refer to the original experiment rather than alternative active runtimes.

## Offline and live use

```sh
# From repository root
(cd rgsa && python -m unittest discover -s tests -p 'test*.py')
python rgsa/rgsa.py audit --dry-run --out work/rgsa_dry_run
```

Dry runs prepare requests but do not call the LLM. They use the supplied verified source catalogue and reference packages. The current dataset preparation procedure uses `gpt-6.1-terra`, solver initial reasoning high above 50 targets and medium otherwise, independent review, and bounded repair and adaptation budgets. See `python rgsa/rgsa.py audit --help`. To perform a new live audit, use a fresh output directory and appropriate local API credentials, model availability and the documented experimental settings. The original run settings and journals remain in the separate historical evidence archive; do not overwrite them. A new run can differ because LLM processing is nondeterministic.

Source acquisition and human legal verification are not entirely automatic. The canonical source snapshots, prepared catalogues and original evidence are included so the formalization experiment can be reproduced without repeating acquisition. Never pass this directory or private artifacts to a formalization strategy; use only the three permitted model-specific files under `../dataset/formalization_inputs/`.
