"""Deterministic mixed retrieval: one round, no LLM screening.
Lexical hits are private candidates; only a reviewed basis enters the corpus.
"""
import copy
import runtime
import keyword_resolution as kw

MAX_REQUESTS=12
MAX_KEYWORD_BYTES=100000
POLICY='RGSA_V4_UNIFIED_RETRIEVAL_GLOBAL_REVIEW'


def check(ok,msg):
    if not ok:raise ValueError(msg)


def keyword_request(q):
    check(q['document'] in (*kw.SEARCH_LAWS,'ALL'),'Unknown keyword catalogue selector')
    check(not q['source_ids'] and isinstance(q['query'],str) and 1<=len(q['query'])<=240 and 1<=len(kw.words(q['query']).split())<=18,'Invalid keyword query')
    key=runtime.digest(['KEYWORD_SEARCH',q['document'],kw.words(q['query'])])[:16]
    return key,{'request_id':key,'request_type':'KEYWORD_SEARCH','document':q['document'],'query':q['query'],'reason':q['reason'],'source_ids':[],'retrieval_status':'PENDING','retrieved_ids':[]}


def is_candidate_request(q):
    return q.get('request_type')=='KEYWORD_SEARCH' or q.get('candidate_lookup') is True


def deferred_lookup(q,reg):
    """Authorize exact retrieval only for disclosed, target-local deferred roots."""
    if q.get('request_type')!='DIRECT_LOOKUP' or not q.get('source_ids'):return None
    parents={}
    requested=set(q['source_ids']);targets=set(q['target_keys'])
    for key,prior in reg['requests'].items():
        deferred={x['source_id'] for x in prior.get('candidate_results',[]) if x['status']=='DEFERRED_TEXT_BUDGET'}
        if targets<={x['target_key'] for x in prior.get('target_questions',[])}:
            for sid in requested&deferred:parents.setdefault(sid,key)
    if not parents:return None
    check(set(parents)==requested,'Split deferred candidate lookup from other exact addresses')
    key=runtime.digest(['DEFERRED_CANDIDATE_LOOKUP',sorted(requested)])[:16]
    return key,{'request_id':key,'request_type':'DIRECT_LOOKUP','candidate_lookup':True,'candidate_parent_request_ids':sorted(set(parents.values())),
                'source_ids':sorted(requested),'document':q['document'],'query':q['query'],'reason':q['reason'],
                'retrieval_status':'PENDING','retrieved_ids':[]}


def resolve_keywords(requests,sources,catalog):
    """Return complete addressable candidates, bounded by unique new text bytes.
    No relevance judgement, no truncated text, no unrecorded search result.
    """
    added={};resolved=[];used=0
    for key,q in sorted(requests.items(),key=lambda item:(not item[1].get('candidate_lookup'),item[0])):
        if not is_candidate_request(q) or q.get('retrieval_status')!='PENDING':continue
        if q.get('candidate_lookup'):
            hits=[{'source_id':sid,'heading':catalog.records[sid].get('heading',''),'rank':i} for i,sid in enumerate(q['source_ids'],1)]
        else:hits=catalog.hits({'law':q['document'],'query':q['query']})
        matched=[];ids=set();delivery=[]
        for hit in hits:
            sid=hit['source_id'];root_ids=catalog.roots[sid]
            new=[s for s in root_ids if s not in sources and s not in added]
            size=sum(len(catalog.records[s]['text'].encode('utf-8')) for s in new)
            if used+size>MAX_KEYWORD_BYTES:
                delivery.append({'source_id':sid,'heading':hit['heading'],'rank':hit['rank'],'status':'DEFERRED_TEXT_BUDGET'});continue
            used+=size;added.update({s:catalog.records[s] for s in new});matched.append(sid);ids.update(root_ids)
            delivery.append({'source_id':sid,'heading':hit['heading'],'rank':hit['rank'],'status':'RETURNED'})
        status='RESOLVED' if ids else 'CANDIDATES_DEFERRED' if hits else 'NO_KEYWORD_MATCHES'
        q.update(candidate_results=delivery,matched_ids=matched,retrieved_ids=sorted(ids),retrieval_status=status,
                 verification_status=('VERIFIED' if all(catalog.records[s].get('verification_status')=='VERIFIED' for s in ids) else 'UNVERIFIED') if ids else 'NOT_ASSESSED')
        if ids:resolved.append(key)
    return added,resolved,used


def verify_keyword_sources(reg,sources,catalog,replay=False):
    """Replay every mixed-round lexical receipt from recorded pre-search scope.
    Check actual full-text records before permitting any extra-catalogue evidence.
    """
    authorized={};seen=set()
    for event in reg.get('source_retrieval_rounds',[]):
        keys=event.get('keyword_request_ids',[])
        check(keys==sorted(set(keys)) and set(keys)<=set(event['request_ids']) and not seen.intersection(keys),'Invalid unified keyword round')
        earlier=set(seen)
        seen.update(keys)
        if not keys:continue
        before=event['keyword_input_source_ids'];check(before==sorted(set(before)) and set(before)<=set(sources),'Invalid pre-keyword source scope')
        records={k:reg['requests'][k] for k in keys}
        check(all(is_candidate_request(q) and q['retrieval_status'] not in ('PENDING','SOURCE_BUDGET_EXHAUSTED') for q in records.values()),'Invalid keyword result')
        for q in records.values():
            if q.get('candidate_lookup'):
                parents=q['candidate_parent_request_ids'];check(parents and set(parents)<=earlier,'Deferred lookup lacks prior discovery receipt')
                for question in q['target_questions']:
                    k=question['target_key'];allowed={x['source_id'] for parent in parents for x in reg['requests'][parent].get('candidate_results',[]) if x['status']=='DEFERRED_TEXT_BUDGET' and any(v['target_key']==k for v in reg['requests'][parent]['target_questions'])}
                    check(set(q['source_ids'])<=allowed,'Deferred lookup outside target-local discovery scope')
        if replay:
            pending={k:{**copy.deepcopy(q),'retrieval_status':'PENDING','retrieved_ids':[]} for k,q in records.items()}
            _,_,used=resolve_keywords(pending,{s:sources[s] for s in before},catalog)
            check(pending==records and used==event['keyword_text_bytes'],'Keyword candidate receipt changed')
        for q in records.values():
            check(set(q['matched_ids'])=={x['source_id'] for x in q['candidate_results'] if x['status']=='RETURNED'},'Keyword delivery mismatch')
            expected={s for root in q['matched_ids'] for s in catalog.roots[root]}
            check(expected==set(q['retrieved_ids']) and expected<=set(sources),'Keyword source neighborhood changed')
            authorized.update({sid:catalog.records[sid] for sid in expected})
    actual={k for k,q in reg['requests'].items() if is_candidate_request(q) and q.get('retrieval_status') not in ('PENDING','SOURCE_BUDGET_EXHAUSTED')}
    check(actual==seen,'Keyword request missing unified receipt')
    return authorized
