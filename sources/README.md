# Canonical source collection

`graus/` contains the exact 98 original DMN XML files, relevant source indexes, legal XML, prepared packages and original attribution/license. `legislation/` contains the retained national legislation catalogue and earlier review evidence; `historical/` contains separately dated sources. `keyword_index/` provides the frozen SQLite discovery index and original national RTF archive. `verification/` contains the evidence used to verify extraction, source structure and temporal alignment. `source_policy.json` is the active source policy.

Identical files are represented by a canonical physical file and relative symbolic links where old provenance paths are needed. `../provenance/source_deduplication.json` records the aliases and original hashes. Legal sources with distinct contents or dates are never merged. Model-specific frozen legal corpora remain self-contained and unchanged.

The supplied catalogue is ready for use. Source extraction and verification involved manual and automated steps, and the complete original acquisition workflow is not part of the current runtime. Do not replace verified legal text or historical evidence automatically with current online versions.
