# Reference-Guided Source Preparation (RGSA)

**Runtime:** v5.0.12. **Frozen dataset:** v5.0.12.2 (in `../dataset/`).

This directory contains the retained research implementation and its source-preparation evidence. The final dataset combines the v5.0.11 full audit with the v5.0.12 targeted seven-model patch and subsequent human-approved amendments. It is not a new uniform v5.0.12 LLM audit. The original release notes and archive manifest are preserved in `../provenance/rgsa_history/rgsa/`.

## Where to start

| Component | Purpose |
|---|---|
| `rgsa.py`, `v50_runtime.py` | Production CLI and orchestration |
| `v50_joint.py`, `v50_adaptation.py`, `v50_retrieval.py` | Joint grounding, interface analysis, retrieval and adaptation |
| `v50_preflight.py`, `compress_dmn_v5.py`, `compression_v5/` | Verified reference graph compression and target inventories |
| `prompts/v50_*.txt` | Production solver and reviewer prompts |
| `prepared/`, `national_review/`, `source_policy_v362.json`, `verification_v362/` | Prepared reference packages, legislative catalogues, verified source policy and evidence |
| `verification_v50_preflight/`, `verification_v512/` | Final preflight and patch verification receipts |
| `replay_seeds/`, `adaptation_replay.py` | Historical replay and regression fixtures; required for exact replay |
| `tests/` | Cumulative offline regression suite (not obsolete runtime versions) |

Older version suffixes on shared Python modules, source policies and evidence files are intentional: the final runtime imports these modules and verifies the recorded fingerprints. They are not independent obsolete versions of RGSA. Do not remove or rename them without a dependency and reproduction audit. Historical source-reconstruction and compatibility code is retained to support provenance.

## Offline checks

From this directory, in the RGSA Python environment:

```sh
python -m unittest discover -s tests -p 'test*.py'
sha256sum -c SHA256SUMS
```

The manifest covers the tracked files in this reorganized directory, excluding the manifest itself. The original release manifest remains unchanged in provenance, including historical run paths. The original run archives are distributed separately (`thesis_run_evidence_v512.zip`).

## Run the retained production pipeline

Use `python rgsa.py audit --help` for the available parameters. A dry run performs no paid API requests:

```sh
python rgsa.py audit --dry-run --out /tmp/rgsa-dry-run \
  --select 'Outcome - BouwwerkVeranderen'
```

A live audit requires the original environment, compatible model access and local API configuration. See the preserved release notes for the exact seven-model patch command and historical context. Do not overwrite or resume the frozen historical run directories. Never pass this directory or private reference artifacts to either formalization strategy; use only the three model-specific public artifacts in `../dataset/formalization_inputs/`.
