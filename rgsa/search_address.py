"""Date-free structured retrieval addresses; no extraction from request prose.

Use the existing independently scoped article catalogue and the exact definition
indices. A request never authorizes a new article outside the prior scope, and
historical definitions may be discovered for terminology; only current-law
incorporation allows their retention as operative legal evidence.
"""
from __future__ import annotations
import copy
import re
import active_definitions as ad
import historical_definitions as hd
import legal_grounding, runtime
import temporal_resolution as temporal

LOCAL='CVDR900076'
ARTICLE=re.compile(r'\d+[a-z]?(?:[.:]\d+[a-z]?)*',re.I)


def require(ok,message):
    if not ok:raise ValueError(message)


def canonical_document(value,ctx):
    require(isinstance(value,str) and value.strip(),'A specific legal act or ALL is required')
    d=ad.norm(value)
    if d=='all':return 'ALL'
    law=ad.law_for(value)
    if law:return ad.DOCUMENTS[law][0]
    historical=hd.requested_document(value)
    if historical:return historical
    # Non-core acts are resolved against the independently scoped catalogue.
    matches={v.get('document_id') for v in ctx.scoped_external.values()
             if v.get('document_id') and d in {ad.norm(x) for x in (v.get('document_id'),v.get('document_title'),v.get('document_abbreviation')) if isinstance(x,str) and x}}
    require(len(matches)<=1,'Ambiguous document name; use document ID')
    if matches:return next(iter(matches))
    # Accept an exact ID even if outside this model's scope; report that as a
    # search result, not a reason to discard the associated mapping records.
    if re.fullmatch(r'(?:BWBR|CVDR)\d+',value.strip(),re.I):return value.strip().upper()
    return d


def normalize(q,ctx):
    """Normalize the explicit fields, not free-text queries or reasons."""
    q=copy.deepcopy(q);kind=q['request_type']
    common={'request_type','target_keys','source_ids','reason'}
    if kind=='DIRECT_LOOKUP':
        require(set(q)==common|{'document','article','paragraph'},'DIRECT_LOOKUP requires document, article and paragraph fields only')
        paragraph=q['paragraph']
        if paragraph is not None:
            require((type(paragraph) is int and paragraph>0) or (isinstance(paragraph,str) and re.fullmatch(r'[1-9]\d*',paragraph)),'paragraph must be one positive integer or null')
            q['paragraph']=int(paragraph)
        if q['source_ids']:
            require(q['document'] is None and q['article'] is None,'Indexed source aliases already identify the address; set document and article to null')
            require(paragraph is None or len(q['source_ids'])==1,'A paragraph selector needs exactly one source alias')
        else:
            q['document']=canonical_document(q['document'],ctx)
            require(q['document']!='ALL','Article lookup requires a single act')
            require(isinstance(q['article'],str) and ARTICLE.fullmatch(q['article'].strip()),'article must be the exact article number, without heading or references')
            q['article']=q['article'].strip().casefold()
        return q
    if kind=='DEFINITION_LOOKUP':
        require(set(q)==common|{'document','term'},'DEFINITION_LOOKUP requires document and term fields only')
        require(not q['source_ids'],'Definition lookup uses an exact term, not source aliases')
        require(isinstance(q['term'],str) and ad.norm(q['term']) and len(q['term'])<=200,'term must be an exact nonempty legal concept (max 200 characters)')
        q['term']=ad.norm(q['term']);q['document']=canonical_document(q['document'],ctx)
        return q
    return q


def article_number(sid,record):
    if record.get('article_number') is not None:return str(record['article_number']).casefold()
    m=re.search(r'__art_([^_]+)$',sid)
    return m[1].casefold() if m else None


def matching_articles(q,records):
    """Find exact numbered articles in the requested act and active legal pool only."""
    def in_document(s,v):
        if q['document']==LOCAL:
            return v.get('document_id')==LOCAL or (LOCAL in v.get('version','') and '__art_' in s)
        return v.get('document_id')==q['document']
    return sorted(s for s,v in records.items() if v.get('kind')=='Artikel'
                  and in_document(s,v) and article_number(s,v)==q['article']
                  and temporal.active(v))


def roots(q,ctx):
    """Exact address roots; never extract other numbers from headings."""
    if q['source_ids']:return sorted(q['source_ids'])
    cat=ctx.scoped_local if q['document']==LOCAL else ctx.scoped_external
    return matching_articles(q,cat)


def address(q,ctx):
    if q['request_type']=='DEFINITION_LOOKUP':
        return runtime.digest(['DEFINITION_LOOKUP',q['document'],q['term']])
    if q['request_type']=='DIRECT_LOOKUP':
        found=roots(q,ctx)
        if q['source_ids'] or len(found)==1:
            # Textual article address and its indexed alias collapse to one key.
            return runtime.digest(['DIRECT_LOOKUP','SOURCE_IDS',found,q['paragraph']])
        return runtime.digest(['DIRECT_LOOKUP',q['document'],q['article'],q['paragraph']])
    raise ValueError('Not a structured address')


