# Targeted review of synthetic norms

**Historical review:** 6 December 2026. **Record exported:** 8 December 2026.  
**Scope:** RGSA v5.0.12.1, with subsequent v5.0.12.2 release context.  
**Record status:** retrospective reconstruction from recovered project discussion summaries and the retained approval record; not an original transcript or a new execution.

## Scope and findings

The historical discussion at 11:37:52 UTC reports a targeted review of 55 synthetic norms across 25 models. Potentially over-restrictive conditions were identified in Outcome – AnderBouwwerkBouwen (R019 and R025). The discussion also identified R002, R003, R006, R007, R011, R016 and R017 in PropaanOpslaan for further examination; the recovered excerpt does not specify the model type.

At 11:48:47 UTC the discussion reports the following deterministic diagnostics under expanded null handling. These are historical diagnostic results, not a rerun or a count of discrepancies in the final frozen benchmark.

| Model/activity | Reported diagnostic result |
|---|---|
| AnderBouwwerkBouwen | 6,426 final-output discrepancies among 82,944 scenarios |
| PropaanOpslaan | 0 final-output discrepancies despite 236,196 intermediate discrepancies |

## Corrections

At 11:53:28 UTC the discussion reports two local corrections. The final approval record independently documents the exact changes:

| Rule / adaptation | Previous condition | Approved instruction |
|---|---|---|
| R025 / RA-172f49e7d36e8d78 | The assessment is applicable when either implicit answer is true and the overall structure assessment is positive, including through the non-floating route. | The assessment is applicable when the overall structure assessment is positive, including through the non-floating route, irrespective of the two implicit answers. |
| R019 / RA-2bffe312f2d89a3e | The special permit assessment is negative when either implicit answer is true and the answer about a ship intended and used for navigation is true. | The special permit assessment is negative when the answer about a ship intended and used for navigation is true, irrespective of the two implicit answers. |

R025 is a synthetic norm. R019 is a related local correction with a statutory definition source; the review was not restricted to changing synthetic norms alone. Both corrections were included in the explicit approval. The automatic Adaptation Review preceded these amendments.

## Retained inventory

The following inventory was extracted from the final v5.0.12.2 reference_adaptations.json files for this export. It confirms the scope count, but is not a per-item historical review log.

| Model | Synthetic norms |
|---|---:|
| Outcome - AnderBouwwerkBouwen | 6 |
| Outcome - DierlijkeMestOpslaan | 4 |
| Outcome - KleinschaligGravenBovenInt | 7 |
| Outcome - NietIndVoedselbereid | 1 |
| Outcome - RecreatiefNachtverblijfBouw | 1 |
| Outcome - TuinmeubilairBouwen | 2 |
| SR Notification - DierlijkeMestOpslaan | 2 |
| SR Notification - GeluidProdSchietbaan | 2 |
| SR Permit - AlarminstallatieHebben | 1 |
| SR Permit - AntihagelkanonHebben | 1 |
| SR Permit - DierlijkeMestOpslaan | 2 |
| SR Permit - GenetischGemOrganGebr | 1 |
| SR Permit - GeslotenBodemenergInst | 1 |
| SR Permit - HoutopstandVellen | 1 |
| SR Permit - LPGTanken | 1 |
| SR Permit - LaboratoriumBiolAgens | 1 |
| SR Permit - LozenOpInBodem | 1 |
| SR Permit - MadenVliegInsectKweken | 1 |
| SR Permit - MakenHandelsreclame | 3 |
| SR Permit - PolyesterharsVerw | 1 |
| SR Permit - PropaanOpslaan | 7 |
| SR Permit - RoerendeZakenOpslaan | 2 |
| SR Permit - SlopenBeschStadsgezicht | 1 |
| SR Permit - UitwegMakenHebbenVeranderen | 3 |
| SR Permit - WegSpoorwegAanleggenWijz | 2 |
| **Total** | **55** |

## Evidence and limitations

- Project discussion, 6 December 2026, 11:37:52, 11:48:47 and 11:53:28 UTC (retrieved summaries).
- Retained release archive: `rgsa_v5122_human_approved_freeze.zip`, `private/human_approval.json`, `private/provenance/v5121_human_approval.json`, and per-model `formalization_inputs/models/*/reference_adaptations.json` (paths within release root).
- [Repository dataset](https://github.com/infolookinside-spec/legal-autoformalization-thesis/tree/b33ee91/dataset).

No original per-norm verdict sheet, diagnostic execution log or post-correction exhaustive replay was recovered for this export. The evidence supports a reported targeted review and two documented amendments, not independent legal certification or a proof that every synthetic norm is correct. The later v5.0.12.2 source pruning did not change adaptation counts and was separately authorized; it was not a new automatic review.
