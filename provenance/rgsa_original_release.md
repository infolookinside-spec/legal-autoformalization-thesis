# RGSA v5.0.12 — Substantive Non-Normative Behaviour Patch

Runtime policy: `RGSA_V50_COMPRESSED_JOINT_RUNTIME_V12_SUBSTANTIVE_NON_NORMATIVE_PATCH`.

## Purpose and scope of this patch

This is a targeted corrective patch to the completed v5.0.11 full audit, not a new experimental pipeline or a new selection of models. Some conditions of reference DMN models are not statutory requirements in their own right (for example, recommendations to contact an authority, assessment scope gates and outcomes for unrecognised answers). Nevertheless, without these substantive non-statutory conditions, behavioural correspondence with the reference model may be impossible. The previous classification could incorrectly assign such effects to `NON_NORMATIVE`, preventing their grounding or local adaptation. In `Outcome - KleinschaligGravenBovenInt`, that classification caused an unresolved frozen mapping defect in the contact-advice branch.

The patch retains `NON_NORMATIVE` only for justified technical or behaviourally redundant effects which need no additional provision. The absence of a statutory obligation is insufficient. Material assessment effects must be grounded in law or, if needed, represented by minimal task-local provisions. An unsupported material effect may be `SOURCE_GAP` rather than `NON_NORMATIVE`; `LEGAL_MISMATCH` and `UNRESOLVED` remain available when justified. The Joint Reviewer must request correction of an inadequate classification **before the freeze**. The Adaptation Reviewer may authorize a synthetic norm for a specific substantive owner only when the effect is neither derivable from public inputs nor adequately covered by an anchored adaptation. Synthetic provisions are not official law and still require review and human approval. Purely technical operations remain ineligible for adaptation.

## Compression correction

After existing compression and unreachable-rule pruning, the new conservative simplifier repeats scalar Boolean identity elimination and exact duplicate-table merging to a fixed point. Only identical typed predicates, outputs and hit policies qualify for duplicate merging. The terminal is retained; `COLLECT` is not collapsed; no-hit is not treated as false. Original provenance and replacement identifiers remain private. All 81 stored graphs were independently reconstructed and compared with the reference execution grid: 8,802,601 cases, zero mismatches.

Deployment is intentionally limited to the seven models identified in the post-run audit. Only Dakkapel (16 to 14 nodes; 54 to 49 rules) and AnderBouwwerkBouwen (11 to 10 nodes; 38 to 35 rules) actually lose nodes. The other five retain their graph structures and receive a new compression receipt. The other 74 graphs and per-model preflight receipts are unchanged, including the remaining identity in Outcome - DierlijkeMestOpslaan. This avoids invalidating the v5.0.11 evidence for those models. The simplification algorithm itself is general; the application scope in this release is explicitly pinned by `compress_dmn_v5.PATCH_MODELS`. Do not describe the resulting dataset as uniformly re-audited with v5.0.12.

## Rerun the seven models

Use the existing RGSA Python environment and `OPENAI_API_KEY`. Use a new output directory; do not resume v5.0.11 in it.

```sh
python -u rgsa.py audit \
  --out runs/v512_non_normative_patch \
  --workers 7 \
  --select 'Outcome - AnderBouwwerkBouwen' \
  --select 'Outcome - Dakkapel' \
  --select 'Outcome - Erfafscheiding' \
  --select 'Outcome - RecreatiefNachtverblijfBouw' \
  --select 'Outcome - TuinmeubilairBouwen' \
  --select 'SR Permit - MadenVliegInsectKweken' \
  --select 'Outcome - KleinschaligGravenBovenInt' \
  2>&1 | tee v512_non_normative_patch.log
```

```sh
zip -qr v512_non_normative_patch.zip runs/v512_non_normative_patch v512_non_normative_patch.log
```

After the run, review the seven new public corpora, interfaces and local provisions against the old results, including the originally missing outcomes. Keep the 74 untouched v5.0.11 results and their original configuration and journal; replace only the seven selected model results after acceptance. Do not copy records into the old run directory or overwrite its journal. Source-verification and human-approval gates still apply. The patch has not been validated by a new live LLM audit at release time.

## Unchanged mechanisms

Static presence analysis (279 of 607 inputs proved presence-only, including 80 previously unresolved value-independence properties), scoped synthetic admission, review history, conditional completeness, conditional adaptation, source policy, L2 exposure, HTTP retries and repair budgets are retained. The initial reasoning threshold remains 50 targets; AnderBouwwerkBouwen now has 50 targets and uses medium initial effort rather than high. Historical adaptation-only replay retains exact old joint prompts and the original preflight summary, and only accepts seeds whose per-model receipt is unchanged; exact journal/request/freeze checks remain enforced. Its output remains experimental, not a production export.

## Release and verification

- 81 prepared models; 1,928 total mapping and interface targets (previously 1,936).
- 114 offline regression tests passed, including a simulated reclassification of the contact-advice owner followed by scoped synthetic authorization. The fixture checks orchestration, not a new legal assessment.
- Seven-model CLI dry run passed; zero paid requests were made.
- Verification reports are in `verification_v512/`; the fresh independent preflight is in `verification_v50_preflight/`.
- `runs/` retains historical result archives, including the unchanged v5.0.11 full audit and Parkeergarage replay. Old production code is not duplicated. Historical prompt/summary snapshots under `replay_seeds/historical_joint_context/` are narrowly required for exact replay of unchanged historical seeds.
- This patch provides a remedy for the identified classification and compression problems. It does not itself establish full legal correctness or behavioural equivalence of subsequent independent formalizations.
