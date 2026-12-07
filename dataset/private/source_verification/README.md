# RGSA source verification — v5.0.11 full run + v5.0.12 patch

Reference date: 2024-01-01. The merged source-verification queue contains 14 distinct exact-source fingerprints, 33 model-source dependencies and 24 provisional candidates (19 v5.0.11, 5 v5.0.12). Seven patch results replace their original full-run counterparts in the merged inventory. No frozen corpus, status or approval hash has been modified.

## Findings

* 12 national fragments match the independently converted official RTF text after whitespace normalization. The six glossary entries also match the glossary heading and scope. The RTF file hashes match the frozen source records, and the saved validity headers cover 2024-01-01.
* Bal Article 3.148 matches after additionally accepting exactly two unit-spacing differences: `400kW`/`400 kW` and `300kg`/`300 kg`. No numerical or substantive textual discrepancy was found.
* Omgevingsplan 22.61a(2): exact normalized text match against the original Graus XML, including the a–i list, nested b(1–2) thresholds and list markers. The flat text preserves the words, order and punctuation, but does not encode XML nesting explicitly. Historical alignment relies on the earlier saved KOOP comparison whose Graus XML hash matches the original XML; the KOOP XML was not available for a fresh independent comparison.
* For all 33 model-source dependencies, the frozen source object, text and structural hashes match the verification queue; the selected public provision text matches the frozen source. This is a technical source check, not certification of legal interpretation or behavioural equivalence.

## Files

- `national_comparison.json`: original frozen text, independently extracted paragraphs, formatting, validity, source hashes and comparison findings.
- `municipal_comparison.json`, `municipal_fragment.xml`: XML evidence and earlier KOOP comparison.
- `merged_queue.json`, `model_dependencies.json`: exact source identities, dependent models and original approval hashes.
- `human_attestations.template.json`: evidence-filled but **unapproved** human attestation template. Review the evidence and limitations; only a human reviewer who accepts these findings should set the three verification fields to true, provide their actual name, and save a separate `human_attestations.json`. Do not attest to a new KOOP comparison if one has not been performed. If the flat structure is deemed insufficient, leave that attestation false and resolve the issue before finalization.
- `finalize_reviewed_sources.py`: helper that validates the completed human attestations, status and artifact hashes, then invokes the original RGSA `finalize-sources` commands. It defaults to dry run. Keep this helper outside the RGSA code roots, because extra Python files in a root change the recorded implementation digest.
- `audit_extract_reference.py`, `audit_compare_reference.py`: archived scripts used in the verification environment, with environment-specific paths; not standalone portable scripts.

## Finalization

Use original unmodified releases and their respective original run folders. v5.0.12 is not interchangeable with v5.0.11 for deterministic replay, even for unchanged models. Use the same Python environment that ran RGSA. From this bundle's directory, for example:

```bash
python finalize_reviewed_sources.py \
  --root511 ~/DIPLOM/rgsa_v511 \
  --root512 ~/DIPLOM/rgsa_v512 \
  --audit511 ~/DIPLOM/rgsa_v511/runs/v511_full \
  --audit512 ~/DIPLOM/rgsa_v512/runs/v512_non_normative_patch \
  --attestations human_attestations.json
```

Adjust run paths to your actual extracted folders. The command above only checks and prints the finalization commands. Once approved, add `--apply` to run RGSA's own deterministic replay and source finalization. The original CLI verifies the entire recorded candidate before changing status. No LLM calls should be required. The helper is sequential; if interrupted, it can be restarted with the same attestations. Preserve original run archives as backups. The merged inventory uses only the chosen 81 candidates; superseded v5.0.11 candidates are not finalized by the helper.

Successful source finalization promotes the 24 provisional candidates to `CANDIDATE_READY_FOR_HUMAN_APPROVAL`; it does not certify the models or approve their final export. The current count remains 57 ready, 24 provisional until human attestations are supplied and the original CLI succeeds. No finalization has been performed in this technical audit.
