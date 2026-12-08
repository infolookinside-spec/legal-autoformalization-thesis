"""Deterministic, target-scoped mixed retrieval for the joint v5 registry.
All admitted records are literal catalogue records; a retrieval receipt is not a
legal finding. Replay uses the same resolver and compares the entire receipt.
"""
from __future__ import annotations
import copy
import validation as validation
from dataclasses import replace
import runtime, legal_grounding, joint_grounding as joint
import unified_retrieval as ur
import source_policy as scope
import search_address as addresses
import source_view as source_view
import temporal_resolution as temporal

require=joint.require


def address(q,ctx):
    """Deduplicate by canonical address, not the wording of the request reason."""
    return addresses.request_key(q,ctx)


def resolve_round(ctx,requests,history,catalog,stage):
    require(stage in ('INITIAL','REVIEWER'),'Invalid retrieval phase')
    reverse={v:k for k,v in ctx.source_aliases.items()}; base=ctx.canonical_sources
    old={k:q for e in history for k,q in e['requests'].items()}
    # The complete catalogue alias map is never disclosed. Only scoped aliases,
    # delivered sources and explicitly deferred candidates enter the working map.
    full_alias=catalog.aliases(legal_grounding.alias_map(ctx.scoped_local,ctx.scoped_external,{}))
    known=copy.deepcopy(ctx.source_aliases); prepared={}; skipped=[]
    for request in requests:
        q=addresses.normalize(request,ctx);q['source_ids']=[reverse[x] for x in q['source_ids']]
        key=address(q,ctx)
        # Authorization is checked before grouping or consulting cached results.
        # In particular, a deferred candidate must have been disclosed for all
        # requesting targets. Repetition never creates new search permissions.
        try:
            if q['request_type']=='KEYWORD_SEARCH':
                _,record=addresses.keyword_request(q)
            else:
                record={**q,'request_id':key,'retrieval_status':'PENDING','retrieved_ids':[]}
                if q['request_type']=='DIRECT_LOOKUP' and q['source_ids']:
                    deferred=ur.deferred_lookup({**q,'document':'indexed_alias','query':'Exact indexed source'}, {'requests':old})
                    if deferred:
                        require(q['paragraph'] is None,'Deferred candidates must be retrieved by exact alias without a paragraph selector')
                        _,d=deferred
                        record.update(candidate_lookup=True,candidate_parent_request_ids=d['candidate_parent_request_ids'])
                    else:
                        require(set(q['source_ids'])<=set(ctx.scoped_local)|set(ctx.scoped_external),'Direct lookup outside independently scoped law or target-authorized deferred candidates')
        except validation.VALIDATION_ERRORS as e:
            skipped.append({'request_type':q['request_type'],'target_keys':q['target_keys'],'reason':q['reason'],'status':'REQUEST_REJECTED','description':str(e),'retrieved_ids':[],'address':key})
            continue
        if key in old and q['request_type']!='DEFINITION_LOOKUP':
            prior=old[key]
            # Text already in the working pool can be inspected; do not copy
            # deferred candidate permissions from a different target.
            skipped.append({'request_type':q['request_type'],'target_keys':q['target_keys'],'reason':q['reason'],'status':'ALREADY_SEARCHED','previous_status':prior['retrieval_status'],'retrieved_ids':list(prior['retrieved_ids']),'address':key,**{k:q[k] for k in ('document','article','paragraph','term','query','direction') if k in q}})
            continue
        questions=[{'target_key':k,'reason':q['reason']} for k in q['target_keys']]
        if key in prepared:
            prior=prepared[key]
            prior['target_keys']=sorted(set(prior['target_keys'])|set(q['target_keys']))
            prior['target_questions']=list({runtime.canonical(v):v for v in [*prior['target_questions'],*questions]}.values())
            if record.get('candidate_lookup'):
                require(prior.get('candidate_lookup'),'Incompatible deferred address grouping')
                prior['candidate_parent_request_ids']=sorted(set(prior['candidate_parent_request_ids'])|set(record['candidate_parent_request_ids']))
            continue
        record['target_keys']=q['target_keys'];record['target_questions']=questions
        prepared[key]=record
    added={}
    # Exact direct/linked articles first: a definition in a historical edition
    # may become admissible if this round retrieves its explicit current anchor.
    for q in prepared.values():
        if q['request_type']=='DIRECT_LOOKUP' and not ur.is_candidate_request(q):
            added.update(addresses.direct(q,ctx,catalog,{**base,**added}))
    ordinary={k:q for k,q in prepared.items() if q['request_type']=='REFERENCE_LOOKUP'}
    delta,_=legal_grounding.resolve_requests({'requests':ordinary},ctx.scoped_local,ctx.scoped_external,{**base,**added},scope=ctx.scope);added.update(delta)
    for key,q in list(prepared.items()):
        if q['request_type']=='DEFINITION_LOOKUP':
            if key in old and not (set(addresses.historical_anchors(q,catalog,{**base,**added}))-set(old[key].get('historical_anchor_source_ids',[]))):
                prior=old[key]
                skipped.append({'request_type':q['request_type'],'target_keys':q['target_keys'],'reason':q['reason'],'status':'ALREADY_SEARCHED','previous_status':prior['retrieval_status'],'retrieved_ids':list(prior['retrieved_ids']),'address':key,**{k:q[k] for k in ('document','term')}})
                del prepared[key]
                continue
            added.update(addresses.definition(q,catalog,{**base,**added}))
    before_keyword={**base,**added};delta,_,used=ur.resolve_keywords(prepared,before_keyword,temporal.ActiveKeywordCatalog(catalog));added.update(delta)
    require(all(q['retrieval_status']!='PENDING' for q in prepared.values()),'Unresolved operational request')
    require(all(temporal.active(v) or temporal.definition_only(v) and any(q['request_type']=='DEFINITION_LOOKUP' and s in q['retrieved_ids'] for q in prepared.values()) for s,v in added.items()),'Old-law records are restricted to exact definition retrieval')
    require(all(s not in base or runtime.digest(v)==runtime.digest(base[s]) for s,v in added.items()),'Retrieved evidence changed an existing literal record')
    added={s:v for s,v in added.items() if s not in base}
    actual={**base,**added}
    require(all(s in catalog.records and runtime.digest(v)==runtime.digest(catalog.records[s]) for s,v in actual.items()),'Retrieved literal record differs from catalogue')
    scoped={s:v for s,v in actual.items() if s in ctx.scope['source_fingerprints']};scope.verify_used(ctx.scope,scoped,{})
    retrieved={s for q in prepared.values() for s in q['retrieved_ids']}
    require(set(added)<=retrieved and retrieved<=set(actual),'Unattributed or missing retrieved evidence')
    deferred={x['source_id'] for q in prepared.values() for x in q.get('candidate_results',[]) if x['status']=='DEFERRED_TEXT_BUDGET'}
    old_deferred={(x['source_id'],k) for q in old.values() for x in q.get('candidate_results',[]) if x['status']=='DEFERRED_TEXT_BUDGET' for k in q['target_keys']}
    new_deferred={(x['source_id'],k) for q in prepared.values() for x in q.get('candidate_results',[]) if x['status']=='DEFERRED_TEXT_BUDGET' for k in q['target_keys']}-old_deferred
    reassessment_keys=sorted({k for q in prepared.values() if set(q['retrieved_ids'])&set(added) for k in q['target_keys']}|{k for _,k in new_deferred})
    for sid in sorted(set(actual)|deferred):known[sid]=full_alias[sid]
    require(len(known)==len(set(known.values())),'Source alias collision')
    source_records=source_view.compact_sources(actual,known)
    corpus=legal_grounding.legal_projection({'model_id':ctx.plan['model_id'],'source_decisions':[{'source_id':k,'decision':'INCLUDE'} for k in sorted(actual)]},actual,ctx.original_pkg)
    evidence={**ctx.evidence,'legal_corpus':legal_grounding.convert_refs(corpus,known)}
    receipt={'stage':stage,'round':len(history)+1,'requests':prepared,'skipped_requests':skipped,'reassessment_target_keys':reassessment_keys,'added_source_ids':sorted(added),'keyword_input_source_ids':sorted(before_keyword),'keyword_text_bytes':used,'working_source_fingerprints':{k:runtime.digest(v) for k,v in sorted(actual.items())},'deferred_source_ids':sorted(deferred)}
    # No executed request and no new permissions: keep the exact context identity.
    # Its skipped-request diagnostics are still bound by the execution journal.
    if not prepared:return ctx,receipt
    result=replace(ctx,source_aliases=known,sources={known[k]:v for k,v in actual.items()},canonical_sources=actual,source_records=source_records,evidence=evidence,binding_sha256=runtime.digest({'previous_context':ctx.binding_sha256,'retrieval':receipt,'aliases':known}))
    return result,receipt


