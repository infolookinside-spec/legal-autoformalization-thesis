# Lexical legal-source discovery

The frozen SQLite FTS5 index includes active legislative articles and definitions and historical definition candidates. It is a discovery resource, not authority to include an unverified provision. The original national RTF archive and index manifest preserve source hashes. Ordinary searches exclude historical definitions unless explicitly requested.

From the repository root, use the active runtime search CLI, for example:

```sh
python rgsa/search_laws.py 'rapport geluidonderzoek verstrekt' --law OP --limit 10
```

`rgsa/build_search.py` and `rgsa/historical_definitions.py` retain the deterministic RTF extraction tools. Rebuilding the index requires `unrtf`; use a separate work copy. The supplied index is already complete and verified for this experiment. Exact source and scope verification remains necessary before a discovered candidate can be used.
