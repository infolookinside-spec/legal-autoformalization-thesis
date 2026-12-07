"""Private legal-time boundary for the frozen Graus reference regime.

This policy is independent of technical text verification. The current pool
starts on 2024-01-01. The listed older consolidations are already established
as continuing acts in the frozen v362 catalogue, not superseded historical
versions. Historical definitions are the only old-law discovery partition.
No legal dates are inferred by the LLM or read from request prose.
"""
from __future__ import annotations
import re
import historical_definitions as hd

REFERENCE_DATE='2024-01-01'
# Explicit continuing consolidations from the existing reference-date source
# inventory: national accreditation act and EU primary/secondary legislation.
# Never extend this exception on the strength of a technical verification grade.
CONTINUING_CONSOLIDATIONS=frozenset({
    ('BWBR0026591','2019-01-01'),
    ('12016E/TXT','2020-03-01'),
    ('32018L1972','2018-12-17'),
    ('02008L0050-20150918','2015-09-18'),
    ('01989L0391-20081211','2008-12-11'),
})


def edition(record):
    v=record.get('version_date')
    if v is not None:return v
    m=re.search(r'(\d{4}-\d{2}-\d{2})$',record.get('version') or '')
    return m[1] if m else None


def definition_only(record):
    return (hd.is_historical(record) and record.get('kind')=='Begrip'
            and bool(record.get('definition_term')))


def active(record):
    """Eligible active snapshot, not an opinion on relevance to a rule."""
    if record.get('permitted_use')=='DEFINITION_ONLY':return False
    d=edition(record)
    if not isinstance(d,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',d):return False
    if d>=REFERENCE_DATE:return True
    return (record.get('document_id'),d) in CONTINUING_CONSOLIDATIONS


def admissible(record):
    return active(record) or definition_only(record)


def scoped_pool(local,external,initial,scope):
    """Narrow the existing independently established scope, never expand it.

    Original scope fingerprints are retained privately for provenance checking.
    Only eligible active sources enter initial law and directional lookup roots.
    """
    local={k:v for k,v in local.items() if active(v)}
    external={k:v for k,v in external.items() if active(v)}
    allowed=set(local)|set(external)
    excluded=sorted(set(scope['allowed_source_ids'])-allowed)
    initial={k:v for k,v in initial.items() if k in allowed}
    graph={k:{d:[s for s in ids if s in allowed] for d,ids in edges.items()}
           for k,edges in scope['reference_lookup_graph'].items() if k in allowed}
    scope={**scope,'reference_lookup_graph':graph,
           'v50_temporal_excluded_source_ids':excluded}
    return local,external,initial,scope


def anchors(definition,sources):
    return hd.anchors(definition,{k:v for k,v in sources.items() if active(v)})


class ActiveKeywordCatalog:
    """v5-only restriction on lexical/deferred retrieval; legacy APIs unchanged."""
    def __init__(self,catalog):
        self.catalog=catalog
        self.records=catalog.records
        self.roots={s:tuple(ids) for s,ids in catalog.roots.items()
                    if all(active(catalog.records[k]) for k in ids)}
    def hits(self,query):
        return [v for v in self.catalog.hits(query) if v['source_id'] in self.roots]
