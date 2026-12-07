"""Reclassify the reviewed per-model graph with document-boundary semantics.
Primary Graus corpus and explicit DMN/STTR citations seed L0. Follow only one hop from primary seeds. Both internal and external targets are terminal.
All historical edges retained as evidence, not silently deleted from the archive.
This operates on curated evidence, not a new exhaustive extraction of legal citations.
"""


def doc(k,c):return c[k].get('document_id') or 'Op:gm0384'


def addressable(k,cat):
    return cat[k]['kind'] in ('Artikel','Bijlage','Tabel')


def close(seeds,edges,cat):
    """One hop only from independently established primary sources."""
    seeds={k for k in seeds if addressable(k,cat)}
    l0=set(seeds); l1=set()
    for e in edges:
        t=e.get('target_id')
        if not t or not addressable(t,cat): continue
        for p in set(e['effective_source_roots'])&seeds:
            (l0 if doc(p,cat)==doc(t,cat) else l1).add(t)
    return l0,l1-l0