def direct(q,ctx,catalog,known):
    """Deliver one exact scoped article (or indexed roots), with legal context.

    For a numbered paragraph the matched ID is the exact paragraph. Return its
    subtree and the full containing article as literal context, not unrelated
    sibling fragments as independent records or a neighbouring article.
    """
    cat={**ctx.scoped_local,**ctx.scoped_external};ids=roots(q,ctx)
    def fail(status):
        q.update(retrieval_status=status,retrieved_ids=[],matched_ids=[])
        return {}
    if not ids:
        return fail('OUTSIDE_SCOPE' if matching_articles(q,catalog.records) else 'ARTICLE_NOT_FOUND')
    if any(s not in cat or not temporal.active(cat[s]) for s in ids):return fail('OUTSIDE_SCOPE')
    if not q['source_ids'] and len(ids)!=1:return fail('AMBIGUOUS_EDITION')
    if q['paragraph'] is not None:
        if len(ids)!=1:return fail('FRAGMENT_UNRESOLVED')
        sid=ids[0];root=cat[sid].get('article_id') or sid
        if root not in cat or cat[root].get('kind')!='Artikel':return fail('FRAGMENT_UNRESOLVED')
        parts=legal_grounding.paragraph_records(root,cat);q['available_fragments']=sorted(parts,key=int)
        part=parts.get(str(q['paragraph']),[])
        if len(part)!=1:return fail('FRAGMENT_NOT_FOUND' if parts else 'FRAGMENT_UNRESOLVED')
        ids=part
    # Preserve the original hard limit on individual addressable records.
    if any(len(cat[s]['text'])>100000 for s in ids):return fail('REQUIRES_SEGMENTATION')
    retrieved=set()
    for sid in ids:
        root=cat[sid].get('article_id') or sid
        if root not in cat:root=sid
        if q['paragraph'] is None:
            retrieved.update(s for s,v in cat.items() if s==root or root in v.get('parent_ids',[]))
        else:
            retrieved.update(s for s,v in cat.items() if s==sid or sid in v.get('parent_ids',[]))
            retrieved.add(root)
            # Preserve structural ancestors within the containing article.
            retrieved.update(s for s in cat[sid].get('parent_ids',[]) if s in cat and (s==root or root in cat[s].get('parent_ids',[])))
        retrieved.add(sid)
    q.update(matched_ids=sorted(ids),retrieved_ids=sorted(retrieved),retrieval_status='RESOLVED')
    return {s:cat[s] for s in sorted(retrieved) if s not in known}


def historical_candidates(q,catalog,known):
    """Strict act or ALL, plus explicit current-law links across acts."""
    scoped={s:v for s,v in known.items() if temporal.active(v) and
            (q['document']=='ALL' or v.get('document_id')==q['document'] or
             q['document']==LOCAL and LOCAL in (v.get('version') or ''))}
    candidates={}
    for sid in catalog.historical_by_term.get(q['term'],()):
        v=catalog.records[sid]
        if not temporal.definition_only(v):continue
        # When the requested act is historical, its exact definitions are
        # candidates; their incorporating active anchors can be in any act.
        same=q['document']=='ALL' or v['document_id']==q['document']
        links=temporal.anchors(v,known if same else scoped)
        if same or links:candidates[sid]=links
    return candidates


def historical_anchors(q,catalog,known):
    if q['request_type']!='DEFINITION_LOOKUP':return []
    return sorted({a for links in historical_candidates(q,catalog,known).values() for a in links})


def definition(q,catalog,known):
    """Current exact definition first; historic exact term fallback, not old rules.

    Same-act/ALL fallback may disclose an unincorporated historical definition
    as terminology context. Only an explicit current anchor permits normative
    retention; the freeze independently enforces this distinction.
    """
    term=q['term'];doc=q['document'];ids=[];links=[]
    law='ALL' if doc=='ALL' else ad.law_for(doc)
    if law:
        ids=list(dict.fromkeys(e['source_id'] for e in catalog.definitions.entries_for(law,term)
                               if temporal.active(catalog.records[e['source_id']])))
        seen=set(ids)
        for sid in ids:
            other=[s for s in catalog.definitions.references.get(sid,()) if temporal.active(catalog.records[s])]
            if other:links.append({'source_id':sid,'source_ids':other})
            for dest in other:
                if dest not in seen:seen.add(dest);ids.append(dest)
    candidates=historical_candidates(q,catalog,{**known,**{s:catalog.records[s] for s in ids}})
    # With current definitions available, old versions are not alternate law;
    # only explicitly incorporated ones are returned in addition.
    hist=sorted(s for s,anchors in candidates.items() if anchors or not ids)
    ids.extend(hist)
    anchors=sorted({a for s in hist for a in candidates[s]})
    q.update(definition_term=term,definition_reference_links=links,
             historical_anchor_source_ids=anchors,matched_ids=ids,retrieved_ids=ids,
             retrieval_status='RESOLVED' if ids else 'DEFINITION_NOT_FOUND')
    return {s:catalog.records[s] for s in ids if s not in known}


def keyword_request(q):
    import unified_retrieval as ur
    import keyword_resolution as kw
    require(q['document'] in (*kw.LAWS,'ALL'),'Keyword search is restricted to the active legal pool; use DEFINITION_LOOKUP for concepts')
    return ur.keyword_request(q)


def request_key(q,ctx):
    """One canonical address budget for both collection and execution."""
    kind=q['request_type']
    if kind=='REFERENCE_LOOKUP':return runtime.digest([kind,sorted(q['source_ids']),q['direction']])
    if kind=='KEYWORD_SEARCH':
        return keyword_request(q)[0]
    return address(q,ctx)
