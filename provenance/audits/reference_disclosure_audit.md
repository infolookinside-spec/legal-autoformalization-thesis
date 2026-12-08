# Reference implementation disclosure audit

**Audit date:** 8 December 2026. **Dataset:** RGSA v5.0.12.2. **Audited snapshot:** `b33ee91717c58e7885204d9f2298c718747786b9`.

**Result:** PASS within the explicitly tested direct-disclosure criteria. This is a new post-freeze audit, not a reconstruction of the earlier sampled review or proof of information-theoretic independence from the reference models.

## Scope and acceptance boundary

The formalization input package contains exactly three JSON artifacts per model: `legal_corpus.json`, `interface_contract.json`, and `reference_adaptations.json`. All 81 model directories and 243 model JSON files were examined. The intended boundary permits statutory content and its provenance, the external input/output contract, reference-derived external semantics and encoding (including L2 sensitivity profiles), and task-specific local normative provisions. It excludes the direct transmission of internal decision graphs, decision-table rows and their implementation identifiers, private grounding/review records, and reference evaluation cases or scenario-output associations.

The audit compares each model's permitted artifacts against its original XML, converted JSON, and compressed graph from the audited repository snapshot. These reference files were read only by the audit, not supplied to a formalization strategy. The 243 model JSON files matched both the repository SHA-256 manifest and, in a separate archive comparison, the original v5.0.12.2 human-approved formalization-input archive byte for byte. No input artifact was modified.

## Procedure

The standard-library Python audit performs the following checks:

1. Verify the expected model and file inventory, JSON parsing without duplicate keys, model identities, and recorded SHA-256 digests.
2. Traverse all nested JSON values and check their key paths and value types against the reviewed schema inventory. Independently reject prohibited payload keys associated with graph structure, rule lineage, private evidence, or evaluation records. The schema inventory is an observed and reviewed baseline for this freeze, not a general JSON/DMN security schema.
3. Compare external input names with the compressed reference input list, and the designated output name with the original converted model's terminal decision name. Check public reference-exposure labels for L2. Parse legislative structural markup as XML fragments and check the permitted legal-markup tag set.
4. Scan every string for opaque reference identifiers, private aliases, explicit technical markers, embedded DMN/FEEL or serialized graph/test-data patterns, and references to private evaluation files. Identifier matching uses original XML IDs (length at least six, containing a digit), compressed rule IDs, and recognizable short wire aliases. Exact same-model internal decision-name matching excludes the designated output and original external variables. Matching is lexical; it is not an exhaustive detector of arbitrary executable expressions or semantically equivalent encodings.
5. Review each internal-name or implementation-marker candidate in its public field context. Record the disposition with a SHA-256 fingerprint binding the precise file, JSON pointer, matched name/marker, and text. Type labels and two fixed policy metadata strings are separately recognized as metadata, not internal decision payloads. Unknown candidates require review rather than automatic acceptance.

The lexical screening was deterministic; contextual review of its candidates was AI-assisted and is not an independent human or legal certification. The machine-readable audit record retains every candidate, its disposition, schema inventory, metadata-marker counts, reference-file fingerprints, input-file fingerprints, and test results. Replaying the audit requires the same reviewed snapshot and fails on changed input or reference fingerprints, prohibited structures, or new unreviewed candidates.

## Results

| Check | Result |
|---|---:|
| Models | 81/81 |
| Legal corpora / interface contracts / adaptation files | 81 / 81 / 81 |
| Model JSON files matching frozen SHA-256 and original archive | 243/243 |
| JSON values traversed (including containers) | 54,699 |
| String values scanned | 35,331 |
| Legislative fragment inclusions | 795 |
| Legal structural-markup fragments validated | 93/93 |
| External input variables / designated outputs | 607 / 81 |
| Interfaces matching reference external names | 81/81 |
| Statically established presence-only inputs | 279 |
| Normative adaptations / synthetic norms | 560 / 55 |
| Distinct internal decision names in the converted references | 1,356 |
| Distinct digit-containing opaque reference IDs (length >= 6) in the checked reference sources | 26,940 |
| Prohibited structured payload keys | 0 |
| Opaque reference identifier findings | 0 |
| Non-metadata implementation-marker findings | 0 |
| Internal decision-name lexical overlaps | 82 |
| Unresolved disclosure findings | 0 |

The 82 lexical overlaps occurred in 47 files and were reviewed individually. They consist of 72 external input names (which match the declared reference interface), four external category literals, four external semantic descriptions, and two local normative instructions concerning an external category. Examples include the shared phrase `schokgolf opwekken` in the declared input and its Boolean descriptions, and the permitted answer literal `Ergens anders vandaan` in the groundwater interface and two local adaptations. These are allowed content in the external contract or normative task description, not references directing the formalizer to an internal decision node. In addition, 918 recognized metadata-marker occurrences (756 FEEL type labels and 162 occurrences of two fixed policy statements) were excluded as metadata. All exceptions are either explicit fixed metadata or recorded candidate-specific decisions; no blanket exemption is applied to adaptation prose.

## Negative controls and reproducibility

Ten negative controls were injected separately into a temporary copy. They covered embedded graph structures, short aliases, a real original rule ID, serialized decision-table markup, an executable-style FEEL expression, embedded evaluation cases, a private evidence alias, an internal decision name, a prohibited payload in a policy field, and a changed external input name. All ten produced the expected detector finding in addition to the integrity failure. The temporary copy returned to PASS after restoration. These controls demonstrate selected detector behaviours, not complete detection coverage.

From the repository root, using Python 3 (no network access, API keys, or third-party Python dependencies required):

```bash
python scripts/audit_reference_disclosure.py --self-test \
  --output /tmp/reference_disclosure_replay.json
```

Expected result: `PASS`, 82 reviewed candidates, zero issues, and 10/10 detected negative controls. The reviewed baseline is retained separately from the fresh replay output.

- Implementation: [`scripts/audit_reference_disclosure.py`](../../scripts/audit_reference_disclosure.py)
- Complete results and reviewed replay baseline: [`reference_disclosure_audit.json`](reference_disclosure_audit.json)
- Input package: [`dataset/formalization_inputs/models/`](../../dataset/formalization_inputs/models/)
- Integrity manifest: [`dataset/SHA256SUMS`](../../dataset/SHA256SUMS)
- Reference sources: [`sources/graus/reference_models/`](../../sources/graus/reference_models/), [`dataset/private/benchmark/converted_models/`](../../dataset/private/benchmark/converted_models/), [`rgsa/compression_v5/graphs/`](../../rgsa/compression_v5/graphs/)

## Limitations

The result concerns the tested artifact boundary, not the legal correctness, semantic completeness, or behavioral sufficiency of the inputs. The legal corpus and adaptation instructions intentionally encode reference-derived normative behaviour; permitted descriptions can convey enough information to reconstruct portions of a reference model without reproducing its implementation. Lexical and structural screening cannot exclude all paraphrased, indirect, obfuscated, or alternative representations of reference logic. This audit is therefore not a general proof of absence of semantic leakage. It also does not test the actual runtime input boundary of future formalization strategies. Since the repository is public, directory names such as `private` are classifications rather than access controls: the formalizer must be restricted to the three permitted files for its assigned model, with no access to the private reference/audit data or unrestricted repository retrieval during generation.

**Conclusion:** exhaustive file-level structural and lexical screening of the 243 frozen JSON artifacts, followed by contextual review of all flagged matches, found no direct implementation or evaluation-data disclosure under the specified checks. The audit did not require changes to the frozen inputs.
