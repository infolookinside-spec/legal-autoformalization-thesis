> v3.8.24: 9,198 records, including 810 active national definitions and 1,229 historical definition candidates. Exact current definition retrieval in RGSA searches all active sources. The supplied index is ready to use. See ../README_v3824_global_definition_resolution.md.

> v3.8.18: 8,984 records, including 1,229 historical definition candidates valid on 2023-12-31. Ordinary ALL excludes historical records; opt in with `HISTORICAL_DEFINITIONS` or `HIST:<BWBR>`. The included index needs no rebuild. See ../README_v3818_historical_definitions.md. After rebuilding the active index, run `python historical_definitions.py --root .` from the RGSA root to append historical definitions.

> v3.8.12: 7,755 records including 596 individually addressable national definitions extracted from frozen RTF appendices. New definitions require deferred verification. See ../README_v3812_definition_retrieval_cache.md.

# RGSA lexical legal-source discovery — prototype for v3.8.8

This standalone component indexes seven operator-supplied BWB RTF snapshots valid on 2024-01-01 plus the existing RGSA municipal article/definition catalogue. It does not change RGSA v3.8.7 or its source-verification policy. No embeddings, external search service, or API calls are used.

## Run

Python 3 with SQLite FTS5 (standard Python sqlite3 module). The supplied index is ready to query:

```sh
python search_laws.py 'rapport geluidonderzoek verstrekt' --law OP --limit 10
python search_laws.py 'algemene aanvraagvereisten beschrijving activiteit' --law Or
python search_laws.py --law Or --article 7.3
```

Omit `--law` to search all eight sources. Law filters: OP, Awb, Ow, Ob, Bbl, Bkl, Bal, Or. Results are ranked with SQLite FTS5 BM25 (heading weighted 4, context 0.5, body 1); words are OR-combined, with no automatic synonym or stemming expansion. Exact lookup is separate.

To rebuild, install `unrtf` (e.g. `sudo apt install unrtf`) and run with the original uploaded archive and RGSA's `prepared/source_catalog.json`:

```sh
python build_search.py BWBR00.zip /path/to/rgsa/prepared/source_catalog.json rebuilt.sqlite
```

The archive is included unchanged. The manifest contains hashes of the raw national sources and municipal catalogue. RTF heading style markers, rather than a plain-text regex alone, identify articles and section boundaries. Appendix/section text is indexed in bounded overlapping blocks; article records retain their extracted body. The municipality index contains existing article/definition records only. The national snapshot effective date is checked against the embedded RTF header. National RTF extraction is not independently verified against official XML; images, formulas and table structures can be lost. Do not use extracted text as automatically approved legal evidence.

## Integration contract for future RGSA revision

When unresolved material gaps remain after ordinary source resolution, generate a small number of Dutch keyword queries based on the legal question. Search the originating act first, then relevant national acts, with a bounded candidate limit. Return candidates with legal address, heading, provenance and extracted text. Resolve candidates against verified source records or verify the precise provision and historical version before permitting its inclusion. Re-map affected targets and independently review applicability and sufficiency. Never bypass the existing eligibility gate. The supplied index is a separate read-only discovery resource; its presence does not change model-specific source scope or confer verification status. No end-to-end LLM/API integration has been performed.

`retrieval_checks.json` documents hand-designed diagnostic queries, not an autonomous source-discovery benchmark. The original gaps remain unresolved until mapping review confirms otherwise.