def public_status(status):
    if status in ('RESOLVED','CANDIDATES_DEFERRED'):return 'FOUND'
    if status in ('OUTSIDE_SCOPE','REQUEST_REJECTED'):return 'OUTSIDE_SCOPE'
    if status=='ALREADY_SEARCHED':return status
    return 'NOT_FOUND'


def feedback(ctx,history,assigned):
    """Private compact operational feedback. No claim that an unsuccessful lookup proves absence of law."""
    aliases=ctx.source_aliases;selected=set(assigned);rows=[]
    for event in history:
        for q in event['requests'].values():
            if not selected.intersection(q['target_keys']):continue
            row={'request_type':q['request_type'],'target_keys':q['target_keys'],'reason':q['reason'],'status':public_status(q['retrieval_status']),'retrieved_source_ids':[aliases[s] for s in q['retrieved_ids']]}
            for k in ('document','article','paragraph','term','query','direction','available_fragments'):
                if k in q:row[k]=copy.deepcopy(q[k])
            if q.get('matched_ids'):row['matched_source_ids']=[aliases[s] for s in q['matched_ids']]
            if q['retrieval_status'] in ('FRAGMENT_NOT_FOUND','FRAGMENT_UNRESOLVED'):row['detail']=q['retrieval_status']
            if q.get('source_ids'):row['requested_source_ids']=[aliases[s] for s in q['source_ids']]
            if q.get('candidate_results'):
                row['candidates']=[{**x,'source_id':aliases[x['source_id']]} for x in q['candidate_results']]
            rows.append(row)
        for q in event.get('skipped_requests',[]):
            if selected.intersection(q['target_keys']):
                rows.append({**{k:v for k,v in q.items() if k not in ('retrieved_ids','address','previous_status','status')},'status':public_status(q['status']),**({'previous_status':public_status(q['previous_status'])} if 'previous_status' in q else {}),'retrieved_source_ids':[aliases[s] for s in q['retrieved_ids']]})
    return source_view.disclose({'kind':'SOURCE_ASSESSMENT_REQUIRED','description':'Assess returned literal source records and failed/deferred requests. A failed lookup does not prove that no applicable law exists. Do not repeat an executed identical lookup. Use deferred candidate aliases only for the previously assigned targets.','requests':rows})
