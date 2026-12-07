"""Registry-first RGSA. Model-scoped retrieval; independent pre-assembly review.

No LLM Assembly. Public projections are generated only from an approved registry.
The old rgsa.py audit remains available solely for historical reproducibility.
"""
import collections, copy, json, re, types, shutil
from pathlib import Path
import runtime, mapping_refinement, modular_review, contract_v351, semantic_alignment, fixed_inputs, keyword_resolution, source_verification, reference_input_behavior as input_behavior
import reference_input_encoding as input_encoding
import reference_input_domain as input_domain
import reachability_projection
import historical_definitions as hd
import wire_protocol
import unified_retrieval as ur
import structural_pruning as sp
import bounded_grounding as bg

POLICY = 'RGSA_V411_SEMANTICS_BEFORE_ADAPTATION'
# Historical v4.0 receipts use this budget; no live referral resolver exists.
ADAPTATION_REVIEW_ROLE = 'adaptation_review'
RESIDUAL_ROLE = 'residual_mismatch_resolution'
REFERRAL_ROLE = 'semantic_referral_resolver'  # historical role name only
ASSESSMENTS = {'SUPPORTED','LEGAL_MISMATCH','SOURCE_GAP','UNRESOLVED','NON_NORMATIVE'}
# Issue categories diagnose defects; they are not record states or permissions.
ISSUE_KINDS = {'LEGAL_MISMATCH','SOURCE_GAP','UNRESOLVED','SEMANTIC_MISMATCH','EVIDENCE_RETENTION','ADAPTATION_REQUIRED','SEMANTIC_ALIGNMENT_REQUIRED','CONTEXT_REQUIRED','OTHER'}

MAPPING_ROLES = ('mapping_levels', 'mapping_levels_refinement')
REVIEW_ROLE = 'mapping_review'
PROMPTS = ('common_mapping', 'mapping_retrieval', *MAPPING_ROLES, REVIEW_ROLE, ADAPTATION_REVIEW_ROLE, RESIDUAL_ROLE, *semantic_alignment.ROLES)
BASE_FIELDS = {'target_key','assessment','rationale','basis'}

def check(ok,msg):
    if not ok: raise ValueError(msg)

def text(s): return isinstance(s,str) and bool(s.strip())

def targets(pkg, pruning=None):
    # With no receipt, retain the original inventory for historical/offline callers.
    # Active run and export replay always pass the independently recomputed receipt.
    removed=(pruning or {}).get('removed_node_targets',{})
    removed_rules=(pruning or {}).get('removed_rule_targets',{})
    out={}; consumed=set(); consumed_rules=set()
    for node in pkg['audit_only']['reference_model']['index']['nodes']:
        n=node['id']; nk='NODE:'+n; children=[]
        for row in node['rules']:
            k='RULE:'+row['id']; check(k not in out and k not in consumed_rules,'Duplicate rule ID'); children.append(k)
            if k in removed_rules:
                check(removed_rules[k]==nk and removed.get(nk,{}).get('classification')==sp.IDENTITY_CLASS,'Invalid identity rule removal');consumed_rules.add(k);continue
            out[k]={'target_key':k,'level':'RULE','node_id':n,'rule_id':row['id'],'children':[]}
        if nk in removed:
            entry=removed[nk]
            if entry['classification']==sp.IDENTITY_CLASS:
                check(children==entry['removed_rule_targets'] and all(removed_rules.get(c)==nk for c in children),'Invalid identity rule ownership')
            else:
                check(children==sp.owners(entry),'Invalid pruned node owner')
            consumed.add(nk)
        else:
            check(nk not in out,'Duplicate node ID');out[nk]={'target_key':nk,'level':'NODE','node_id':n,'children':children}
    check(consumed==set(removed) and consumed_rules==set(removed_rules),'Unknown pruned NODE/RULE')
    for entry in removed.values():
        check(bool(sp.owners(entry)) and set(sp.owners(entry))<=set(out),'Pruned mapping lacks retained owner')
    check(bool(out),'No retained decision targets')
    if pruning is not None:check(len(out)==pruning['counts']['targets_after'],'Pruned target count changed')
    return out


def ordinary_supported(row):
    return row.get('assessment')=='SUPPORTED'


def has_retained_official_legal_evidence(row, visible):
    """Explicit local link, not a judgment of relevance or legal sufficiency."""
    return any(b['source_id'] in visible
               and visible[b['source_id']]['kind'] not in ('STTR','official_document')
               for b in row['basis'])


def validate_record(row, target, visible, r, allow_local_addition=False, *, adaptation_anchors=None):
    check(isinstance(row,dict),'Mapping record must be object')
    row=copy.deepcopy(row)
    if ordinary_supported(row):row.setdefault('rationale','')
    check(target['level'] in ('RULE','NODE'),'Only RULE and NODE mapping records are allowed')
    fields=BASE_FIELDS
    name=target['target_key'];actual=set(row)
    missing=fields-actual;extra=actual-(fields|{'semantic_referrals','adaptations'})
    check(not missing,f"{name}: missing required mapping field(s): {', '.join(sorted(missing))}")
    check(not extra,f"{name}: unexpected mapping field(s): {', '.join(sorted(extra))}")
    check(row['target_key']==name,f"{name}: target_key mismatch: {row['target_key']!r}")
    check(row['assessment'] in ASSESSMENTS and (text(row['rationale']) or ordinary_supported(row) and row['rationale']==''),'Invalid mapping assessment')
    # Normalize repeated links without changing target attribution or losing explanations.
    check(isinstance(row['basis'],list),'Invalid basis')
    grouped={}
    for b in row['basis']:
        check(isinstance(b,dict) and set(b)=={'source_id','reason'},'Wrong evidence fields')
        sid=b['source_id'];check(isinstance(sid,str) and sid in visible and visible[sid]['kind'] not in ('STTR','official_document') and text(b['reason']),'Basis requires visible official legislation')
        reasons=grouped.setdefault(sid,[])
        if b['reason'] not in reasons:reasons.append(b['reason'])
    row['basis']=[{'source_id':sid,'reason':'\n'.join(reasons)} for sid,reasons in grouped.items()]
    if row['assessment'] in ('SUPPORTED','LEGAL_MISMATCH'):
        check(has_retained_official_legal_evidence(row,visible),
              f"{name}: Assessment requires retained official legal evidence")
    if row['assessment']=='NON_NORMATIVE':
        check(not row['basis'],f'{name}: NON_NORMATIVE requires an empty legal basis')
        check(not row.get('adaptations'),f'{name}: NON_NORMATIVE cannot have local provisions')
    # Relevance and sufficiency are adjudicated by the independent reviewer.
    if 'adaptations' in row:
        check(allow_local_addition,'Local provisions require adaptation phase')
        anchors=adaptation_anchors if adaptation_anchors is not None else {b['source_id'] for b in row['basis']}
        validate_local_provisions(row['adaptations'],visible,anchors)
    if 'semantic_referrals' in row:validate_referral_entries(row['semantic_referrals'],visible)
    return copy.deepcopy(row)

LOCAL_PROVISION_TYPES = {'NORMATIVE_ADAPTATION','SYNTHETIC_NORM'}


def validate_local_provisions(provisions,visible,anchors,*,text_validator=None):
    """Only local normative objects, anchored to actual selected official law."""
    check(isinstance(provisions,list),'Adaptations must be an array')
    seen=set();allowed=set(anchors)
    for a in provisions:
        check(isinstance(a,dict) and set(a)=={'type','source_ids','instruction'},'Invalid local provision')
        check(a['type'] in LOCAL_PROVISION_TYPES,'Invalid adaptation type')
        ids=a['source_ids']
        check(isinstance(ids,list) and all(text(x) for x in ids) and (bool(ids) or a['type']=='SYNTHETIC_NORM') and len(ids)==len(set(ids)) and set(ids)<=allowed and all(x in visible and visible[x]['kind'] not in ('STTR','official_document') for x in ids),'Adaptation must cite selected official manifest law; synthetic context may be source-free')
        check(not any(hd.is_historical(visible[sid]) for sid in ids),'Historical definitions cannot anchor normative overrides')
        instruction=a['instruction']
        if text_validator is None:
            check(text(instruction) and semantic_alignment.safe_text(instruction) and not re.search(r'(?i)\b(?:RULE|NODE|INPUT):|\b(?:DMN|FEEL|benchmark|truth table|decision table|test case|test vector)\b|[{}<>]|\n|(?<!\w)_[0-9a-f]{5,}',instruction),'Adaptation must be minimal natural-language task instruction, not reference logic')
        else:
            check(text(instruction),'Adaptation instruction must be nonempty text')
            text_validator(instruction)
        sig=runtime.canonical(a);check(sig not in seen,'Duplicate local provision');seen.add(sig)


def validate_referral_entries(qs,visible):
    check(isinstance(qs,list) and qs,'Orthogonal semantic_referrals must be a nonempty array')
    for q in qs:
        check(isinstance(q,dict) and set(q)=={'target_key','question','source_ids'}
              and text(q['target_key']) and (q['target_key']=='OUTPUT' or q['target_key'].startswith('INPUT:'))
              and text(q['question'])
              and len(q['question'])<=800 and semantic_alignment.safe_text(q['question'])
              and not re.search(r'(?i)\b(?:RULE|NODE):|\b(?:DMN|FEEL|truth table|decision table|test case|test vector)\b',q['question']),
              'Invalid orthogonal external I/O referral')
        ids=q['source_ids'];check(isinstance(ids,list) and all(text(x) for x in ids) and len(ids)==len(set(ids))
              and all(x in visible and visible[x]['kind'] not in ('STTR','official_document') for x in ids),
              'Referral must cite actual supplied legal sources, not STTR or invented IDs')
    check(len({runtime.canonical(q) for q in qs})==len(qs),'Duplicate orthogonal referral')

def validate_adaptation_identifiers(row,ts,pruning=None):
    internal={x.split(':',1)[1] for x in set(ts)|sp.internal_keys(pruning) if x.startswith(('RULE:','NODE:')) and len(x.split(':',1)[1])>5}
    for a in row.get('adaptations',[]):
        check(not any(x in a['instruction'] for x in internal) and not re.search(r'\b(?:[RNIrni]\d{3,})\b',a['instruction']),'Internal reference identifier in adaptation')

def validate_referral_targets(reg,row):
    valid=reg.get('external_io_targets')
    for q in row.get('semantic_referrals',[]):
        check(valid is not None and q['target_key'] in valid,'Orthogonal referral target must be an exact external I/O variable')



def validate_registry(reg,ts,sources,r):
    check(reg.get('policy')==POLICY and reg.get('targets')==ts,'Registry target inventory changed')
    check('admissibility' not in reg and 'adaptation_inheritance_candidates' not in reg and not reg.get('keyword_model_pending'),'Retired mapping or adaptation overlay; use a fresh audit')
    check(all(t['level'] in ('RULE','NODE') and k.startswith(t['level']+':') for k,t in ts.items()),'Retired mapping level; use a fresh audit')
    check(set(reg['records'])==set(ts),'Incomplete two-level mapping registry')
    frozen=bool(reg.get('legal_freeze'))
    if frozen:check_frozen_mapping(reg)
    for k,row in effective_records(reg).items():
        check(validate_record(row,ts[k],sources,r,allow_local_addition=frozen,adaptation_anchors=set(selected_basis(reg)) if frozen else None)==row,'Stored mapping record is not normalized')
        validate_referral_targets(reg,row)
        validate_adaptation_identifiers(row,ts,reg.get(sp.FIELD))
        validate_returned_assessment(reg,k,row,sources)

def mapping_view(reg,keys=None):
    keys=list(reg['targets']) if keys is None else list(keys)
    rows=effective_records(reg)
    return [{**reg['targets'][k],**copy.deepcopy(rows[k])} for k in keys if k in rows]

def apply_patch(reg,reply,keys,visible,catalog,r,scope=None):
    """Strict all-or-nothing patch, including target-local lookup questions."""
    check(isinstance(reply,dict) and set(reply)=={'model_id','mappings','source_requests'} and reply['model_id']==reg['model_id'],'Wrong mapping response envelope')
    check(isinstance(reply['mappings'],list) and isinstance(reply['source_requests'],list),'Wrong mapping arrays')
    keys=set(keys);seen=set();trial=copy.deepcopy(reg)
    for row in reply['mappings']:
        k=row.get('target_key');check(k in keys and k not in seen,'Unknown, duplicate or unrequested mapping');seen.add(k)
        trial['records'][k]=validate_record(row,reg['targets'][k],visible,r,allow_local_addition=bg.active(reg))
        validate_referral_targets(reg,row)
        validate_adaptation_identifiers(row,reg['targets'],reg.get(sp.FIELD))
        validate_returned_assessment(reg,k,row,visible)
    check(seen==keys,'Incomplete mapping patch')
    for q in reply['source_requests']:
        check(isinstance(q,dict),'Invalid retrieval request schema')
        kind=q.get('request_type','DIRECT_LOOKUP')
        direct={'target_keys','source_ids','document','query','reason'}
        directional={'request_type','target_keys','source_ids','direction','reason'}
        check((kind in ('DIRECT_LOOKUP','DEFINITION_LOOKUP','KEYWORD_SEARCH') and set(q) in (direct,direct|{'request_type'})) or (kind=='REFERENCE_LOOKUP' and set(q)==directional),'Invalid retrieval request schema')
        ks=q['target_keys'];check(isinstance(ks,list) and ks and all(isinstance(k,str) for k in ks) and len(set(ks))==len(ks) and set(ks)<=keys,'Lookup must target editable mappings only')
        check(not any(trial['records'][k]['assessment']=='NON_NORMATIVE' for k in ks),'NON_NORMATIVE requires no source lookup')
        check(isinstance(q['source_ids'],list) and all(text(s) for s in q['source_ids']),'Invalid retrieval addresses')
        check(text(q['reason']),'Malformed lookup')
        if kind=='REFERENCE_LOOKUP':
            anchors=sorted(set(q['source_ids']));graph=(scope or {}).get('reference_lookup_graph',{})
            check(anchors and set(anchors)<=set(graph),'Reference lookup requires independently primary root aliases (no second hop)')
            check(q['direction'] in ('INCOMING','OUTGOING','BOTH'),'Invalid reference direction')
            reqid=runtime.digest({'request_type':kind,'source_ids':anchors,'direction':q['direction']})[:16]
            record={'request_id':reqid,'request_type':kind,'source_ids':anchors,'direction':q['direction'],'reason':q['reason'],'retrieval_status':'PENDING','retrieved_ids':[]}
        elif kind=='KEYWORD_SEARCH':
            reqid,record=ur.keyword_request(q)
        elif kind=='DIRECT_LOOKUP' and (deferred:=ur.deferred_lookup(q,reg)) is not None:
            reqid,record=deferred
        else:
            # Exact address resolution retains legacy schema and semantics.
            check(all(text(q[j]) for j in ('document','query')),'Malformed direct lookup')
            tmp={'requests':{}}
            plain={k:v for k,v in q.items() if k not in ('target_keys','request_type')}
            plain.update(affected_node_ids=[],affected_rule_ids=[])
            errors=r.register_requests(tmp,[plain],{},{},legacy_classification=False);check(not errors,'Invalid lookup address: '+str(errors))
            reqid,record=next(iter(tmp['requests'].items()));record['request_type']=kind
            if kind=='DEFINITION_LOOKUP':
                check(keyword_resolution.ad.MARKER.search(q['query']) is not None,'Definition lookup requires explicit definition term')
                reqid=runtime.digest([kind,reqid])[:16];record['request_id']=reqid
        dest=trial['requests'].setdefault(reqid,record);qs=dest.setdefault('target_questions',[])
        # A deferred, never-executed request can use the reviewer reserve.
        # Actually attempted requests still cannot be repeated.
        if bg.active(reg) and reg.get('review_journal') and dest.get('retrieval_status')=='SOURCE_BUDGET_EXHAUSTED':
            check(not any(reqid in e['request_ids'] for e in reg.get('source_retrieval_rounds',[])),'Already executed request cannot reopen')
            dest.update(retrieval_status='PENDING',retrieved_ids=[],verification_status='NOT_ASSESSED')
        if dest.get('candidate_lookup'):check(record.get('candidate_lookup'),'Unapproved new target association for deferred source')
        if record.get('candidate_lookup'):dest['candidate_parent_request_ids']=sorted(set(dest['candidate_parent_request_ids'])|set(record['candidate_parent_request_ids']))
        for k in ks:
            question={'target_key':k,'reason':q['reason']}
            if kind=='REFERENCE_LOOKUP':question.update(request_type=kind,direction=q['direction'],source_ids=anchors)
            else:question.update(document=q['document'],query=q['query'],request_type=kind)
            if question not in qs:qs.append(question)
        # Known returned source is reused without issuing another retrieval. Only a new
        # source-target association schedules work, not repeated prose about the same pair.
    reg.clear();reg.update(trial)

def successful_requests(reg,keys=None):
    out=[]
    for q in reg['requests'].values():
        if q.get('retrieval_status')!='RESOLVED' or not q.get('retrieved_ids'):continue
        questions=[x for x in q['target_questions'] if keys is None or x['target_key'] in keys]
        if questions:
            item={'request_id':q['request_id'],'source_ids':list(q['retrieved_ids']),'matched':[{'source_id':s} for s in q.get('matched_ids',q['retrieved_ids'])],'questions':questions}
            if q.get('request_type')=='KEYWORD_SEARCH':item.update(request_type='KEYWORD_SEARCH',candidate_results=q.get('candidate_results',[]))
            if q.get('request_type')=='DEFINITION_LOOKUP':item.update(request_type='DEFINITION_LOOKUP')
            if q.get('historical_definition_lookup'):item.update(historical_definition_lookup=True,historical_anchor_source_ids=q.get('historical_anchor_source_ids',[]))
            if q.get('active_definition_lookup'):item.update(active_definition_lookup=True,definition_term=q.get('definition_term'),definition_reference_links=q.get('definition_reference_links',[]))
            if q.get('request_type')=='REFERENCE_LOOKUP':
                item.update(request_type='REFERENCE_LOOKUP',direction=q['direction'],anchors=[{'source_id':s} for s in q['source_ids']])
                # Expose only actually retrieved relationships; failed hits stay private.
                links={x['source_id']:x['reference_links'] for x in q.get('lookup_results',[]) if x['retrieval_status']=='RESOLVED'}
                for match in item['matched']:
                    match['reference_links']=links.get(match['source_id'],[])
            out.append(item)
    return out

def unfulfilled_requests(reg,keys=None):
    """Operational limitations, not evidence or automatic materiality findings."""
    out=[]
    for q in reg['requests'].values():
        if q.get('retrieval_status') in ('RESOLVED','PENDING'):continue
        questions=[x for x in q.get('target_questions',[]) if keys is None or x['target_key'] in keys]
        if questions:
            out.append({'request_id':q['request_id'],'request_type':q.get('request_type','DIRECT_LOOKUP'),
                        'retrieval_status':q['retrieval_status'],'questions':questions,
                        **({'candidate_results':q['candidate_results']} if q.get('candidate_results') else {}),
                        **({'historical_definition_candidates':q['historical_definition_candidates']} if q.get('historical_definition_candidates') else {})})
    return out


def verify_source_round_budget(reg,max_rounds,complete=False):
    """Persist the retrieval budget across resume, independent of remapping."""
    rounds=reg.get('source_retrieval_rounds',[])
    check(isinstance(rounds,list),'Invalid retrieval journal');bg.check_budget(reg,max_rounds,check)
    seen=set()
    for i,event in enumerate(rounds,1):
        check(event['round']==i and event['request_ids'] and len(event['request_ids'])==len(set(event['request_ids'])),'Invalid reference retrieval round')
        ids=set(event['request_ids']);check(not ids&seen and ids<=set(reg['requests']),'Duplicate or unknown reference retrieval request')
        check(all(reg['requests'][k].get('retrieval_status') not in ('PENDING','SOURCE_BUDGET_EXHAUSTED') for k in ids),'Invalid unified retrieval outcome')
        check(len(ids)<=ur.MAX_REQUESTS,'Unified retrieval round request budget exceeded')
        check(set(event['resolved_request_ids'])=={k for k in ids if reg['requests'][k].get('retrieval_status')=='RESOLVED'},'Reference retrieval outcome changed')
        seen.update(ids)
    if complete:
        check(not any(q.get('retrieval_status')=='PENDING' for q in reg['requests'].values()),'Unprocessed reference source request')
        check(not reg.get('pending_refinement'),'Pending source assessment')
    return len(rounds)

def validate_returned_assessment(reg,key,row,visible):
    """Ensure delivered matches remain visible; selection is a reviewer decision."""
    for q in successful_requests(reg,{key}):
        for match in q['matched']:
            check(match['source_id'] in visible,'Returned match absent from target evidence')


def schedule(reg):
    pending=set(reg.get('pending_refinement',[])); seen=reg.setdefault('scheduled',{})
    for q in reg['requests'].values():
        if q.get('retrieval_status') in ('PENDING','SOURCE_BUDGET_EXHAUSTED'):continue
        for question in q['target_questions']:
            k=question['target_key']; sig=runtime.digest([q['request_id'],k,sorted(q.get('retrieved_ids',[])),q['retrieval_status']])
            if sig not in seen:
                seen[sig]=True;pending.add(k)
    reg['pending_refinement']=[k for k in reg['targets'] if k in pending]
    return reg['pending_refinement']

def local_target(keys,ts):
    node_ids=[];rules={}
    for k in keys:
        t=ts[k];n=t.get('node_id')
        if t['level']=='NODE':node_ids.append(n)
        elif t['level']=='RULE':rules.setdefault(n,[]).append(t['rule_id'])
    return {'node_ids':node_ids,'rules':rules}

def key_chunks(keys,ts,exp,maxrows,r):
    t=local_target(keys,ts)
    for chunk in r.chunks(t,exp,maxrows):
        yield ['NODE:'+n for n in chunk['node_ids']]+['RULE:'+rid for rr in chunk['rules'].values() for rid in rr]

def mapping_target_limit(a):
    # Conservative output-volume heuristic, not a tokenizer or a hard guarantee.
    # Explicit completion caps further reduce the number of records per request.
    cap=getattr(a,'mapping_chunk_targets',100)
    completion=getattr(a,'max_completion_tokens',None)
    return min(cap,max(1,(completion-512)//300)) if completion else cap


def mapping_groups(keys,ts,exp,a,r,initial=False):
    """Pack RULE and retained NODE in the same Mapping calls, subject to shared budgets."""
    cap=mapping_target_limit(a)
    # Pack both bounds in one pass so splitting a row-limited group does not
    # leave avoidable partially filled batches. Preserve table order, with
    # each node-level assessment following its requested rule records.
    requested=set(keys);local=[];group=[];weight=0
    for n,rules in exp.items():
        rule_keys=['RULE:'+rid for rid in rules if 'RULE:'+rid in requested]
        node_key='NODE:'+n
        # No RULE/NODE phase split. Keep the node with its last requested
        # sibling rule when the shared completion budget permits it.
        units=[([k],1) for k in rule_keys]
        if node_key in requested:
            if units and cap>=2:
                units[-1][0].append(node_key)
            else:units.append(([node_key],0 if rule_keys else 1))
        for unit,w in units:
            if group and (len(group)+len(unit)>cap or weight+w>a.mapping_chunk_rows):
                local.append(group);group=[];weight=0
            group.extend(unit);weight+=w
    if group:local.append(group)
    check({k for g in local for k in g}==requested,'Mapping plan lost a local target')
    return local


def mapping_role(group,refine=False):
    return 'mapping_levels_refinement' if refine else 'mapping_levels'


def payload(r,view,reg,sources,aliases,local_index,ext_index,initial_ids,keys=None,refinement=False,feedback=None,scope=None,extra_context_keys=(),extra_source_ids=(),full_context=False):
    """Global initial/review evidence or strictly bounded target-local repair evidence."""
    model=view;visible=sources;context=[];identity_context=sp.identity_context(reg.get(sp.FIELD),keys or reg['targets']);known=successful_requests(reg,keys if refinement else None)
    global_repair=bool(keys and refinement and not extra_context_keys and any(f.get('kind')!='SOURCE_ASSESSMENT_REQUIRED' for f in feedback or []))
    if full_context or global_repair:
        context=mapping_view(reg,[k for k in reg['targets'] if k not in keys])
    elif refinement and keys is not None:
        t=local_target(keys,reg['targets']);identity_nodes={v['node_id'] for v in identity_context.values()}|{x for v in identity_context.values() for x in v['upstream_identity_chain']+v['consumer_node_ids']+[v['origin_id']]}
        model,full=mapping_refinement.local_view(view,t,context_node_ids=identity_nodes)
        # Include prior basis, omitted dependencies under reconsideration, sibling/read-only
        # table mappings, exact relevant returned sources, and referring primary roots.
        ctx=[k for k,v in reg['targets'].items() if (v.get('node_id') in full or k in extra_context_keys) and k not in keys]
        context=mapping_view(reg,ctx);ids=set(extra_source_ids)
        for row in mapping_view(reg,keys)+context:
            ids.update(evidence_ids(row))
        for q in known:
            ids.update(q['source_ids']);ids.update(q.get('historical_anchor_source_ids',[]));ids.update(a['source_id'] for a in q.get('anchors',[]) if a['source_id'] in sources); roots=set(q['source_ids'])|{sources[s].get('article_id') for s in q['source_ids'] if s in sources}|{p for s in q['source_ids'] if s in sources for p in sources[s].get('parent_ids',[])}
            for e in (scope or {}).get('reference_edges',[])+(scope or {}).get('structural_reference_edges',[]):
                if e.get('target_id') in roots:ids.update(s for s in e.get('effective_source_roots',[]) if s in sources)
            for e in (scope or {}).get('incoming_reference_edges',[]):
                if e.get('source_id') in roots and e['target_id'] in sources:ids.add(e['target_id'])
        rev={v:k for k,v in aliases.items()}
        ids.update(rev[a] for i in model['interface']['inputs'] for a in i['source_ids'] if a in rev)
        for f in feedback or []:
            if set(f.get('target_keys',[]))&set(keys):ids.update(s for s in f.get('source_ids',[]) if s in sources)
        visible={s:sources[s] for s in r.source_neighborhood(ids,sources)}
        # On an empty prior mapping, the referring legal root or reviewer evidence
        # still provides context. Never fall back to all unrelated provisions.
        initial_ids=set(visible)
    elif keys is None:
        context=mapping_view(reg)
    else:
        prior_children={c for k in keys for c in reg['targets'][k]['children'] if c not in keys}
        # If the mapping chunk splits a pruned ANY table, provide already
        # assessed co-owners as read-only context. The later independent review
        # always checks all co-owners together in the full global review.
        for entry in reg.get(sp.FIELD,{}).get('removed_node_targets',{}).values():
            if entry['classification'] in (sp.ANY_CLASS,sp.IDENTITY_CLASS,sp.HIT_POLICY_CLASS) and set(sp.owners(entry)) & set(keys):
                prior_children.update(set(sp.owners(entry))-set(keys))
        context=mapping_view(reg,[k for k in reg['targets'] if k in prior_children])
    if bg.active(reg):
        model=bg.projected_view(model)
    records=r.compact_sources({k:v for k,v in visible.items() if v['kind'] not in ('STTR','official_document')},aliases)
    reference_context=r.compact_sources({k:v for k,v in visible.items() if v['kind'] in ('STTR','official_document')},aliases)
    extra={'known_requests':known,'feedback':feedback or []}
    if bg.active(reg):
        missing=bg.missing_definition_refs(visible,known)
        if missing:extra['unresolved_definition_references']=missing
        if reg.get('mapping_replay'):extra['known_requests']=bg.redact_replay_requests(reg,known)

    unfulfilled=unfulfilled_requests(reg,keys if refinement else None)
    if unfulfilled:
        if bg.active(reg) and reg.get('mapping_replay'):unfulfilled=bg.redact_replay_requests(reg,unfulfilled)
        extra['unfulfilled_requests']=unfulfilled
    if scope is not None:
        extra['reference_lookup_index']=[{'source_id':sid,'incoming_count':len(edges['incoming']),'outgoing_count':len(edges['outgoing'])} for sid,edges in sorted(scope.get('reference_lookup_graph',{}).items())]
    if sp.FIELD in reg:
        visible_nodes={n['id'] for n in model['reference_index']['nodes']}
        extra[sp.FIELD]={k:v for k,v in reg[sp.FIELD]['removed_node_targets'].items() if v['node_id'] in visible_nodes or k in identity_context}
    if keys is None:extra['mapping_registry']=mapping_view(reg)
    else:
        extra.update(targets=[reg['targets'][k] for k in keys],existing_target_records=mapping_view(reg,keys),read_only_context_mappings=context)
    # The model's existing interface.source_ids are already aliases, not original IDs.
    return {'model':model,'source_records':records,'reference_context':reference_context,'catalog_index':local_index,'external_index':ext_index,'_initial_source_ids':[aliases[s] for s in initial_ids if s in visible],**({wire_protocol.FIELD:reg[wire_protocol.FIELD]} if wire_protocol.FIELD in reg else {}),**r.convert_refs(extra,aliases)},visible

def validate_review(reply,ts,sources,plan,reg=None,*,adaptation_phase=False,historical=False,prior_referrals=()):
    """Strict active review schema; old receipts are read only in frozen replay."""
    fields={'verdict','issues','summary','notes'}
    if historical:fields.add('reviewed_target_keys')
    else:fields|={'adaptation_targets','semantic_referrals'}
    check(isinstance(reply,dict) and set(reply)==fields,'Invalid mapping review envelope; include adaptation_targets and semantic_referrals')
    allowed={'PASS','REVISE','BLOCK'} if historical else {'PASS','REVISE'}
    check(reply['verdict'] in allowed and text(reply['summary']) and isinstance(reply['notes'],list) and all(text(x) for x in reply['notes']),'Invalid review verdict/notes; reviewer must use PASS or REVISE')
    keys=set(plan['target_keys'])
    check(plan['mode']=='FULL' and bool(keys) and keys==set(ts),'Invalid two-level review scope')
    if historical:
        covered=reply['reviewed_target_keys'];check(isinstance(covered,list) and len(covered)==len(set(covered)) and set(covered)<=keys,'Historical review coverage exceeds assigned targets')
        if reply['verdict'] in ('PASS','REVISE'):check(set(covered)==keys,'Historical review coverage incomplete')
    check(isinstance(reply['issues'],list) and ((reply['verdict']=='PASS')==(not reply['issues'])),'PASS requires no issues; REVISE requires issues')
    review_ids=set(selected_basis(reg)) if adaptation_phase and reg and reg.get('legal_freeze') else set(sources)
    for i in reply['issues']:
        base={'target_keys','source_ids','description'}
        extra={'suggested_action','kind'} if historical else {'repair_hint'}
        check(isinstance(i,dict) and base<=set(i)<=base|extra and (not historical or ('suggested_action' in i and i.get('kind','OTHER') in ISSUE_KINDS)),'Wrong review issue schema')
        check(isinstance(i['target_keys'],list) and i['target_keys'] and set(i['target_keys'])<=keys and len(set(i['target_keys']))==len(i['target_keys']),'Review issue outside retained target scope')
        check(isinstance(i['source_ids'],list) and set(i['source_ids'])<=review_ids and text(i['description']) and all(text(i[k]) for k in ('suggested_action','repair_hint') if k in i),'Invalid review evidence/action')
    if not historical:
        check(reg is not None and set(reg['records'])==keys,'Review requires full current registry')
        listed=reply['adaptation_targets'];refs=reply['semantic_referrals']
        check(isinstance(listed,list) and all(isinstance(k,str) for k in listed) and len(listed)==len(set(listed)) and set(listed)<=keys,'Invalid adaptation target list')
        check(not any(reg['records'][k]['assessment']=='NON_NORMATIVE' for k in listed),'NON_NORMATIVE cannot be assigned local provisions; revise Mapping instead')
        check(isinstance(refs,list),'Invalid reviewer semantic referrals')
        if adaptation_phase:
            check(not refs,'Semantic Alignment is already frozen; report any material unresolved interface defect, do not create a new referral')
        if reply['verdict']=='REVISE':
            check(not refs,'REVISE cannot commit semantic referrals')
            check(not adaptation_phase or not listed,'Adaptation review cannot schedule another phase handoff')
        else:
            check(not adaptation_phase or not listed,'Adaptation PASS cannot schedule another adaptation handoff')
            retained=set(selected_basis(reg));seen=set()
            # Earlier accepted questions must stay supported by the effective corpus.
            # They are not new issues merely because their external meaning is deferred.
            for item in prior_referrals:
                check(all(sid in sources and covering_ids(sid,sources,retained) for sid in item['source_ids']), 'Accepted semantic referral lost retained legal evidence; report the responsible evidence defect with REVISE')
            internal={k.split(':',1)[1] for k in set(ts)|sp.internal_keys(reg.get(sp.FIELD)) if k.startswith(('RULE:','NODE:')) and len(k.split(':',1)[1])>5}
            for item in refs:
                check(isinstance(item,dict) and set(item)=={'origin_target','target_key','question','source_ids'},'Invalid reviewer referral fields')
                check(item['origin_target'] in keys,'Reviewer referral origin outside mapping scope')
                q={k:v for k,v in item.items() if k!='origin_target'}
                validate_referral_entries([q],{k:v for k,v in sources.items() if k in review_ids});validate_referral_targets(reg,{'semantic_referrals':[q]})
                check(not re.search(r'\b(?:[RNIrni]\d{3,})\b',q['question']) and not any(k in q['question'] for k in internal),'Internal reference identifier in semantic question')
                check(all(covering_ids(sid,sources,retained) for sid in q['source_ids']),'Reviewer referral must cite retained legal evidence')
                sig=runtime.canonical(item);check(sig not in seen,'Duplicate reviewer referral');seen.add(sig)
    return copy.deepcopy(reply)

def active_basis(reg):
    """Union of explicit local legal links, without classifying their roles."""
    selected={}
    for k in reg['targets']:
        for b in reg['records'][k]['basis']:
            v=selected.setdefault(b['source_id'],{'targets':[]})
            if k not in v['targets']:v['targets'].append(k)
    return selected


def selected_basis(reg):
    """Official corpus membership is determined once, independently of later links."""
    baseline=reg.get('legal_freeze',{}).get('records')
    return active_basis({**reg,'records':baseline}) if baseline is not None else active_basis(reg)


def corpus_manifest(reg):
    freeze=reg['legal_freeze']
    return {'model_id':reg['model_id'],'official_source_ids':sorted(selected_basis(reg)),
            'source_registry_sha256':freeze['official_registry_sha256'], 'frozen':True}

def bounded_scope_assessment(reg):
    """Private diagnostics; original-law assessments do not imply process failure."""
    records=effective_records(reg);baseline=reg.get('legal_freeze',{}).get('records',records)
    journal=reg.get('review_journal',[]);last=journal[-1]['review'] if journal else {}
    counts=collections.Counter(v['assessment'] for v in baseline.values())
    effective=collections.Counter(v['assessment'] for v in records.values())
    gaps=[{'target_key':k,'assessment':v['assessment'],'description':v['rationale'],'source_ids':sorted(b['source_id'] for b in v['basis'])} for k,v in baseline.items() if v['assessment'] not in ('SUPPORTED','NON_NORMATIVE')]
    provisions=[{'target_key':k,'rationale':v['rationale'],**a} for k,v in records.items() for a in v.get('adaptations',[])]
    return {'policy':POLICY,'assessment_counts':{k:counts[k] for k in sorted(ASSESSMENTS)},'effective_assessment_counts':{k:effective[k] for k in sorted(ASSESSMENTS)},'original_legal_gaps':gaps,'latest_review_verdict':last.get('verdict'),'latest_review_issues':last.get('issues',[]),'reference_mismatch_candidate_targets':[k for k,v in baseline.items() if v['assessment']=='LEGAL_MISMATCH'],'reference_adaptation_proposals':provisions,'human_confirmation_required':bool(gaps or provisions),'automatic_model_exclusion':False}

def semantic_referral_registry(reg):
    """Independent question layer; mapping rows transport the associations for
    exact patch/review replay, but legal classifications are not altered by them.
    Materialize this separate audit view deterministically at phase boundaries.
    """
    baseline=reg.get('legal_freeze',{}).get('records',{})
    def entries(row):
        items=[]
        items.extend(copy.deepcopy(row.get('semantic_referrals',[])))
        return items
    out=[]
    for key in reg['targets']:
        if key not in reg['records']:continue
        original={runtime.canonical(q) for q in entries(baseline[key])} if key in baseline else set()
        for q in entries(reg['records'][key]):
            origin='ADAPTATION_REVIEW' if baseline and runtime.canonical(q) not in original else 'LEGAL_GROUNDING'
            out.append({'mapping_target':key,'origin':origin,**q})
    journal=reg.get('review_journal',[])
    indices=[]
    if reg.get('legal_freeze'):indices.append(reg['legal_freeze']['review_round'])
    signatures={(q['mapping_target'],runtime.canonical({k:v for k,v in q.items() if k not in ('mapping_target','origin')})) for q in out}
    for index in dict.fromkeys(indices):
        event=journal[index]
        for item in event['review'].get('semantic_referrals',[]):
            q={k:copy.deepcopy(v) for k,v in item.items() if k!='origin_target'}
            sig=(item['origin_target'],runtime.canonical(q))
            if sig not in signatures:
                out.append({'mapping_target':item['origin_target'],'origin':'ADAPTATION_REVIEW' if event['snapshot'].get('adaptation_phase') else 'LEGAL_GROUNDING',**q});signatures.add(sig)
    return {'policy':'SEMANTIC_QUESTIONS_V2','model_id':reg['model_id'],'referrals':out}


def alignment_handoff(reg,semantic_pkg,corpus,sources):
    """Normalize independent questions to retained sources and external names.
    No internal reference targets or origins reach the semantic agents.
    """
    ev=semantic_alignment.prepare(semantic_pkg,corpus)
    valid=set(semantic_alignment.targets(ev)); legal=semantic_alignment.legal_ids(ev)
    referrals={}
    for q in semantic_referral_registry(reg)['referrals']:
        target=q['target_key'];check(target in valid,'Deferred alignment target is not an external I/O variable')
        ids=set()
        for sid in q['source_ids']:
            check(sid in sources,'Deferred alignment cites unavailable source')
            ids.update(covering_ids(sid,sources,legal))
        # Unselected optional context is not promoted to the public corpus.
        # The semantic reviewer judges whether the question can be answered from actual evidence.
        item={'target_key':target,'question':q['question'],'source_ids':sorted(ids)}
        referrals.setdefault(runtime.digest(item),item)
    return list(referrals.values())


def with_alignment_handoff(pkg,referrals):
    return {**pkg,'io_alignment_questions':copy.deepcopy(referrals)}

def reviewed_interface(io):
    """Minimal read-only meaning/domain handoff. No private evidence, review history or execution traces."""
    fields=('name','type_ref','domain','output_shape','external_contract','definition','semantic_constraints','value_definitions')
    def item(v):return {k:copy.deepcopy(v[k]) for k in fields if k in v}
    return {'model_id':io['model_id'],'inputs':[item(i) for i in io['inputs']],
            'output':item(io['output']),**({'input_domain_constraints':copy.deepcopy(io['input_domain_constraints'])} if io.get('input_domain_constraints') else {})}


def semantic_freeze_receipt(reg,io,trace,review):
    check(review['verdict']=='PASS' and not semantic_alignment.blockers(trace['records']), 'Only independently approved I/O can be frozen')
    return {'legal_freeze_sha256':reg['legal_freeze_sha256'],'interface_sha256':runtime.digest(io),
            'trace_sha256':runtime.digest(trace),'review_sha256':runtime.digest(review),'reviewed_interface':reviewed_interface(io)}


def check_semantic_freeze(reg):
    receipt=reg.get('semantic_freeze')
    check(isinstance(receipt,dict) and receipt.get('legal_freeze_sha256')==reg.get('legal_freeze_sha256')
          and runtime.digest(receipt)==reg.get('semantic_freeze_sha256'),'Reviewed interface freeze missing or changed')
    return receipt


def verify_semantic_freeze(r,a,folder,reg,pkg,corpus):
    """Reconstruct from the approved journal, never re-run LLMs on adaptation resume/export."""
    receipt=check_semantic_freeze(reg)
    evidence,_,journal,step=semantic_alignment.replay(pkg,corpus,a,folder,r.ROOT,r,strict=True)
    io=semantic_alignment.project(evidence,step['records'],pkg)
    trace={'evidence_sha256':runtime.digest(evidence),'journal_sha256':runtime.digest(journal),'records':step['records'],'review_registry':step['state']}
    review=step['done']
    check(trace==r.read(folder/'semantic_trace.private.json') and review==r.read(folder/'semantic_review.json')
          and step['state']==r.read(folder/'semantic_review_registry.private.json'),'Approved semantic audit artifacts changed')
    check(receipt==semantic_freeze_receipt(reg,io,trace,review),'Reviewed interface differs from its independently approved journal')
    return io,trace,review


def attach_reviewed_interface(pl,reg):
    pl['reviewed_interface']=copy.deepcopy(check_semantic_freeze(reg)['reviewed_interface'])
    return pl


def adaptation_projection(reg,corpus,sources):
    """Deduplicate identical local adaptations; preserve provenance privately.
    No reference targets, rationale, or reference behavior examples in public file.
    """
    retained={v['source_id'] for v in corpus['provisions']}
    groups={}
    internal={x.split(':',1)[1] for x in set(reg['targets'])|sp.internal_keys(reg.get(sp.FIELD)) if x.startswith(('RULE:','NODE:')) and len(x.split(':',1)[1])>5}
    for key,row in effective_records(reg).items():
        for a in row.get('adaptations',[]):
            instruction=a['instruction'].strip()
            check(not any(x in instruction for x in internal),'Internal reference identifier in adaptation')
            public_ids=set()
            for sid in a['source_ids']:
                allowed=retained
                covered=covering_ids(sid,sources,allowed)
                check(covered,'Adaptation source absent from permitted legal corpus')
                public_ids.update(covered)
            signature={'type':a['type'],'instruction':instruction,'source_ids':sorted(public_ids)}
            ident=runtime.digest({**signature,'affected_source_ids':sorted(a['source_ids'])})
            g=groups.setdefault(ident,{'adaptation_id':'RA-'+ident[:16],**signature,'mapping_targets':[],'original_source_ids':[]})
            g['mapping_targets'].append(key);g['original_source_ids']=sorted(set(g['original_source_ids'])|set(a['source_ids']))
    items=[groups[k] for k in sorted(groups)]
    public={'model_id':reg['model_id'],'model_class':'ADAPTED' if items else 'STRICT','policy':'REFERENCE_ADAPTATION_V2','notice':'Task-specific local normative provisions, not official law. Apply only explicit local changes; all other retained legal conditions remain unchanged.','adaptations':[{k:v for k,v in x.items() if k not in ('mapping_targets','original_source_ids')} for x in items]}
    if bg.active(reg):
        public['notice']='Task-specific local normative provisions, not official law or claims of legal correctness. Apply only the explicit local modifications to the frozen legal corpus. SYNTHETIC_NORM marks logic not fully grounded within the mapping budget; it does not prove that no applicable law exists. All other retained legal conditions remain unchanged.'
    touched={k for x in items for k in x['mapping_targets']}; rules={k for k in touched if k.startswith('RULE:')}; total=sum(k.startswith('RULE:') for k in reg['targets'])
    articles={sources[sid].get('article_id') or sid for x in items for sid in x['original_source_ids'] if sources[sid]['kind']=='Artikel' or sources[sid].get('article_id')}
    metrics={'model_class':public['model_class'],'strict_corpus_eligible':not items,'adaptation_count':len(items),'adapted_article_count':len(articles),'adapted_source_count':len({sid for x in items for sid in x['original_source_ids']}),'adapted_rule_count':len(rules),'total_rule_count':total,'adapted_rule_share':len(rules)/total if total else None,'adaptation_type_counts':dict(collections.Counter(x['type'] for x in items)),'adaptations':items,'human_approval_required':bool(items),'synthetic_norm_count':sum(x['type']=='SYNTHETIC_NORM' for x in items),'synthetic_rule_count':len({k for x in items if x['type']=='SYNTHETIC_NORM' for k in x['mapping_targets'] if k.startswith('RULE:')})}
    metrics.update({k:v for k,v in bounded_scope_assessment(reg).items() if k in ('assessment_counts','effective_assessment_counts')})
    for prefix, records in (('',reg.get('legal_freeze',{}).get('records',reg['records'])),('effective_',effective_records(reg))):
        n=sum(has_retained_official_legal_evidence(row,sources) for row in records.values())
        metrics[prefix+'explicit_legal_evidence_target_count']=n
        metrics[prefix+'explicit_legal_evidence_coverage']=n/len(records) if records else None
        normative=sum(v['assessment']!='NON_NORMATIVE' for v in records.values())
        metrics[prefix+'normative_target_count']=normative
        metrics[prefix+'non_normative_target_count']=len(records)-normative
        metrics[prefix+'explicit_legal_evidence_normative_coverage']=n/normative if normative else None
    return public,metrics

def review_blockers(reg):
    journal=reg.get('review_journal',[])
    return copy.deepcopy(journal[-1]['review']['issues']) if journal and journal[-1]['review']['verdict']!='PASS' else []

def legal_patch(reg,reply,keys,visible,catalog,r,scope=None):
    check(not reg.get('legal_freeze'),'Ordinary mapping is forbidden after legal freeze')
    check(not any('adaptations' in row for row in reply.get('mappings',[])),
          'Legal grounding cannot propose or accept a reference adaptation; record the actual unresolved discrepancy')
    apply_patch(reg,reply,keys,visible,catalog,r,scope)

VALIDATION_ERRORS = (ValueError, TypeError, KeyError, AttributeError)


def targeted_legal_patch(reg, reply, keys, visible, catalog, r, scope=None):
    """Apply a valid response atomically; salvage independently valid target records
    from a structurally attributable invalid response. Each target and its lookup
    associations constitute one transaction. Invalid/omitted replacements remain
    pending even if an old record exists. No semantic verdict is inferred here.
    """
    keys=list(keys)
    try:
        legal_patch(reg,reply,keys,visible,catalog,r,scope)
        return keys,{}
    except VALIDATION_ERRORS as exc:
        original_error=str(exc)
    # Cannot safely attribute global/envelope errors to particular targets.
    if (not isinstance(reply,dict) or set(reply)!={'model_id','mappings','source_requests'}
            or reply['model_id']!=reg['model_id'] or not isinstance(reply['mappings'],list)
            or not isinstance(reply['source_requests'],list)):
        return [],{k:original_error for k in keys}
    requested=set(keys); rows=collections.defaultdict(list); requests=collections.defaultdict(list)
    for row in reply['mappings']:
        if not isinstance(row,dict) or not isinstance(row.get('target_key'),str) or row['target_key'] not in requested:
            return [],{k:original_error for k in keys}
        rows[row['target_key']].append(row)
    for q in reply['source_requests']:
        ks=q.get('target_keys') if isinstance(q,dict) else None
        if (not isinstance(ks,list) or not ks or not all(isinstance(k,str) for k in ks)
                or len(ks)!=len(set(ks)) or not set(ks)<=requested):
            return [],{k:original_error for k in keys}
        for k in ks:
            # Keep only this target's association; the normal validator still
            # checks the original request's other fields and lookup address.
            requests[k].append({**q,'target_keys':[k]})
    accepted=[]; errors={}
    for k in keys:
        if len(rows[k])!=1:
            errors[k]='Missing mapping record' if not rows[k] else 'Duplicate mapping record';continue
        try:
            legal_patch(reg,{'model_id':reg['model_id'],'mappings':rows[k],
                        'source_requests':requests[k]},[k],visible,catalog,r,scope)
        except VALIDATION_ERRORS as exc:
            errors[k]=str(exc)
        else:
            accepted.append(k)
    return accepted,errors

def verify_legal_repair_budget(reg,budget):
    events=[e for e in reg.get('history',[]) if e['stage']=='legal_mapping_repair']
    check(type(reg.get('legal_repair_rounds_used',0)) is int and len(events)==reg.get('legal_repair_rounds_used',0)<=budget,'Legal repair budget or journal changed')
    check([e['round'] for e in events]==list(range(1,len(events)+1)),'Nonconsecutive legal repair rounds')
    check(all(e['target_keys'] and set(e['target_keys'])<=set(reg['targets']) for e in events),'Invalid legal repair target')

def approved_adaptation_targets(reg):
    event=reg['review_journal'][reg['legal_freeze']['review_round']]
    review=event['review'];baseline=reg['legal_freeze']['records']
    h=reg['legal_freeze'].get('mapping_handoff')
    if h is not None:
        check(bg.active(reg),'New handoff on legacy registry')
        base={**reg,'records':baseline}
        check(h==bg.handoff(base,review,selected_basis(base),h['structural_issues']),'Frozen bounded handoff changed')
        return list(h['target_keys'])
    check(review['verdict']=='PASS','Frozen adaptation handoff needs review')
    return [k for k in reg['targets'] if k in review['adaptation_targets'] and baseline[k]['assessment']!='NON_NORMATIVE']

def freeze_legal(reg,sources,structural_issues=()):
    check(not reg.get('legal_freeze'),'Legal baseline already frozen')
    review=final_review(reg,sources)
    check((review['verdict']=='PASS' or bg.active(reg) and review['verdict']=='REVISE') and reg['review_journal'][-1]['plan']['mode']=='FULL','Legal baseline needs full independent global review')
    check(not any('adaptations' in v for v in reg['records'].values()),'Adaptation in legal baseline')
    check(not any(reg['records'][k]['assessment']=='NON_NORMATIVE' for k in review['adaptation_targets']),'NON_NORMATIVE cannot be assigned local provisions')
    check(not any(all(reg['records'][k]['assessment']=='NON_NORMATIVE' for k in i['target_keys']) for i in [*review['issues'],*structural_issues]),'Unresolved NON_NORMATIVE classification defect')
    check(not reg.get('pending_refinement'),'Unassessed retrieval at legal freeze')
    check(not any(q.get('retrieval_status')=='PENDING' for q in reg['requests'].values()),'Pending source request at legal freeze')
    snap=reg['review_journal'][-1]['snapshot']
    reg['legal_freeze']={'review_round':len(reg['review_journal'])-1,'records':copy.deepcopy(reg['records']),
                         'requests_sha256':runtime.digest(reg['requests']),'source_fingerprints':snap['source_fingerprints'],
                         'snapshot_sha256':runtime.digest(snap),
                         'official_registry_sha256':runtime.digest({k:runtime.digest(v) for k,v in sources.items() if v['kind'] not in ('STTR','official_document')})}
    if bg.active(reg):
        reg['legal_freeze']['mapping_handoff']=bg.handoff(reg,review,selected_basis(reg),structural_issues)
    reg['legal_freeze_sha256']=runtime.digest(reg['legal_freeze'])
    approved_adaptation_targets(reg)
    reg['local_provisions']={}
    reg['phase2_history']=[]


def effective_records(reg):
    """Ephemeral combined view; never a checkpoint field."""
    if not reg.get('legal_freeze'):return reg['records']
    return materialized_records(reg)

def materialized_records(reg):
    out=copy.deepcopy(reg['legal_freeze']['records'])
    for k,items in reg['local_provisions'].items():
        check(k in out and isinstance(items,list) and bool(items),'Invalid local provision registry entry')
        out[k]['adaptations']=copy.deepcopy(items)
    return out


def local_provisions_from_view(records):
    return {k:copy.deepcopy(v['adaptations']) for k,v in records.items() if v.get('adaptations')}


def check_frozen_mapping(reg):
    check(runtime.digest(reg['legal_freeze'])==reg.get('legal_freeze_sha256'),'Legal freeze changed')
    check(isinstance(reg.get('local_provisions'),dict),'Missing separate local provision registry')
    check(reg['records']==reg['legal_freeze']['records'],'Frozen Mapping modified')
    check(set(reg['local_provisions'])<=set(reg['records']) and all(isinstance(v,list) and v for v in reg['local_provisions'].values()),'Invalid local provision registry entry')
    check(not any(reg['records'][k]['assessment']=='NON_NORMATIVE' for k in reg['local_provisions']),'NON_NORMATIVE cannot have local provisions')


def legal_mapping_view(reg):
    """The saved Mapping Registry contains no adaptations after freeze."""
    return [{**reg['targets'][k],**copy.deepcopy(v)} for k,v in reg['records'].items()]


def adaptation_overlay(reg):
    check_frozen_mapping(reg)
    attempts=copy.deepcopy(reg.get('phase2_history',[]))
    return {'policy':POLICY,'legal_freeze_sha256':reg['legal_freeze_sha256'],
            'notice':'Separate task-local normative provisions. Mapping, official law and reviewed I/O are immutable.',
            **({'semantic_freeze_sha256':reg['semantic_freeze_sha256']} if reg.get('semantic_freeze') else {}),
            'local_provisions':copy.deepcopy(reg['local_provisions']), 'attempts':attempts}


def validate_phase_patch(reg,reply,keys,visible,catalog,r,scope,kind,reviewer_issues=()):
    """Atomic local-layer replacement. The solver cannot return Mapping fields."""
    check(kind in ('INITIAL','REFINEMENT'),'Unknown active adaptation operation')
    check(reg.get('legal_freeze'),'Residual resolution requires a frozen legal baseline')
    check_frozen_mapping(reg)
    check(isinstance(reply,dict) and set(reply)=={'model_id','local_provisions'} and reply['model_id']==reg['model_id'],'Wrong adaptation envelope; return only model_id and local_provisions, no retrieval or remapping')
    rows=reply['local_provisions'];check(isinstance(rows,list),'Local provisions must be an array of target entries')
    allowed=set(keys);check(len(allowed)==len(keys) and allowed<=set(reg['targets']),'Invalid adaptation target scope')
    check(not any(reg['records'][k]['assessment']=='NON_NORMATIVE' for k in allowed),'NON_NORMATIVE is not an adaptation target')
    anchors=set(selected_basis(reg));seen=set();trial=copy.deepcopy(reg)
    for row in rows:
        check(isinstance(row,dict) and set(row)=={'target_key','adaptations'},'Adaptation entry must contain only target_key and adaptations')
        k=row['target_key'];check(k in allowed and k not in seen,'Unknown, duplicate or unrequested adaptation target');seen.add(k)
        validate_local_provisions(row['adaptations'],visible,anchors)
        validate_adaptation_identifiers(row,reg['targets'],reg.get(sp.FIELD))
        if row['adaptations']:trial['local_provisions'][k]=copy.deepcopy(row['adaptations'])
        else:trial['local_provisions'].pop(k,None)
    check(seen==allowed,'Incomplete adaptation patch')
    check_frozen_mapping(trial)
    reg.clear();reg.update(trial)


def verify_sequential_state(r,folder,reg,sources,reverse,budget,strict=False,semantic_pkg=None,args=None):
    """Replay the frozen legal baseline and every separate, bounded overlay patch."""
    check('admissibility' not in reg and 'adaptation_inheritance_candidates' not in reg and not reg.get('keyword_model_pending'),'Retired mapping or adaptation overlay; use a fresh audit')
    freeze=reg.get('legal_freeze')
    if not freeze:
        check(not strict,'Missing frozen legal baseline')
        return 0
    check(runtime.digest(freeze)==reg.get('legal_freeze_sha256'),'Legal freeze changed')
    journal=reg.get('review_journal',[]);i=freeze['review_round']
    check(0<=i<len(journal),'Missing legal review at freeze')
    event=journal[i];snap=event['snapshot']
    check((event['review']['verdict']=='PASS' or bg.active(reg) and event['review']['verdict']=='REVISE' and 'mapping_handoff' in freeze) and event['plan']['mode']=='FULL' and not snap.get('adaptation_phase') and freeze['snapshot_sha256']==runtime.digest(snap) and freeze['records']==snap['records'],'Frozen baseline differs from independent legal review')
    check(not any('adaptations' in v for v in freeze['records'].values()),'Legal baseline includes adaptation')
    assigned=approved_adaptation_targets(reg)
    if reg.get('semantic_freeze'):
        check_semantic_freeze(reg)
    if reg.get('adaptation_started') or reg.get('phase2_history') or strict:
        check_semantic_freeze(reg)
        check(all(e['snapshot'].get('semantic_freeze_sha256')==reg['semantic_freeze_sha256'] for e in journal[i+1:]),'Adaptation review not bound to approved I/O')
    check(freeze['requests_sha256']==runtime.digest(reg['requests'])==runtime.digest(snap['requests']) and freeze['source_fingerprints']==snap['source_fingerprints']=={k:runtime.digest(v) for k,v in sources.items()},'Sources or requests changed after legal freeze')
    check(freeze['official_registry_sha256']==runtime.digest({k:runtime.digest(v) for k,v in sources.items() if v['kind'] not in ('STTR','official_document')}),'Frozen official registry digest changed')
    check(all(e['snapshot'].get('adaptation_phase') for e in journal[i+1:]),'Ordinary legal review after freeze')
    state={};events=reg.get('phase2_history',[]);counts=collections.Counter();last_review=i
    for n,e in enumerate(events,1):
        kind=e['kind'];check(kind in ('INITIAL','REFINEMENT'),'Unknown residual event')
        counts[kind]+=1;check(e['sequence']==n and e['attempt']==counts[kind],'Residual event sequence changed')
        check((kind=='INITIAL' and n==1 and bool(assigned)) or (kind!='INITIAL' and (counts['INITIAL']==1 or not assigned)),'Invalid semantic/adaptation phase ordering')
        check(e.get('semantic_freeze_sha256')==reg['semantic_freeze_sha256'],'Adaptation patch not bound to approved I/O')
        j=e['review_round'];check(last_review<=j<len(journal),'Invalid residual review reference');last_review=j
        prev=journal[j];check(prev['snapshot'].get('local_provisions',{})==state and prev['snapshot']['records']==freeze['records'],'Residual review does not match previous effective state')
        if kind!='INITIAL':check(prev['snapshot'].get('adaptation_phase') and prev['review']['verdict']=='REVISE' and e['reviewer_issues']==prev['review']['issues'],'Refinement feedback differs from independent adaptation review')
        else:check(j==i and (prev['review']['verdict']=='PASS' or bg.active(reg) and prev['review']['verdict']=='REVISE'),'Initial adaptation needs frozen Mapping review or bounded handoff')
        keys=e['target_keys'];check(len(keys)==len(set(keys)) and set(keys)==set(e['before_provisions'])==set(e['after_provisions']) and e['before_provisions']=={k:state.get(k,[]) for k in keys},'Residual patch scope changed')
        if kind=='INITIAL':check(keys==approved_adaptation_targets(reg),'Initial residual pass differs from approved adaptation handoff')
        else:check(keys==adaptation_refinement_targets(reg,prev['review']),'Refinement targets differ from reviewer assignment')
        prefix=folder/e['prefix'];check(prefix.parent==folder and prefix.name.startswith('phase2_'),'Invalid residual receipt path')
        check(set(e['receipt'])=={'request','response'},'Missing residual receipt')
        for name,h in e['receipt'].items():check(r.sha(prefix.with_suffix('.'+name+'.json').read_bytes())==h,'Residual transport changed')
        request=r.read(prefix.with_suffix('.request.json'))
        user=request.get('input',request.get('messages'))[-1]['content']
        if isinstance(user,list):user=user[-1]['text']
        sent=json.loads(user.split('(JSON):\n',1)[-1])
        check(sent.get('reviewed_interface')==wire_protocol.translate(check_semantic_freeze(reg)['reviewed_interface'],reg.get(wire_protocol.FIELD,{})),'Adaptation request lost approved interface context')
        reply=r.convert_refs(wire_protocol.decode(runtime.parse_result(r.read(prefix.with_suffix('.response.json')),r.require),reg.get(wire_protocol.FIELD,{})),reverse)
        trial={**reg,'local_provisions':copy.deepcopy(state)}
        validate_phase_patch(trial,reply,keys,sources,sources,r,None,kind,prev['review']['issues'])
        check(e['after_provisions']=={k:trial['local_provisions'].get(k,[]) for k in keys},'Residual response differs from retained patch')
        changed=[k for k in keys if state.get(k,[])!=trial['local_provisions'].get(k,[])]
        check(e['changed_targets']==changed,'Residual patch impact changed');state=trial['local_provisions']
        if changed or kind=='INITIAL':
            if j+1<len(journal):check(journal[j+1]['snapshot']['local_provisions']==state and journal[j+1]['snapshot'].get('adaptation_phase'),'Missing independent review of residual patch')
            else:check(not strict and set(reg.get('review_recheck_targets',[]))==set(changed or keys),'Unreviewed residual patch')
    check(counts['INITIAL']<=1 and counts['REFINEMENT']<=budget,'Residual budget exceeded')
    check(state==reg['local_provisions'],'Local registry differs from reviewed overlay');check_frozen_mapping(reg)
    if strict:
        check(reg.get('adaptation_started') and journal[-1]['snapshot'].get('adaptation_phase') and final_review(reg,sources)['verdict']=='PASS','Unresolved residual assessment')
        check(not assigned or counts['INITIAL']==1,'Missing initial residual assessment')
    return counts['REFINEMENT']


def verification_queue(reg,sources,r):
    selected=selected_basis(reg)
    gates=r.scope362.strict_source_blockers({'source_decisions':[{'source_id':s,'decision':'INCLUDE'} for s,v in selected.items()]},sources)
    hard,deferred=source_verification.split(gates,sources)
    check(not hard,'Non-deferrable source blocker')
    return source_verification.queue(reg,sources,deferred,selected)


def adaptation_refinement_targets(reg,review):
    """Only reviewer-assigned targets may be edited; all others are read-only."""
    if review.get('verdict')!='REVISE':return []
    affected={k for issue in review['issues'] for k in issue['target_keys']}
    check(affected<=set(reg['targets']),'Unknown refinement target')
    return [k for k in reg['targets'] if k in affected and reg['records'][k]['assessment']!='NON_NORMATIVE']

def next_adaptation_correction(reg,review,budget):
    issues=review.get('issues',[])
    used=sum(e['kind']=='REFINEMENT' for e in reg.get('phase2_history',[]))
    if issues and not adaptation_refinement_targets(reg,review):return None,[],'NON_NORMATIVE_MAPPING_DEFECT_REQUIRES_REVIEW'
    if issues and used<budget:return 'REFINEMENT',issues,None
    return None,[],'ADAPTATION_REFINEMENT_BUDGET_EXHAUSTED_OR_UNRESOLVED'


def literal_parents(sid,sources):
    row=sources[sid]; child=' '.join(row.get('text','').split())
    return [p for p in row.get('parent_ids',[]) if p in sources and child and child in ' '.join(sources[p].get('text','').split())]


def covering_ids(sid,sources,allowed):
    if sid in allowed:return {sid}
    return set(literal_parents(sid,sources))&set(allowed)


def assemble(reg,sources,pkg,r,defer_verification=False):
    """Literal deterministic union, never a semantic inference or an LLM call."""
    selected=selected_basis(reg); decisions=[];issues=[]
    for sid,v in selected.items():
        if hd.is_historical(sources[sid]) and not hd.anchors(sources[sid],{k:sources[k] for k in selected}):
            issues.append({'target_keys':v['targets'],'source_ids':[sid],'description':'Historical definition lacks retained active legal text explicitly incorporating that term, article and historical date','repair_hint':'Retain the actual current historical reference or exclude the historical definition; do not borrow a definition by analogy.'})
        parents=[p for p in literal_parents(sid,sources) if p in selected]
        # Outermost selected ancestor, not a nested ancestor already covered itself.
        covers=[p for p in parents if not any(a in parents for a in literal_parents(p,sources))]
        if covers:
            cover=covers[0]
        else:cover=None
        decisions.append({'source_id':sid,'covered_by':cover,'target_keys':v['targets']})
    d={'model_id':pkg['model_id'],'source_decisions':decisions}
    # Do not silently add an unreviewed lead-in, cumulative item, or parent.
    for err in r.scope362.normative_completeness({'source_decisions':[{'source_id':sid,'decision':'INCLUDE'} for sid in selected]},sources):
        ids=err['ids'];ks=sorted({k for s in ids if s in selected for k in selected[s]['targets']}) or list(reg['targets'])
        issues.append({'target_keys':ks,'source_ids':ids,'description':err['description'],'repair_hint':'Repair the affected mapping basis using actual supplied normative context; then repeat independent review.'})
    # Verify all retained basis, including a child covered by a selected parent.
    gate=r.scope362.strict_source_blockers({'source_decisions':[{'source_id':s,'decision':'INCLUDE'} for s,v in selected.items()]},sources)
    variants=collections.defaultdict(set)
    for sid in selected:
        v=sources[sid]
        if v.get('historical_family'):variants[('historical',v['historical_family'])].add(v.get('historical_variant'))
        if v.get('edition_group'):variants[('edition',v['edition_group'])].add(v.get('edition_variant'))
        if v.get('alignment_status')=='ALIGNED_BY_NORMATIVE_EQUIVALENCE' and v.get('alignment_model_id')!=pkg['model_id']:gate.append({'kind':'EQUIVALENCE_SCOPE_MISMATCH','source_id':sid})
        if re.fullmatch(r'(?is)(?:Bijlage [^\n]+\s*)?\[?Vervallen\]?\.?',v.get('text','').strip()):gate.append({'kind':'REPEAL_MARKER_NOT_NORM','source_id':sid})
    for family,vs in variants.items():
        if len(vs)>1:gate.append({'kind':'HISTORICAL_VARIANT_OVERLAP','family':list(family),'variants':sorted(str(v) for v in vs)})
    if defer_verification:gate,_=source_verification.split(gate,sources)
    if issues or gate:return d,None,issues,gate
    corpus=r.legal_projection(d,sources,pkg)
    check(not r.legal_projection_check(corpus,pkg),'Invalid deterministic literal corpus')
    return d,corpus,[],[]

# Global review journal: each independent verdict covers the current full registry.
REVIEW_FILES=('mapping_review_payload.private.json','mapping_review.receipt.json','mapping_review.request.json','mapping_review.response.json')

def review_snapshot(reg,sources):
    return {'records':copy.deepcopy(reg['records']),'requests':copy.deepcopy(reg['requests']),
            'source_ids':list(sources),'source_fingerprints':{k:runtime.digest(v) for k,v in sources.items()},
            'feedback':copy.deepcopy(reg.get('review_feedback',[])),
            'repair_targets':list(reg.get('review_recheck_targets',[])),
            **({'adaptation_phase':True,'legal_freeze_sha256':reg['legal_freeze_sha256'],'local_provisions':copy.deepcopy(reg['local_provisions']),**({'semantic_freeze_sha256':reg['semantic_freeze_sha256']} if reg.get('semantic_freeze') else {})} if reg.get('phase2_history') or reg.get('adaptation_started') else {})}

def snapshot_records(snap):
    rows=copy.deepcopy(snap['records'])
    for k,v in snap.get('local_provisions',{}).items():rows[k]['adaptations']=copy.deepcopy(v)
    return rows

def snapshot_registry(reg,snap):
    return {'policy':POLICY,'model_id':reg['model_id'],'targets':reg['targets'],
            'records':snap['records'],'requests':snap['requests'],**{k:reg[k] for k in ('external_io_targets','input_behavior_profiles','input_encoding_profiles','external_input_types',sp.FIELD,wire_protocol.FIELD,bg.FIELD,'mapping_replay','semantic_freeze','semantic_freeze_sha256') if k in reg}}

def evidence_ids(row):
    return {b['source_id'] for b in row['basis']}|{sid for q in row.get('semantic_referrals',[]) for sid in q['source_ids']}

def review_state(ts,journal):
    state={k:{'status':'PENDING'} for k in ts}
    for index,event in enumerate(journal):
        result=event['review'];keys=event['plan']['target_keys'];snap=event['snapshot'];check(event['plan']['mode']=='FULL' and len(keys)==len(ts) and set(keys)==set(ts),'Non-global review journal entry');issues={k for i in result['issues'] for k in i['target_keys']}
        rows=snapshot_records(snap);source_hash=runtime.digest(snap['source_fingerprints'])
        for k in keys:
            status=('PASS' if k not in issues else 'REVISE') if result['verdict'] in ('PASS','REVISE') else ('BLOCK' if result['verdict']=='BLOCK' else 'PENDING')
            state[k]={'status':status,'record_sha256':runtime.digest(rows[k]),'source_snapshot_sha256':source_hash,'review_round':index,'issues':[copy.deepcopy(i) for i in result['issues'] if k in i['target_keys']]}
    return state

def same_review_evidence(a,b):
    return all(a.get(k)==b.get(k) for k in ('records','requests','source_fingerprints','adaptation_phase','legal_freeze_sha256','local_provisions','semantic_freeze_sha256'))

def review_plan(reg,snap,journal,view,sources):
    """Every independent mapping/adaptation review covers the current registry."""
    reason='INITIAL_REVIEW' if not journal else 'GLOBAL_REVIEW_AFTER_REPAIR'
    if snap.get('adaptation_phase'):
        reason='ADAPTATION_REFINEMENT_CUMULATIVE_REVIEW' if any(f.get('kind')=='ADAPTATION_REFINEMENT' for f in snap['feedback']) else 'SEQUENTIAL_ADAPTATION_CUMULATIVE_REVIEW'
    return {'mode':'FULL','target_keys':list(reg['targets']),'reason':reason}

def current_review_state(reg,sources,view):
    journal=reg.get('review_journal',[]);state=review_state(reg['targets'],journal)
    if journal:
        snap=review_snapshot(reg,sources);last=journal[-1]
        if snap['repair_targets'] or not same_review_evidence(last['snapshot'],snap):
            plan=review_plan(reg,snap,journal,view,sources)
            for k in plan['target_keys']:
                state[k]={**state[k],'status':'PENDING','invalidation_reason':plan['reason']}
    return state

def legal_review_referrals(reg,journal=None):
    if not reg.get('legal_freeze'):return []
    journal=reg.get('review_journal',[]) if journal is None else journal
    return copy.deepcopy(journal[reg['legal_freeze']['review_round']]['review'].get('semantic_referrals',[]))


def review_history_context(journal,aliases,r):
    # Full snapshots remain in the private journal. The LLM gets past findings
    # and changed target IDs, never duplicate copies of complete records.
    out=[]
    for i,e in enumerate(journal):
        previous=snapshot_records(journal[i-1]['snapshot']) if i else {}
        current=snapshot_records(e['snapshot'])
        changed=[k for k,v in current.items() if k in previous and previous[k]!=v]
        out.append({'round':i+1,'phase':'ADAPTATION' if e['snapshot'].get('adaptation_phase') else 'MAPPING','verdict':e['review']['verdict'],'issues':e['review']['issues'],'changed_targets':changed})
    return r.convert_refs(out,aliases)

def review_payload(r,view,reg,sources,aliases,local_index,ext_index,initial_ids,snap,plan,journal,scope):
    check(plan['mode']=='FULL' and plan['target_keys']==list(reg['targets']), 'Only full global review is supported')
    pl,visible=payload(r,view,reg,sources,aliases,local_index,ext_index,initial_ids,feedback=snap['feedback'],scope=scope)
    pl['_initial_source_ids']=sorted(pl['_initial_source_ids'])
    pl['review_scope']=copy.deepcopy(plan)
    if journal:pl['prior_review_history']=review_history_context(journal,aliases,r)
    if snap.get('adaptation_phase'):
        check(reg.get('legal_freeze_sha256')==snap['legal_freeze_sha256'],'Adaptation review lacks frozen baseline')
        pl['resolution_phase']='ADAPTATION'
        if bg.active(reg):
            pl['mapping_handoff']=r.convert_refs(reg['legal_freeze']['mapping_handoff'],aliases)
            bg.frozen_context(pl,reg,sources,aliases,r)
        check(snap.get('semantic_freeze_sha256')==reg.get('semantic_freeze_sha256'),'Adaptation review lacks approved interface binding')
        attach_reviewed_interface(pl,reg)
    else:pl['resolution_phase']='LEGAL_GROUNDING'
    return pl,visible

def review_reasoning_args(a,role,journal,payload):
    """v4.5: first adaptation review only; validation repairs use Medium."""
    if not getattr(a,'frontloaded_high_review',False):return a
    phase_is_adaptation=role==ADAPTATION_REVIEW_ROLE
    first=not any(bool(e['snapshot'].get('adaptation_phase'))==phase_is_adaptation for e in journal)
    local=copy.copy(a)
    local.reasoning_effort='high' if phase_is_adaptation and first and 'review_validation_feedback' not in payload else 'medium'
    return local

def review_once(r,a,folder,pl,reg,sources,reverse,plan):
    role=ADAPTATION_REVIEW_ROLE if pl.get('resolution_phase')=='ADAPTATION' else REVIEW_ROLE
    for attempt in range(a.validation_rounds+1):
        try:
            review_journal=reg.get('review_journal',[])
            round_number=1+sum(bool(e['snapshot'].get('adaptation_phase'))==(role==ADAPTATION_REVIEW_ROLE) for e in review_journal)
            context={'model_id':reg['model_id'],'stage':'adaptation_review' if role==ADAPTATION_REVIEW_ROLE else 'legal_mapping_review','round':round_number,'round_type':'review','sequence':len(review_journal)+1,'validation_attempt':attempt+1,'review_mode':plan['mode'],'target_count':len(plan['target_keys'])}
            review_args=review_reasoning_args(a,role,review_journal,pl)
            raw=runtime.call(role,pl,review_args,folder/REVIEW_ROLE,r.ROOT,r.dump,r.read,r.require,log_context=context)
            result=validate_review(r.convert_refs(raw,reverse),reg['targets'],sources,plan,reg,adaptation_phase=role==ADAPTATION_REVIEW_ROLE,prior_referrals=legal_review_referrals(reg))
            body=runtime.body_for(role,pl,review_args,r.ROOT);check(r.read(folder/f'{REVIEW_ROLE}.request.json')==body,'Review request mismatch')
            resp=folder/f'{REVIEW_ROLE}.response.json';check(wire_protocol.decode(runtime.parse_result(r.read(resp),r.require),pl.get(wire_protocol.FIELD,{}))==raw,'Review response mismatch')
            receipt={'policy':POLICY,'endpoint':a.endpoint,'payload_sha256':runtime.digest(pl),'body_sha256':runtime.digest(body),'response_sha256':r.sha(resp.read_bytes()),'criteria_sha256':r.sha((r.ROOT/'prompts'/f'{role}.txt').read_bytes()),'review':result}
            r.dump(folder/f'{REVIEW_ROLE}.receipt.json',receipt);r.dump(folder/'mapping_review_payload.private.json',pl)
            return result
        except (ValueError,TypeError,KeyError,AttributeError) as e:
            runtime.emit('VALIDATION_ERROR',run_id=getattr(a,'run_id',None),model_id=reg['model_id'],phase=runtime.PHASE_BY_ROLE[role],stage='adaptation_review' if role==ADAPTATION_REVIEW_ROLE else 'legal_mapping_review',role=role,validation_attempt=attempt+1,error=str(e)[:500])
            if attempt==a.validation_rounds:raise
            pl={**pl,'review_validation_feedback':str(e)}

def review_round_folder(folder,index):return folder/'mapping_review_rounds'/f'{index:04d}'

def record_review(r,folder,reg,snap,plan,result):
    journal=reg.setdefault('review_journal',[]);dest=review_round_folder(folder,len(journal));dest.mkdir(parents=True,exist_ok=True)
    files={}
    for name in REVIEW_FILES:
        shutil.copyfile(folder/name,dest/name);files[name]=r.sha((dest/name).read_bytes())
    journal.append({'snapshot':snap,'plan':plan,'review':result,'files':files})
    reg['review_recheck_targets']=[]
    return review_state(reg['targets'],journal)

def final_review(reg,sources):
    journal=reg.get('review_journal',[]);check(bool(journal),'No mapping review history')
    last=journal[-1];state=review_state(reg['targets'],journal)
    check(last['plan']['mode']=='FULL' and set(last['plan']['target_keys'])==set(reg['targets']), 'Full global review required')
    check(same_review_evidence(last['snapshot'],review_snapshot(reg,sources)) and not reg.get('review_recheck_targets'),'Review evidence or pending repairs changed')
    result=copy.deepcopy(last['review'])
    if result['verdict']=='PASS':
        rows=effective_records(reg)
        check(all(v['status']=='PASS' and v['record_sha256']==runtime.digest(rows[k]) and v['source_snapshot_sha256']==runtime.digest(last['snapshot']['source_fingerprints']) for k,v in state.items()),'Global review coverage not complete for current evidence')
    return result

def verify_review_history(r,a,folder,reg,sources,view,aliases,local_index,ext_index,initial_ids,scope,strict_latest=False,prompt_root_override=None):
    # Replay every independent verdict from exact saved request and raw response.
    # Prior snapshots are private and retained to reconstruct each full review.
    prior=[];reverse={v:k for k,v in aliases.items()}
    origin=folder/'semantic_replay_origin.private.json'
    replay_protocol=r.read(origin)['original_configuration']['protocol'] if origin.is_file() else None
    historical=replay_protocol=='4.0'  # only v4.0 used the pre-handoff review schema
    prompt_root=prompt_root_override or (r.ROOT/('legacy_v40' if historical else 'legacy_v42') if replay_protocol in ('4.0','4.2') else r.ROOT)
    for index,event in enumerate(reg.get('review_journal',[])):
        snap=event['snapshot'];ids=snap['source_ids'];check(len(ids)==len(set(ids)) and set(ids)==set(snap['source_fingerprints']) and set(ids)<=set(sources),'Invalid reviewed source snapshot')
        sv={s:sources[s] for s in ids};check(snap['source_fingerprints']=={k:runtime.digest(v) for k,v in sv.items()},'Historical review source changed')
        sr=snapshot_registry(reg,snap)
        if snap.get('adaptation_phase'):
            sr.update(legal_freeze=reg.get('legal_freeze'),legal_freeze_sha256=reg.get('legal_freeze_sha256'),local_provisions=copy.deepcopy(snap['local_provisions']))
        validate_registry(sr,reg['targets'],sv,r)
        plan=review_plan(sr,snap,prior,view,sv);check(plan==event['plan'],'Global review plan changed')
        pl,visible=review_payload(r,view,sr,sv,aliases,local_index,ext_index,initial_ids,snap,plan,prior,scope)
        dest=review_round_folder(folder,index);check(set(event['files'])==set(REVIEW_FILES),'Missing round receipt files')
        for name,h in event['files'].items():check(r.sha((dest/name).read_bytes())==h,'Historical review artifact changed: '+name)
        saved=r.read(dest/'mapping_review_payload.private.json')
        if 'review_validation_feedback' in saved:pl['review_validation_feedback']=saved['review_validation_feedback']
        check(saved==pl,'Historical review evidence changed')
        role=ADAPTATION_REVIEW_ROLE if pl.get('resolution_phase')=='ADAPTATION' else REVIEW_ROLE
        body=runtime.body_for(role,pl,review_reasoning_args(a,role,prior,pl),prompt_root);check(r.read(dest/'mapping_review.request.json')==body,'Historical review request changed')
        resp=dest/'mapping_review.response.json';result=validate_review(r.convert_refs(wire_protocol.decode(runtime.parse_result(r.read(resp),r.require),pl.get(wire_protocol.FIELD,{})),reverse),reg['targets'],visible,plan,sr,adaptation_phase=role==ADAPTATION_REVIEW_ROLE,historical=historical,prior_referrals=legal_review_referrals(sr,prior))
        expected={'policy':POLICY,'endpoint':a.endpoint,'payload_sha256':runtime.digest(pl),'body_sha256':runtime.digest(body),'response_sha256':r.sha(resp.read_bytes()),'criteria_sha256':r.sha((prompt_root/'prompts'/f'{role}.txt').read_bytes()),'review':result}
        check(r.read(dest/'mapping_review.receipt.json')==expected and event['review']==result,'Historical review receipt invalid')
        prior.append(event)
    state=review_state(reg['targets'],prior)
    if strict_latest:
        check(bool(prior) and prior[-1]['plan']['mode']=='FULL','Missing final full global review');dest=review_round_folder(folder,len(prior)-1)
        for name in REVIEW_FILES:check((folder/name).read_bytes()==(dest/name).read_bytes(),'Latest review artifact differs from journal')
        check(r.read(folder/'review_registry.private.json')==state,'Review Registry changed')
    return state

def pipeline_digest(root):
    # Bind the complete active implementation, not just prompt text.
    return runtime.digest({name:runtime.digest((root/name).read_bytes().hex()) for name in ('rgsa.py','corpus_expansion.py','rgsa_legacy.py','three_level_mapping.py','modular_review.py','source_policy_v362.py','scope_boundary_v362.py','compact_legal.py','mapping_refinement.py','semantic_alignment.py','reference_input_semantics.py','reference_output_semantics.py','fixed_inputs.py','reference_input_behavior.py','reference_input_encoding.py','reference_input_domain.py','reference_execution_semantics.py','reachability_projection.py','audit_rule_reachability.py','replay_compact_grid.py','sttr_metadata_extractor.py','keyword_resolution.py','historical_definitions.py','active_definitions.py','structural_pruning.py','reasoning_state.py','input_domain_constraints.py','source_verification.py','wire_protocol.py','unified_retrieval.py','rgsa_keyword_catalog/search_laws.py','rgsa_keyword_catalog/build_search.py','semantic_replay.py','semantic_replay_v4_baseline.json','semantic_replay_v42_baseline.json','bounded_grounding.py','mapping_replay.py')})

def approval_sha(status):
    return runtime.digest({k:v for k,v in status.items() if k!='approval_sha256'})

def run_model(r,a,folder,base,pkg,p,raw,scope,scoped_cat,scoped_ext,initial_sources,sttr,aliases,view,local_index,ext_index,identity,config,finish):
    # Verify original XML/package first (caller). Restrict only the in-memory
    # audit projection. No fixed-input STTR records enter any LLM role.
    original_pkg=pkg
    pkg,semantic_pkg,fixed_receipt=fixed_inputs.project(original_pkg,raw)
    # Local semantic evidence uses fixed-input projection, before empirical reachability pruning.
    bg.attach_semantic_projection(semantic_pkg,pkg)
    # The reference interface, not frontend navigation, defines this task.
    # Current packages have no independently verified cross-input restrictions.
    semantic_pkg.pop('input_domain_constraints',None)
    reach_receipt=None
    if fixed_receipt['model_eligibility']!='CONSTANT_OUTPUT':
        check(config['reachability_registry_sha256']==a.rule_reachability_registry_sha256,'Reachability registry identity changed')
        reach_receipt=reachability_projection.apply(original_pkg,pkg,a.rule_reachability_registry,config['reachability_registry_sha256'])
    projection=pkg['audit_only']['reference_model']['index']
    receipts=[('fixed_inputs.private.json',fixed_receipt),('dmn_projection.private.json',projection)]
    if reach_receipt is not None:receipts.append((reachability_projection.RECEIPT,reach_receipt))
    for name,obj in receipts:
        f=folder/name
        if f.exists():check(r.read(f)==obj,'Fixed-input projection receipt changed; use fresh --out: '+name)
        else:r.dump(f,obj)
    runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=pkg['model_id'],phase='PREFLIGHT',stage='fixed_input_projection',engine='python',model_eligibility=fixed_receipt['model_eligibility'],fixed_input_count=len(fixed_receipt['fixed_inputs']),**fixed_receipt['counts'])
    if fixed_receipt['model_eligibility']=='CONSTANT_OUTPUT':
        # Pre-LLM eligibility decision. Never create a Mapping Registry or a
        # candidate projection for a model excluded from the experimental task.
        check(not (folder/'registry.json').exists() and not (folder/'projection').exists(),
              'Constant-output exclusion requires a fresh --out directory')
        return finish('CONSTANT_OUTPUT',reason='PROVEN_CONSTANT_TERMINAL',
                      constant_output=fixed_receipt['constant_output'],
                      fixed_projection_sha256=r.sha((folder/'fixed_inputs.private.json').read_bytes()),
                      reference_sha256=r.sha(raw),package_sha256=r.sha(p.read_bytes()),
                      counts=fixed_receipt['counts'],llm_requests=0)
    runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=pkg['model_id'],phase='PREFLIGHT',stage='rule_reachability_projection',engine='python',**reach_receipt['counts'])
    behavior_receipt=input_behavior.attach(original_pkg,pkg,semantic_pkg,a.reference_input_behavior_registry)
    check(config['reference_input_behavior_sha256']==behavior_receipt['registry_sha256'],'Input behavior registry identity changed')
    profile_map={'INPUT:'+k:v for k,v in pkg[input_behavior.ATTACHMENT].items()}
    encoding_map={'INPUT:'+k:v for k,v in pkg[input_encoding.ATTACHMENT].items()}
    interface_context={'external_io_targets':[*profile_map,'OUTPUT'],'input_behavior_profiles':profile_map,'input_encoding_profiles':encoding_map,'external_input_types':{'INPUT:'+i['name']:i['type_ref'] for i in semantic_pkg['interface_source_metadata']['inputs']}}
    domain_receipt=input_domain.attach(original_pkg,pkg,semantic_pkg)
    f=folder/input_domain.RECEIPT
    if f.exists():check(r.read(f)==domain_receipt,'Reference input domains changed; use fresh --out')
    else:r.dump(f,domain_receipt)
    runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=pkg['model_id'],phase='PREFLIGHT',stage='reference_input_domain',engine='python',input_count=len(domain_receipt['profiles']),policy=input_domain.POLICY)
    f=folder/'reference_input_behavior.private.json'
    if f.exists():check(r.read(f)==behavior_receipt,'Input behavior receipt changed; use fresh --out')
    else:r.dump(f,behavior_receipt)
    runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=pkg['model_id'],phase='PREFLIGHT',stage='reference_input_behavior_registry',engine='python',input_count=len(profile_map),presence_only_count=sum(input_behavior.encoding_resolvable(p) for p in profile_map.values()),reference_exposure='L2')
    initial_sources={k:v for k,v in initial_sources.items() if k not in sttr}
    sttr=r.metadata_sources(pkg);initial_sources.update(sttr)
    keyword_catalog=getattr(a,'keyword_catalog',None)
    aliases=r.alias_map(scoped_cat,scoped_ext,sttr)
    if keyword_catalog:aliases=keyword_catalog.aliases(aliases)
    view=r.compact_model(pkg,aliases)
    local_index,ext_index=r.retrieval_index(scoped_cat,scoped_ext,aliases)
    r.dump(folder/'source_aliases.json',{v:k for k,v in aliases.items()})
    pruning=sp.plan(original_pkg,pkg,reach_receipt,reachability_registry=a.rule_reachability_registry);f=folder/sp.RECEIPT
    if f.exists():check(r.read(f)==pruning,'Structural mapping pruning changed; use fresh --out')
    else:r.dump(f,pruning)
    interface_context[sp.FIELD]=pruning
    wire=wire_protocol.inventory(original_pkg)
    interface_context[wire_protocol.FIELD]=wire
    semantic_pkg[wire_protocol.FIELD]=wire
    if config.get('protocol')=='4.11':
        interface_context[bg.FIELD]=True
    r.dump(folder/'wire_aliases.private.json',{v:k for k,v in wire.items()})
    runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=pkg['model_id'],phase='PREFLIGHT',stage='structural_mapping_target_pruning',engine='python',**pruning['counts'])
    ts=targets(pkg,pruning);exp=r.expected(pkg);mid=pkg['model_id'];rp=folder/'registry.json';reverse={v:k for k,v in aliases.items()};allcat={**scoped_cat,**scoped_ext,**sttr};sources=dict(initial_sources);initial_ids=list(initial_sources)
    if a.dry_run:
        check(not rp.exists(),'Dry-run requires a separate --out directory');reg={'model_id':mid,'policy':POLICY,'targets':ts,'records':{},'requests':{},**interface_context}
        chunks=mapping_groups(list(ts),ts,exp,a,r,initial=True);first=chunks[0]
        pl,_=payload(r,view,reg,sources,aliases,local_index,ext_index,initial_ids,first,scope=scope);body=runtime.body_for(mapping_role(first),pl,a,r.ROOT)
        r.dump(folder/'dry_run_request.json',body);r.dump(folder/'dry_run_plan.json',{'mapping_chunks':chunks,'mapping_roles':[mapping_role(g) for g in chunks],'mapping_mode':getattr(a,'mapping_mode','auto'),'mapping_target_limit':mapping_target_limit(a),'reasoning_profile':getattr(a,'reasoning_profile',None),'initial_reasoning_effort':body.get('reasoning_effort',(body.get('reasoning') or {}).get('effort')),'levels':dict(collections.Counter(t['level'] for t in ts.values())),'initial_source_count':len(sources),'request_utf8_bytes':len(runtime.canonical(body).encode()),'estimated_rate_limit_tokens':runtime.reservation(body,a),'fixed_input_projection':fixed_receipt['counts'],'reachability_projection':reach_receipt['counts'],'structural_mapping_pruning':pruning['counts'],'stages':['fixed_input_projection','rule_reachability_projection','structural_mapping_target_pruning','reference_input_domain',*[mapping_role(g) for g in chunks],'targeted_mapping_validation_repair_if_needed','mapping_levels_refinement_if_needed','mandatory_final_source_remapping_if_needed','unified_source_retrieval_and_remapping_if_needed','mapping_review','review_directed_retrieval_if_budget_remains','global_mapping_review_after_each_repair_if_needed','legal_grounding_freeze','python_assembly','semantic_alignment','semantic_alignment_review','targeted_semantic_repair_if_needed','semantic_freeze',RESIDUAL_ROLE+'_if_needed','adaptation_review','reviewer_directed_adaptation_refinement_if_needed','adaptation_freeze','provisional_candidate_if_source_verification_pending','final_source_verification_gate']})
        return finish('DRY_RUN_NOT_AUDITED',nodes=len(exp),rules=sum(map(len,exp.values())),model_targets=0,fixed_inputs=len(fixed_receipt['fixed_inputs']),excluded_rules=len(fixed_receipt['excluded_rules']),free_inputs=fixed_receipt['counts']['free_inputs'],reachability_excluded_rule_count=reach_receipt['counts']['excluded_unreachable_rules'],reference_scope_selection=reachability_projection.EXPOSURE,removed_constant_nodes=fixed_receipt['counts']['removed_constant_nodes'],removed_constant_rules=fixed_receipt['counts']['removed_constant_rules'],**pruning['counts'],mapping_chunks=len(chunks),request_utf8_bytes=len(runtime.canonical(body).encode()),estimated_rate_limit_tokens=runtime.reservation(body,a))
    replay_only=bool(getattr(a,'semantic_replay',False))
    check(replay_only or not (folder/'semantic_replay_origin.private.json').exists(),'Resume imported audits with the dedicated Semantic Alignment Replay command')
    if replay_only:check(a.resume and rp.exists(),'Semantic replay requires a verified imported registry')
    if a.resume and rp.exists():
        reg=r.read(rp);check(reg.get('identity')==identity and reg.get('targets')==ts and reg.get('policy')==POLICY and all(reg.get(k)==v for k,v in interface_context.items()),'Registry identity or input behavior changed; use fresh --out')
        for sid,digest in reg['source_fingerprints'].items():
            candidate=allcat.get(sid) or (keyword_catalog.records.get(sid) if keyword_catalog else None)
            check(candidate is not None and runtime.digest(candidate)==digest,'Previously used source changed: '+sid);sources[sid]=candidate
        if keyword_catalog:keyword_resolution.verify_used(r,scope,sources,sttr,reg,keyword_catalog,a.keyword_rounds,replay=True)
        verify_review_history(r,a,folder,reg,sources,view,aliases,local_index,ext_index,initial_ids,scope)
        verify_sequential_state(r,folder,reg,sources,reverse,getattr(a,'adaptation_rounds',0),semantic_pkg=semantic_pkg,args=a)
        verify_source_round_budget(reg,a.source_rounds)
        if reg.get('mapping_replay'):
            import mapping_replay as mr
            mr.verify_origin(r,folder,reg,config,sources)
        verify_legal_repair_budget(reg,a.rounds)
        previous=r.read(folder/'status.json') if (folder/'status.json').is_file() else {}
        if previous.get('status') in (source_verification.READY,source_verification.PENDING):
            verify_ready(r,folder,original_pkg,base,previous,allow_provisional=True);return finish(previous['status'],**{k:v for k,v in previous.items() if k not in ('status','model_id')})
    else:
        check(not rp.exists(),'Registry-first no-resume requires a fresh --out directory')
        reg={'model_id':mid,'policy':POLICY,'identity':identity,'targets':ts,'records':{},'requests':{},'scheduled':{},'pending_refinement':[],'history':[],'review_journal':[],'review_recheck_targets':[],**interface_context}
        if getattr(a,'mapping_replay_seed',None):
            import mapping_replay as mr
            mr.import_seed(r,a,folder,reg,sources,allcat,keyword_catalog,scope,sttr,pkg,config,raw,p,view,aliases,local_index,ext_index,initial_ids)
    for name in (('interface_contract.json','reference_adaptations.json') if replay_only else ('legal_corpus.json','interface_contract.json','reference_adaptations.json')):
        stale=folder/'projection'/name
        if stale.exists():stale.unlink()
    if not replay_only and (folder/'reference_adaptation_assessment.private.json').exists():(folder/'reference_adaptation_assessment.private.json').unlink()
    r.dump(folder/'run_configuration.json',{**config,'run_id':a.run_id,'identity':identity,'mapping_chunk_rows':a.mapping_chunk_rows,'validation_rounds':a.validation_rounds,'source_rounds':a.source_rounds,'review_rounds':a.rounds,'cache_mode':a.cache_mode})
    def save():
        verify_legal_repair_budget(reg,a.rounds)
        reg['source_fingerprints']={k:runtime.digest(v) for k,v in sources.items()}
        if reg.get('legal_freeze'):
            check_frozen_mapping(reg)
            if reg.get('semantic_freeze') or reg.get('adaptation_started'):check_semantic_freeze(reg)
            check(reg['source_fingerprints']==reg['legal_freeze']['source_fingerprints'] and runtime.digest(reg['requests'])==reg['legal_freeze']['requests_sha256'],'Sources or requests changed after freeze')
        # Atomic canonical checkpoint; sources are reconstructed from the verified catalogue by fingerprint on resume.
        r.dump(rp,reg)
    def audit_views():
        if keyword_catalog:keyword_resolution.verify_used(r,scope,sources,sttr,reg,keyword_catalog,a.keyword_rounds)
        else:r.scope362.verify_used(scope,sources,sttr)
        r.dump(folder/'bounded_scope_assessment.private.json',bounded_scope_assessment(reg))
        r.dump(folder/'semantic_referral_registry.private.json',semantic_referral_registry(reg))
        if reg.get('legal_freeze'):
            r.dump(folder/'legal_corpus_manifest.private.json',corpus_manifest(reg));r.dump(folder/'legal_mapping_registry.private.json',reg['legal_freeze']);r.dump(folder/'adaptation_registry.private.json',adaptation_overlay(reg))
        r.dump(folder/'sources.json',{k:v for k,v in sources.items() if v['kind'] not in ('STTR','official_document')});r.dump(folder/'reference_context.private.json',{k:v for k,v in sources.items() if v['kind'] in ('STTR','official_document')});r.dump(folder/'retrieval_log.private.json',r.retrieval_log(reg));r.dump(folder/'mapping_registry.private.json',legal_mapping_view(reg));r.dump(folder/'history.json',reg['history']);r.dump(folder/'review_registry.private.json',current_review_state(reg,sources,view))
        r.dump(folder/'audit_views_receipt.private.json',{'checkpoint_sha256':runtime.digest(reg),'policy':POLICY})
    phase='LEGAL_GROUNDING'
    def phase_start(name):
        nonlocal phase
        audit_views();phase=name;r.dump(folder/'status.json',{'status':'RUNNING','model_id':mid,'phase':phase,'stage':phase.lower()});runtime.emit('PHASE_START',model_id=mid,phase=phase,stage=phase.lower(),run_id=a.run_id)
    def log(stage,event_context=None,**kw):
        reg['history'].append({'stage':stage,**kw});save()
        # Compact progress only; complete evidence stays in history.json.
        fields={k:v for k,v in kw.items() if isinstance(v,(str,int,float,bool)) and k not in ('error','description')}
        if 'error' in kw:fields['error']=str(kw['error'])[:500]
        if 'target_keys' in kw:fields.setdefault('target_count',len(kw['target_keys']))
        for k in ('changed_targets','pending_targets','added_source_ids','request_ids','resolved_request_ids','issues'):
            if k in kw:fields[k+'_count']=len(kw[k])
        if stage=='keyword_search':fields['round']=kw['round']+1
        display=dict(event_context or {});display_stage=display.pop('stage',stage);display.pop('model_id',None)
        if display_stage!=stage:fields['registry_stage']=stage
        runtime.emit('PIPELINE_STEP',model_id=mid,phase=phase,stage=display_stage,run_id=a.run_id,**{**fields,**display})
    def stop(reason,**kw):
        save();audit_views();r.dump(folder/'export_gate.json',{'policy':POLICY,'eligible_for_human_approval':False,'reason':reason,**kw})
        runtime.emit('PIPELINE_STOP',model_id=mid,phase=phase,stage='eligibility_gate',reason=reason,run_id=a.run_id)
        return finish('REVIEW_REQUIRED',reason=reason,structural_mapping_pruning=pruning['counts'],**kw)
    def patch_keys(keys,refine=False,feedback=None,initial=False,operation=None,round_number=None):
        check(not reg.get('legal_freeze'),'Ordinary mapping after legal freeze')
        groups=mapping_groups(keys,ts,exp,a,r,initial=initial)
        for batch,group in enumerate(groups,1):
            if refine:
                reg['pending_refinement']=list(dict.fromkeys(reg.get('pending_refinement',[])+group));save()
            fb=copy.deepcopy(feedback or [])
            remaining=list(group)
            for attempt in range(a.validation_rounds+1):
                # Only failed records are editable on retry. Keep full original
                # evidence available to avoid a missing-record/empty-source trap.
                role=mapping_role(remaining,refine or attempt>0)
                if attempt:stage='targeted_mapping_validation_repair'
                elif operation:stage=operation
                elif role=='mapping_levels':stage='initial_rule_node_mapping'
                else:stage='targeted_remapping'
                if attempt==0:
                    pl,visible=payload(r,view,reg,sources,aliases,local_index,ext_index,initial_ids,remaining,refine,fb,scope,full_context=bool(refine and fb))
                    if refine and fb:pl['prior_review_history']=review_history_context(reg.get('review_journal',[]),aliases,r)
                    initial_payload=copy.deepcopy(pl)
                else:
                    # Retain exactly the original evidence scope and model view.
                    # Only the editable set shrinks; accepted rows become context.
                    pl=copy.deepcopy(initial_payload)
                    read_only={x['target_key'] for x in initial_payload['read_only_context_mappings']}| (set(group)-set(remaining))
                    pl.update(targets=[ts[k] for k in remaining],
                              existing_target_records=r.convert_refs(mapping_view(reg,remaining),aliases),
                              read_only_context_mappings=r.convert_refs(mapping_view(reg,[k for k in ts if k in read_only and k not in remaining]),aliases),
                              feedback=r.convert_refs(fb,aliases),
                              known_requests=r.convert_refs(bg.redact_replay_requests(reg,successful_requests(reg,remaining)),aliases))
                    pl.pop('unfulfilled_requests',None)
                    unfulfilled=unfulfilled_requests(reg,remaining)
                    if unfulfilled:pl['unfulfilled_requests']=r.convert_refs(bg.redact_replay_requests(reg,unfulfilled),aliases)
                    pl['validation_repair']=True
                used=len(reg.get('source_retrieval_rounds',[]))
                pl['source_resolution_budget']={'unified_rounds_used':used,'unified_rounds_remaining':bg.remaining(reg,a.source_rounds),'max_unique_requests_per_round':ur.MAX_REQUESTS,'max_new_keyword_text_bytes_per_round':ur.MAX_KEYWORD_BYTES}
                r.dump(folder/'status.json',{'status':'RUNNING','model_id':mid,'phase':role,'target_keys':remaining});save()
                round_type={'initial_rule_node_mapping':'initial_mapping','keyword_remapping':'keyword_search','pending_legal_remapping':'pending_remapping','legal_mapping_correction':'mapping_correction','targeted_mapping_validation_repair':'validation_repair'}.get(stage,'remapping')
                context={'model_id':mid,'stage':stage,'round':round_number if round_number is not None else 1,'round_type':round_type,'batch':batch,'batch_count':len(groups),'validation_attempt':attempt+1,'target_count':len(remaining),'history_sequence':len(reg['history']),'reference_rounds_used':used,'keyword_rounds_used':len(reg.get('keyword_search_rounds',[]))}
                try:
                    raw_reply=runtime.call(role,pl,a,folder/f'{role}_{len(reg["history"]):04d}_{attempt}',r.ROOT,r.dump,r.read,r.require,log_context=context)
                    accepted,errors=targeted_legal_patch(reg,r.convert_refs(raw_reply,reverse),remaining,visible,allcat,r,scope=scope)
                except VALIDATION_ERRORS as e:
                    accepted,errors=[],{k:str(e) for k in remaining}
                reg['pending_refinement']=[k for k in reg.get('pending_refinement',[]) if k not in accepted]
                if not errors:
                    log(role,event_context={**context,'role':role,'reasoning_effort':runtime.reasoning_effort(role,pl,a)},target_keys=accepted,visible_source_count=len(visible),visible_node_count=len(pl['model']['reference_index']['nodes']),request_utf8_bytes=len(runtime.canonical(runtime.body_for(role,pl,a,r.ROOT)).encode()));break
                remaining=[k for k in remaining if k in errors]
                # Persist accepted records and the exact outstanding work before retry.
                # Missing local records are also recovered on resume.
                runtime.emit('VALIDATION_ERROR',run_id=getattr(a,'run_id',None),model_id=mid,phase=phase,stage=stage,role=role,validation_attempt=attempt+1,error=str(errors)[:500])
                fb=[f for f in fb if not f.get('target_keys') or set(f['target_keys'])&set(remaining)]
                fb.extend({'target_keys':[k],'description':'Invalid patch: '+errors[k]} for k in remaining)
                log('mapping_validation_error',target_keys=remaining,accepted_targets=accepted,validation_errors=errors,error='; '.join(k+': '+errors[k] for k in remaining))
                if attempt==a.validation_rounds:return False
        return True
    def drain():
        check(not reg.get('legal_freeze'),'Retrieval after legal freeze')
        # Retrieval is budgeted; adjudicating evidence already obtained is not.
        # Persist the search event and pending targets together before any LLM call.
        # On resume, assess all previously returned evidence before a new search.
        while True:
            pending=list(schedule(reg))
            used=verify_source_round_budget(reg,a.source_rounds)
            if pending:
                final=bg.remaining(reg,a.source_rounds)==0
                feedback=[*reg.get('repair_feedback',[]),{'kind':'SOURCE_ASSESSMENT_REQUIRED','target_keys':pending,
                    'description':('Final unified remapping: assess returned complete candidate text and failed/deferred requests. No further retrieval rounds remain; document residual gaps, do not assume unavailable text.' if final else 'Assess returned sources and failed/deferred requests; select necessary candidates, and request refined evidence only for specific remaining questions.'),
                    'unified_budget_exhausted':final}]
                if not patch_keys(pending,True,feedback,operation='pending_legal_remapping',round_number=1+sum(e['stage'] in ('source_remapping','final_source_remapping') for e in reg['history'])):return False
                log('final_source_remapping' if final else 'source_remapping',target_keys=pending,reference_rounds_used=used)
                continue
            # Failed requests in the immutable scope are not retried. Requests for
            # already returned sources can still schedule new target associations.
            requests={k:q for k,q in reg['requests'].items() if q.get('retrieval_status')=='PENDING'}
            if not requests:
                save();return True
            if bg.remaining(reg,a.source_rounds)==0:
                for q in requests.values():
                    q.update(retrieval_status='SOURCE_BUDGET_EXHAUSTED',retrieved_ids=[],verification_status='NOT_ASSESSED')
                log('source_retrieval_budget_exhausted',request_ids=list(requests),reference_rounds_used=used)
                return True
            requests=dict(list(requests.items())[:ur.MAX_REQUESTS])
            runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=mid,phase=phase,stage='unified_source_retrieval',engine='python',round=used+1,request_count=len(requests),target_count=len({x['target_key'] for q in requests.values() for x in q['target_questions']}))
            direct={k:q for k,q in requests.items() if q['request_type'] in ('DIRECT_LOOKUP','DEFINITION_LOOKUP') and not ur.is_candidate_request(q)}
            added,changed=keyword_catalog.resolve_historical_requests(direct,sources) if keyword_catalog else ({},[])
            if keyword_catalog:
                delta,done=keyword_catalog.resolve_active_definition_requests(direct,{**sources,**added})
                added.update(delta);changed.extend(done)
            ordinary={k:q for k,q in requests.items() if q.get('retrieval_status')=='PENDING' and q['request_type']!='DEFINITION_LOOKUP' and not ur.is_candidate_request(q)}
            delta,done=r.resolve_requests({'requests':ordinary},scoped_cat,scoped_ext,{**sources,**added},scope=scope)
            added.update(delta);changed.extend(done)
            for q in requests.values():
                if q['request_type']=='DEFINITION_LOOKUP' and q['retrieval_status']=='PENDING':q.update(retrieval_status='ACTIVE_DEFINITION_NOT_RESOLVED',retrieved_ids=[],verification_status='NOT_ASSESSED')
            keyword_keys=sorted(k for k,q in requests.items() if ur.is_candidate_request(q))
            before_keyword={**sources,**added}
            delta,done,keyword_bytes=ur.resolve_keywords(requests,before_keyword,keyword_catalog)
            added.update(delta);changed.extend(done);sources.update(added)
            pending=list(schedule(reg))
            event={'round':used+1,'request_ids':list(requests),'resolved_request_ids':changed,'added_source_ids':list(added),'pending_targets':pending,'keyword_request_ids':keyword_keys,'keyword_input_source_ids':sorted(before_keyword),'keyword_text_bytes':keyword_bytes}
            if bg.active(reg):event['retrieval_stage']=bg.retrieval_stage(reg)
            reg.setdefault('source_retrieval_rounds',[]).append(event)
            log('source_resolution',**event)
    def independent_review():
        validate_registry(reg,ts,sources,r)
        verify_source_round_budget(reg,a.source_rounds,complete=True)
        while True:
            journal=reg.setdefault('review_journal',[]);snap=review_snapshot(reg,sources)
            if journal and journal[-1]['review']['verdict'] in ('PASS','REVISE') and not snap['repair_targets'] and same_review_evidence(journal[-1]['snapshot'],snap) and journal[-1]['plan']['mode']=='FULL':
                dest=review_round_folder(folder,len(journal)-1)
                for name in REVIEW_FILES:shutil.copyfile(dest/name,folder/name)
                return final_review(reg,sources)
            plan=review_plan(reg,snap,journal,view,sources)
            pl,visible=review_payload(r,view,reg,sources,aliases,local_index,ext_index,initial_ids,snap,plan,journal,scope)
            role=ADAPTATION_REVIEW_ROLE if snap.get('adaptation_phase') else REVIEW_ROLE
            r.dump(folder/'status.json',{'status':'RUNNING','model_id':mid,'phase':role,'review_mode':plan['mode'],'target_keys':plan['target_keys']});save()
            result=review_once(r,a,folder,pl,reg,visible,reverse,plan)
            record_review(r,folder,reg,snap,plan,result)
            log(role,event_context={'stage':'adaptation_review' if role==ADAPTATION_REVIEW_ROLE else 'legal_mapping_review','role':role,'round':sum(bool(e['snapshot'].get('adaptation_phase'))==(role==ADAPTATION_REVIEW_ROLE) for e in reg['review_journal']),'round_type':'review','sequence':len(reg['review_journal']),'reasoning_effort':runtime.reasoning_effort(role,r.read(folder/'mapping_review_payload.private.json'),review_reasoning_args(a,role,journal[:-1],r.read(folder/'mapping_review_payload.private.json')))},verdict=result['verdict'],mode=plan['mode'],reason=plan['reason'],target_count=len(plan['target_keys']),visible_source_count=len(visible),request_utf8_bytes=len(runtime.canonical(r.read(folder/'mapping_review.request.json')).encode()))
            return final_review(reg,sources)

    def legal_repair(issues):
        keys=list(dict.fromkeys(k for i in issues for k in i['target_keys']))
        counter='legal_repair_rounds_used'
        reg[counter]=reg.get(counter,0)+1
        reg['review_feedback']=issues;reg['repair_feedback']=issues;reg['pending_refinement']=keys;reg['review_recheck_targets']=keys
        log('legal_mapping_repair',round=reg[counter],target_keys=keys,issues=issues)
        return patch_keys(keys,True,issues,operation='legal_mapping_correction',round_number=reg[counter]) and drain()
    def repair_available():
        return reg.get('legal_repair_rounds_used',0)<a.rounds

    def phase2_patch(kind,keys,review):
        check(keys,'No residual targets assigned')
        check(kind in ('INITIAL','REFINEMENT'),'Unknown active adaptation operation')
        events=reg['phase2_history'];index=1+sum(e['kind']==kind for e in events);sequence=len(events)+1
        fbkind={'INITIAL':'RESIDUAL_MISMATCH_RESOLUTION','REFINEMENT':'ADAPTATION_REFINEMENT'}[kind]
        feedback=[{'kind':fbkind,'target_keys':keys,'description':{'INITIAL':'Reassess provisional candidates jointly against frozen Mapping, selected law and reviewed external I/O. Return only residual local provisions.', 'REFINEMENT':'Correct only assigned local provisions. Mapping, law and reviewed I/O are read-only.'}[kind],
                   'reviewer_issues':bg.handoff_issues(reg) if kind=='INITIAL' and bg.active(reg) else review['issues'],'attempt':index,
                   'prior_attempts':[{'kind':e['kind'],'attempt':e['attempt'],'changed_targets':e['changed_targets']} for e in events]}]
        pl,visible=payload(r,view,reg,sources,aliases,local_index,ext_index,initial_ids,keys,True,feedback,scope,full_context=True)
        pl['prior_review_history']=review_history_context(reg.get('review_journal',[]),aliases,r)
        pl['resolution_phase']='ADAPTATION'
        if bg.active(reg):
            pl['mapping_handoff']=r.convert_refs(reg['legal_freeze']['mapping_handoff'],aliases)
            bg.frozen_context(pl,reg,sources,aliases,r)
        attach_reviewed_interface(pl,reg)
        role=RESIDUAL_ROLE
        before={k:copy.deepcopy(reg['local_provisions'].get(k,[])) for k in keys};j=len(reg['review_journal'])-1
        r.dump(folder/'status.json',{'status':'RUNNING','model_id':mid,'phase':fbkind,'attempt':index,'target_keys':keys});save()
        for attempt in range(a.validation_rounds+1):
            try:
                prefix=f'phase2_{sequence:02d}_{kind.lower()}_{attempt}';request_base=folder/prefix
                stage={'INITIAL':'adaptation_initial_proposal','REFINEMENT':'adaptation_refinement'}[kind]
                raw_reply=runtime.call(role,pl,a,request_base,r.ROOT,r.dump,r.read,r.require,log_context={'model_id':mid,'stage':stage,'round':index,'round_type':kind.lower(),'sequence':sequence,'validation_attempt':attempt+1,'target_count':len(keys)})
                validate_phase_patch(reg,r.convert_refs(raw_reply,reverse),keys,visible,allcat,r,scope,kind,review['issues'])
                break
            except (ValueError,TypeError,KeyError,AttributeError) as e:
                runtime.emit('VALIDATION_ERROR',run_id=getattr(a,'run_id',None),model_id=mid,phase=phase,stage=stage,role=role,round=index,sequence=sequence,validation_attempt=attempt+1,error=str(e)[:500])
                if attempt==a.validation_rounds:return None,str(e)
                pl={**pl,'resolution_validation_feedback':str(e)}
        changed=[k for k in keys if reg['local_provisions'].get(k,[])!=before[k]]
        event={'kind':kind,'sequence':sequence,'attempt':index,'review_round':j,'semantic_freeze_sha256':reg['semantic_freeze_sha256'],'target_keys':keys,'changed_targets':changed,'before_provisions':before,'after_provisions':{k:copy.deepcopy(reg['local_provisions'].get(k,[])) for k in keys},'reviewer_issues':copy.deepcopy(review['issues']),'prefix':prefix,'receipt':{name:r.sha(request_base.with_suffix('.'+name+'.json').read_bytes()) for name in ('request','response')}}
        reg['phase2_history'].append(event)
        # An unchanged rejected proposal is not resubmitted to get a new verdict.
        # The initial joint assessment is independently reviewed even if it leaves gaps unchanged.
        if changed or kind=='INITIAL':
            reg['review_recheck_targets']=changed or keys;reg['review_feedback']=feedback
        log(fbkind.lower(),event_context={'stage':stage,'role':role,'round':index,'round_type':kind.lower(),'sequence':sequence,'validation_attempt':attempt+1,'reasoning_effort':runtime.reasoning_effort(role,pl,a)},attempt=index,target_keys=keys,changed_targets=changed)
        return changed,None

    if replay_only:
        raise ValueError('Semantic-first workflow requires a fresh audit')
    else:
        save()
        if getattr(a,'mapping_replay_validate_only',False):
            check(reg.get('mapping_replay'),'Validation-only requires mapping replay seed')
            return finish('MAPPING_REPLAY_VALIDATED_NOT_AUDITED',reused_targets=len(reg['mapping_replay']['reused_target_keys']),regenerate_targets=len(reg['mapping_replay']['regenerate_target_keys']))
        # Phase 1: complete all source retrieval, remapping and legal review before any adaptation.
        if not reg.get('legal_freeze'):
            phase_start('LEGAL_GROUNDING')
            if not reg['records'] and len(mapping_groups(list(ts),ts,exp,a,r,initial=True))==1:
                if not patch_keys(list(ts),initial=True):return stop('MAPPING_VALIDATION_BUDGET_EXHAUSTED')
            missing=[k for k in ts if k not in reg['records']]
            if missing and not patch_keys(missing):return stop('MAPPING_VALIDATION_BUDGET_EXHAUSTED')
            if not drain():return stop('SOURCE_REFINEMENT_INCOMPLETE',pending_targets=reg['pending_refinement'])
            while True:
                # Reviewer diagnoses; the orchestrator alone controls termination.
                review=independent_review();r.dump(folder/'mapping_review.json',review)
                if review['verdict']=='REVISE':
                    selected=review['issues'] if repair_available() else []
                    if selected:
                        if not legal_repair(selected):return stop('REVIEW_MAPPING_REPAIR_INCOMPLETE',pending_targets=reg['pending_refinement'])
                        continue
                    if not bg.active(reg):return stop('MAPPING_REVIEW_NOT_PASSED',verdict=review['verdict'],issues=review['issues'],legal_repair_rounds_used=reg.get('legal_repair_rounds_used',0))
                    # Unified repair budget exhausted; hand off the valid
                    # current registry and all findings, not a fictional PASS.
                # Structural evidence repairs belong to legal grounding, not the adaptation budget.
                _,_,issues,gates=assemble(reg,sources,pkg,r,defer_verification=True)
                if issues and repair_available():
                    if not legal_repair(issues):return stop('REVIEW_MAPPING_REPAIR_INCOMPLETE',pending_targets=reg['pending_refinement'])
                    continue
                if issues:return stop('CORPUS_STRUCTURAL_GATE',issues=issues)
                if gates:return stop('SOURCE_VERIFICATION_GATE',blockers=gates)
                # A misclassified technical target must be corrected during Mapping,
                # not disguised as a synthetic provision after freeze.
                if any(all(reg['records'][k]['assessment']=='NON_NORMATIVE' for k in i['target_keys']) for i in review['issues']):
                    return stop('NON_NORMATIVE_MAPPING_DEFECT_REQUIRES_REVIEW',issues=review['issues'])
                freeze_legal(reg,sources,issues)
                hand=reg['legal_freeze'].get('mapping_handoff',{})
                log('legal_grounding_freeze',sha256=reg['legal_freeze_sha256'],handoff_status=hand.get('status','PASS'),target_keys=approved_adaptation_targets(reg))
                runtime.emit('PHASE_COMPLETE',run_id=getattr(a,'run_id',None),model_id=mid,phase=phase,stage='legal_grounding_freeze',verdict=hand.get('status','PASS'));break

        # Phase 2: establish external meaning from frozen law, STTR and private
        # interface-local DMN evidence BEFORE any local normative completion.
        phase_start('SEMANTIC_ALIGNMENT')
        decisions,corpus,issues,gates=assemble(reg,sources,pkg,r,defer_verification=True)
        if gates:return stop('SOURCE_VERIFICATION_GATE',blockers=gates)
        if issues:return stop('CORPUS_STRUCTURAL_GATE',issues=issues)
        r.dump(folder/'source_decisions.private.json',decisions);r.dump(folder/'candidate.json',decisions)
        preview=folder/'projection';preview.mkdir(exist_ok=True);r.dump(preview/'legal_corpus.json',corpus)
        try:handoff=alignment_handoff(reg,semantic_pkg,corpus,sources)
        except ValueError as e:return stop('INVALID_SEMANTIC_HANDOFF',blockers=[{'description':str(e)}])
        r.dump(folder/'semantic_handoff.private.json',handoff)
        aligned_pkg=with_alignment_handoff(semantic_pkg,handoff)
        if reg.get('semantic_freeze'):
            io,trace,semantic=verify_semantic_freeze(r,a,folder,reg,aligned_pkg,corpus)
        else:
            check(not reg.get('phase2_history') and not reg.get('adaptation_started'),'Adaptation preceded Semantic Alignment')
            io,trace,semantic=semantic_alignment.run(aligned_pkg,corpus,a,folder,r.ROOT,r)
            log('semantic_alignment_review',verdict=semantic['verdict'])
            mapping_review=reg['review_journal'][reg['legal_freeze']['review_round']]['review']
            r.dump(folder/'review.json',modular_review.combine(mapping_review,{**semantic,'verdict':'REVISE'} if semantic['verdict']=='MAPPING_GAP' else semantic))
            if semantic['verdict']=='MAPPING_GAP':return stop('SEMANTIC_LEGAL_GAP_UNRESOLVED',issues=semantic['issues'])
            blocked=r.contract_blockers({'legal_corpus.json':corpus,'interface_contract.json':io})+semantic_alignment.blockers(trace['records'])
            if semantic['verdict']!='PASS':blocked.append({'kind':'SEMANTIC_REVIEW','verdict':semantic['verdict']})
            if blocked:return stop('SEMANTIC_REVIEW_OR_CONTRACT_GATE',blockers=blocked)
            reg['semantic_freeze']=semantic_freeze_receipt(reg,io,trace,semantic)
            reg['semantic_freeze_sha256']=runtime.digest(reg['semantic_freeze'])
            log('semantic_freeze',sha256=reg['semantic_freeze_sha256'])
        r.dump(preview/'interface_contract.json',io)
        runtime.emit('PHASE_COMPLETE',run_id=getattr(a,'run_id',None),model_id=mid,phase=phase,stage='semantic_freeze',verdict='PASS')

        # Phase 3: candidate assignments from Mapping are provisional until
        # interpreted against the approved I/O. Empty local patches are valid.
        # Always review the joint normative layer after I/O approval, even
        # when Mapping assigned no candidates: a clarified meaning can expose
        # a new substantive gap. Only then request any needed refinements.
        phase_start('ADAPTATION')
        initial_done=any(e['kind']=='INITIAL' for e in reg['phase2_history'])
        if not initial_done and not reg.get('adaptation_started'):
            keys=approved_adaptation_targets(reg)
            if keys:
                review=reg['review_journal'][reg['legal_freeze']['review_round']]['review']
                changed,error=phase2_patch('INITIAL',keys,review)
                if error:return stop('RESIDUAL_RESOLUTION_VALIDATION_FAILED',description=error,blockers=review_blockers(reg))
            else:
                runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=mid,phase=phase,stage='no_initial_adaptation_candidates',engine='python')
        reg['adaptation_started']=True;save()
        review=independent_review()
        while review['verdict']=='REVISE':
            kind,issues,reason=next_adaptation_correction(reg,review,getattr(a,'adaptation_rounds',0))
            if not kind:return stop(reason,issues=review['issues'],blockers=review_blockers(reg))
            keys=adaptation_refinement_targets(reg,review)
            changed,error=phase2_patch(kind,keys,review)
            if error:return stop('ADAPTATION_REFINEMENT_VALIDATION_FAILED',description=error)
            if changed:review=independent_review()
        r.dump(folder/'mapping_review.json',review)
        verify_sequential_state(r,folder,reg,sources,reverse,getattr(a,'adaptation_rounds',0),strict=True,semantic_pkg=semantic_pkg,args=a)
        if not reg.get('adaptation_freeze_sha256'):
            reg['adaptation_freeze_sha256']=runtime.digest(adaptation_overlay(reg));log('adaptation_freeze',sha256=reg['adaptation_freeze_sha256'])
        else:check(reg['adaptation_freeze_sha256']==runtime.digest(adaptation_overlay(reg)),'Adaptation freeze changed')
        runtime.emit('PHASE_COMPLETE',run_id=getattr(a,'run_id',None),model_id=mid,phase=phase,stage='adaptation_freeze',verdict='PASS')

    # Earlier replay seeds do not contain the new approved-interface binding.
    check(not replay_only,'Semantic-first workflow requires a fresh audit')
    phase_start('FINALIZATION')
    check_semantic_freeze(reg)
    # Adaptation cannot modify official corpus or approved I/O.
    d2,c2,issues,gates=assemble(reg,sources,pkg,r,defer_verification=True)
    check(not issues and not gates and d2==decisions and c2==corpus,'Official corpus changed after semantic freeze')
    check(semantic_freeze_receipt(reg,io,trace,semantic)==reg['semantic_freeze'],'Interface changed after semantic freeze')
    ras,adaptation_metrics=adaptation_projection(reg,corpus,sources)
    r.dump(folder/'reference_adaptation_assessment.private.json',adaptation_metrics)
    r.dump(folder/'review.json',modular_review.combine(review,semantic))
    project={'legal_corpus.json':corpus,'interface_contract.json':io}
    if ras['adaptations']:
        r.dump(preview/'reference_adaptations.json',ras);project['reference_adaptations.json']=ras
    pending=verification_queue(reg,sources,r)
    r.dump(folder/source_verification.QUEUE,pending)
    runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=mid,phase=phase,stage='source_verification_gate',engine='python',pending_source_count=len(pending['entries']),status='PENDING' if pending['entries'] else 'PASS')
    r.dump(folder/'export_gate.json',{'policy':POLICY,'eligible_for_human_approval':not bool(pending['entries']),'model_class':ras['model_class'],'adaptation_approval_required':bool(ras['adaptations']),'blockers':pending['entries']})
    save();audit_views();files=('fixed_inputs.private.json','dmn_projection.private.json','registry.json','sources.json','reference_context.private.json','legal_corpus_manifest.private.json','source_scope.private.json','candidate.json','source_decisions.private.json','mapping_registry.private.json','review_registry.private.json','mapping_review.json','mapping_review_payload.private.json','mapping_review.receipt.json','mapping_review.request.json','mapping_review.response.json','semantic_review.json','semantic_review_registry.private.json','review.json','semantic_trace.private.json','semantic_handoff.private.json','reference_adaptation_assessment.private.json','run_configuration.json','source_aliases.json','export_gate.json','legal_mapping_registry.private.json','adaptation_registry.private.json','semantic_referral_registry.private.json','reference_input_behavior.private.json',input_domain.RECEIPT,reachability_projection.RECEIPT,sp.RECEIPT,source_verification.QUEUE)
    if reg.get('mapping_replay'):files=(*files,'mapping_replay_origin.private.json')
    if runtime.rs.enabled(a):
        r.dump(folder/runtime.rs.RECEIPT,runtime.rs.receipt(folder,a,r.read,runtime.digest,runtime.canonical));files=(*files,runtime.rs.RECEIPT)
    status={'status':source_verification.PENDING if pending['entries'] else source_verification.READY,'model_id':mid,'review_policy':POLICY,'source_policy_sha256':config['source_policy_sha256'],'source_scope_sha256':r.sha((folder/'source_scope.private.json').read_bytes()),'reference_sha256':r.sha(raw),'package_sha256':r.sha(p.read_bytes()),'artifact_sha256':{f:r.sha((folder/f).read_bytes()) for f in files},'projection_sha256':{k:r.sha((preview/k).read_bytes()) for k in project},'legal_expert_validation':False,'model_class':ras['model_class'],'adaptation_count':adaptation_metrics['adaptation_count'],'synthetic_norm_count':adaptation_metrics['synthetic_norm_count'],'synthetic_rule_count':adaptation_metrics['synthetic_rule_count'],'strict_corpus_eligible':adaptation_metrics['strict_corpus_eligible'],'adaptation_sha256':r.sha((preview/'reference_adaptations.json').read_bytes()) if ras['adaptations'] else None}
    if bg.active(reg):
        status['mapping_handoff_status']=reg['legal_freeze']['mapping_handoff']['status']
        status['frozen_legal_source_count']=len(reg['legal_freeze']['mapping_handoff']['retained_source_ids'])
    status['semantic_freeze_sha256']=reg['semantic_freeze_sha256']
    status['assessment_counts']=adaptation_metrics['assessment_counts']
    status['effective_assessment_counts']=adaptation_metrics['effective_assessment_counts']
    status.update({k:v for k,v in adaptation_metrics.items() if 'explicit_legal_evidence_' in k})
    status[sp.FIELD]=pruning['counts']
    status['input_domain_constraint_count']=len(io.get('input_domain_constraints',[]))
    status['pending_source_count']=len(pending['entries']);status['adaptation_refinement_count']=sum(e['kind']=='REFINEMENT' for e in reg['phase2_history'])
    status['output_local_semantic_evidence_disclosed']=semantic_alignment.output_local_disclosed(with_alignment_handoff(semantic_pkg,handoff),corpus,folder)
    status['reference_exposure']='L2' if profile_map or status['output_local_semantic_evidence_disclosed'] else 'L0';status['reference_behavior_input_count']=len(profile_map)
    status['reachability_excluded_rule_count']=reach_receipt['counts']['excluded_unreachable_rules'];status['reference_scope_selection']=reachability_projection.EXPOSURE
    status['approval_sha256']=approval_sha(status)
    runtime.emit('PHASE_RESULT',run_id=getattr(a,'run_id',None),model_id=mid,phase=phase,stage='human_approval_gate',status=status['status'],pending_source_count=status['pending_source_count'],eligible_for_human_approval=not bool(pending['entries']),model_class=status['model_class'],engine='python')
    return finish(status['status'],**{k:v for k,v in status.items() if k not in ('status','model_id')})

def verify_ready(r,folder,pkg,base,status,allow_provisional=False):
    check((status.get('status')==source_verification.READY or allow_provisional and status.get('status')==source_verification.PENDING) and status.get('review_policy')==POLICY,'Not eligible for registry-first export')
    check(status.get('approval_sha256')==approval_sha(status),'Approval digest changed')
    check(r.sha((base/'packages'/f'{pkg["model_id"]}.json').read_bytes())==status['package_sha256'] and r.sha((base/pkg['audit_only']['reference_model']['xml_path']).read_bytes())==status['reference_sha256'],'Reference/package changed')
    required={'fixed_inputs.private.json','dmn_projection.private.json','registry.json','sources.json','reference_context.private.json','legal_corpus_manifest.private.json','source_scope.private.json','candidate.json','source_decisions.private.json','mapping_registry.private.json','review_registry.private.json','mapping_review.json','mapping_review_payload.private.json','mapping_review.receipt.json','mapping_review.request.json','mapping_review.response.json','semantic_review.json','semantic_review_registry.private.json','review.json','semantic_trace.private.json','semantic_handoff.private.json','reference_adaptation_assessment.private.json','run_configuration.json','source_aliases.json','export_gate.json','legal_mapping_registry.private.json','adaptation_registry.private.json','semantic_referral_registry.private.json','reference_input_behavior.private.json',input_domain.RECEIPT,reachability_projection.RECEIPT,sp.RECEIPT,source_verification.QUEUE}
    if status.get('semantic_replay'):
        import semantic_replay as sr
        required.add(sr.ORIGIN)
    cfg0=r.read(folder/'run_configuration.json');ar0=types.SimpleNamespace(**cfg0)
    if cfg0.get('mapping_replay_seed_sha256'):required.add('mapping_replay_origin.private.json')
    if runtime.rs.enabled(ar0):
        required.add(runtime.rs.RECEIPT);check(r.read(folder/runtime.rs.RECEIPT)==runtime.rs.receipt(folder,ar0,r.read,runtime.digest,runtime.canonical),'Reasoning state receipt changed')
    check(set(status['artifact_sha256'])==required,'Missing audit receipt')
    for f,h in status['artifact_sha256'].items():check(r.sha((folder/f).read_bytes())==h,'Audit artifact changed: '+f)
    raw=(base/pkg['audit_only']['reference_model']['xml_path']).read_bytes()
    original_pkg=pkg
    pkg,semantic_pkg,fixed_receipt=fixed_inputs.project(original_pkg,raw)
    # Local semantic evidence uses fixed-input projection, before empirical reachability pruning.
    bg.attach_semantic_projection(semantic_pkg,pkg)
    # The reference interface, not frontend navigation, defines this task.
    # Current packages have no independently verified cross-input restrictions.
    semantic_pkg.pop('input_domain_constraints',None)
    breg=input_behavior.load(r.ROOT);reachreg=reachability_projection.load(r.ROOT,breg)
    reach_receipt=reachability_projection.apply(original_pkg,pkg,reachreg)
    check(r.read(folder/reachability_projection.RECEIPT)==reach_receipt,'Rule reachability projection receipt changed')
    check(status.get('reachability_excluded_rule_count')==reach_receipt['counts']['excluded_unreachable_rules'] and status.get('reference_scope_selection')==reachability_projection.EXPOSURE,'Reachability scope metadata changed')
    behavior_receipt=input_behavior.attach(original_pkg,pkg,semantic_pkg,breg)
    check(r.read(folder/'reference_input_behavior.private.json')==behavior_receipt,'Reference input behavior receipt changed')
    domain_receipt=input_domain.attach(original_pkg,pkg,semantic_pkg)
    check(r.read(folder/input_domain.RECEIPT)==domain_receipt,'Reference input domain receipt changed')
    profile_map={'INPUT:'+k:v for k,v in pkg[input_behavior.ATTACHMENT].items()}
    check(fixed_receipt['model_eligibility']!='CONSTANT_OUTPUT','Constant-output model is ineligible for export')
    check(r.read(folder/'fixed_inputs.private.json')==fixed_receipt and r.read(folder/'dmn_projection.private.json')==pkg['audit_only']['reference_model']['index'],'Fixed-input projection changed')
    policy=r.scope362.Policy(r.ROOT/'source_policy_v362.json',base,r.ROOT/'national_review/external_catalog_v362_verified.json',r.read(base/'source_catalog.json'))
    check(policy.sha256==status['source_policy_sha256'],'Current source policy changed')
    cl,ce,init,scope=policy.scope(pkg['model_id'],pkg['audit_only']['initial_source_ids']);check(r.read(folder/'source_scope.private.json')==scope and r.sha((folder/'source_scope.private.json').read_bytes())==status['source_scope_sha256'],'Source scope changed')
    official=r.read(folder/'sources.json');reference=r.read(folder/'reference_context.private.json');check(not set(official)&set(reference) and all(v['kind'] not in ('STTR','official_document') for v in official.values()) and all(v['kind'] in ('STTR','official_document') for v in reference.values()),'Source registry separation changed');sources={**official,**reference};sttr=r.metadata_sources(pkg);reg=r.read(folder/'registry.json');cfg=r.read(folder/'run_configuration.json');pruning=sp.plan(original_pkg,pkg,reach_receipt,reachability_registry=reachreg);ts=targets(pkg,pruning)
    check(r.read(folder/sp.RECEIPT)==pruning and reg.get(sp.FIELD)==pruning and status.get(sp.FIELD)==pruning['counts'],'Structural mapping pruning receipt changed')
    check(cfg.get('reference_input_behavior_sha256')==behavior_receipt['registry_sha256'],'Reference input behavior registry changed')
    check(cfg.get('reachability_registry_sha256')==reach_receipt['registry_sha256'] and cfg.get('reachability_projection_policy')==reachability_projection.POLICY,'Reachability registry or policy changed')
    wire=wire_protocol.inventory(original_pkg)
    check(reg.get(wire_protocol.FIELD)==wire and r.read(folder/'wire_aliases.private.json')=={v:k for k,v in wire.items()},'Wire alias inventory changed')
    semantic_pkg[wire_protocol.FIELD]=wire
    if bg.active(reg):
        check(status.get('mapping_handoff_status')==reg['legal_freeze']['mapping_handoff']['status'] and status.get('frozen_legal_source_count')==len(reg['legal_freeze']['mapping_handoff']['retained_source_ids']),'Mapping handoff status changed')
    check(reg.get('input_behavior_profiles')==profile_map and reg.get('external_io_targets')==[*profile_map,'OUTPUT'] and reg.get('input_encoding_profiles')=={'INPUT:'+k:v for k,v in pkg[input_encoding.ATTACHMENT].items()},'Behavior/encoding interface binding changed')
    check(r.read(folder/'semantic_referral_registry.private.json')==semantic_referral_registry(reg),'Semantic referral registry changed')
    check(reg.get('external_input_types')=={'INPUT:'+i['name']:i['type_ref'] for i in semantic_pkg['interface_source_metadata']['inputs']},'External input types changed')
    check(status.get('input_domain_constraint_count')==len(semantic_pkg.get('input_domain_constraints',[])),'Model-domain constraint count changed')
    check(status.get('reference_behavior_input_count')==len(profile_map),'Reference input exposure metadata changed')
    keyword_catalog=keyword_resolution.Catalog(r.ROOT,policy) if cfg.get('keyword_catalog_fingerprint') else None
    if keyword_catalog:
        check(cfg.get('keyword_catalog_fingerprint')==keyword_catalog.fingerprint,'Keyword catalogue changed')
        keyword_resolution.verify_used(r,scope,sources,sttr,reg,keyword_catalog,cfg['keyword_rounds'],replay=True)
        if reg.get('keyword_search_rounds'):check(r.read(folder/'keyword_search.private.json')==reg['keyword_search_rounds'],'Keyword search journal changed')
    else:r.scope362.verify_used(scope,sources,sttr)
    verify_source_round_budget(reg,cfg['source_rounds'],complete=True)
    verify_legal_repair_budget(reg,cfg['review_rounds'])
    if reg.get('mapping_replay'):
        import mapping_replay as mr
        mr.verify_origin(r,folder,reg,cfg,sources)
    validate_registry(reg,ts,sources,r);check(reg['source_fingerprints']=={k:runtime.digest(v) for k,v in sources.items()} and not reg.get('pending_refinement'),'Pending or changed registry evidence')
    check(r.read(folder/'mapping_registry.private.json')==legal_mapping_view(reg),'Mapping registry view changed')
    aliases=r.alias_map(cl,ce,sttr)
    if keyword_catalog:aliases=keyword_catalog.aliases(aliases)
    reverse={v:k for k,v in aliases.items()};check(r.read(folder/'source_aliases.json')==reverse,'Aliases changed')
    cfg=r.read(folder/'run_configuration.json');check(cfg['review_policy']==POLICY,'Wrong run configuration');ar=types.SimpleNamespace(**cfg);ar.rounds=cfg['review_rounds']
    check(cfg['pipeline_sha256']==pipeline_digest(r.ROOT) and cfg['runtime_sha256']==r.sha((r.ROOT/'runtime.py').read_bytes()) and cfg['contract_sha256']==r.sha(b''.join((r.ROOT/name).read_bytes() for name in ('contract_v351.py','contract_v35.py','contract_v34.py','contract_v33.py','contract_v32.py'))),'Audit implementation changed; use a fresh audit')
    check(cfg['prompt_sha256']=={name:r.sha((r.ROOT/'prompts'/f'{name}.txt').read_bytes()) for name in PROMPTS},'Active prompts changed')
    init.update(sttr);view=r.compact_model(pkg,aliases);li,ei=r.retrieval_index(cl,ce,aliases)
    verify_review_history(r,ar,folder,reg,sources,view,aliases,li,ei,list(init),scope,strict_latest=True)
    check(status.get('adaptation_refinement_count')==verify_sequential_state(r,folder,reg,sources,reverse,cfg.get('adaptation_rounds',0),strict=True,semantic_pkg=semantic_pkg,args=ar),'Adaptation refinement count changed')
    check(r.read(folder/'legal_corpus_manifest.private.json')==corpus_manifest(reg),'Frozen corpus manifest changed')
    check(r.read(folder/'legal_mapping_registry.private.json')==reg['legal_freeze'] and r.read(folder/'adaptation_registry.private.json')==adaptation_overlay(reg) and reg.get('adaptation_freeze_sha256')==runtime.digest(adaptation_overlay(reg)),'Frozen phase artifacts changed')
    review=final_review(reg,sources)
    check(review['verdict']=='PASS' and r.read(folder/'mapping_review.json')==review,'Cumulative mapping review not passed')
    d,corpus,issues,gates=assemble(reg,sources,pkg,r,defer_verification=True);check(not issues and not gates and d==r.read(folder/'candidate.json')==r.read(folder/'source_decisions.private.json'),'Corpus assembly changed or blocked')
    pending=verification_queue(reg,sources,r);check(pending==r.read(folder/source_verification.QUEUE),'Source verification queue changed')
    gate=r.read(folder/'export_gate.json');check(gate['blockers']==pending['entries'] and gate['eligible_for_human_approval']==(not pending['entries']),'Original source verification gate changed')
    if status.get('status')==source_verification.PENDING:
        check(allow_provisional and bool(pending['entries']) and status.get('pending_source_count')==len(pending['entries']),'Invalid provisional status')
    elif pending['entries']:
        receipt=folder/source_verification.RECEIPT
        check(receipt.is_file() and status.get('source_verification_receipt_sha256')==r.sha(receipt.read_bytes()),'Final source verification receipt missing or changed')
        att=r.read(receipt)
        check(att.get('eligible_for_human_approval') is True and att.get('queue_sha256')==runtime.digest(pending) and att.get('attestations')==source_verification.validate_attestations(pending,att.get('attestations')) and status.get('pending_source_count')==0,'Final source verification receipt invalid')
    else:check(status.get('pending_source_count')==0,'Unexpected pending source count')
    project={'legal_corpus.json':corpus,'interface_contract.json':r.read(folder/'projection/interface_contract.json')};trace=r.read(folder/'semantic_trace.private.json')
    check(not r.contract_blockers(project),'Semantic contract invalid')
    handoff=alignment_handoff(reg,semantic_pkg,corpus,sources);check(handoff==r.read(folder/'semantic_handoff.private.json'),'Semantic handoff changed')
    verified_io,verified_trace,sem=verify_semantic_freeze(r,ar,folder,reg,with_alignment_handoff(semantic_pkg,handoff),corpus)
    check(status.get('semantic_freeze_sha256')==reg['semantic_freeze_sha256'],'Status interface freeze binding changed')
    check(verified_io==project['interface_contract.json'] and verified_trace==trace and sem['verdict']=='PASS' and r.read(folder/'review.json')==modular_review.combine(review,sem),'Semantic review not passed or interface changed')
    output_disclosed=semantic_alignment.output_local_disclosed(with_alignment_handoff(semantic_pkg,handoff),corpus,folder)
    check(status.get('output_local_semantic_evidence_disclosed')==output_disclosed and status.get('reference_exposure')==('L2' if profile_map or output_disclosed else 'L0'),'Reference exposure metadata changed')
    for referral in reg.get('semantic_gap_history',[]):
        dest=folder/'semantic_rounds'/referral['evidence_sha256'];old_corpus=r.read(dest/'corpus.private.json');ev,_,j,step=semantic_alignment.replay(with_alignment_handoff(semantic_pkg,referral.get('handoff',[])),old_corpus,ar,folder,r.ROOT,r)
        check(runtime.digest(ev)==referral['evidence_sha256'] and runtime.digest(j)==referral['journal_sha256'] and step['done']['verdict']=='MAPPING_GAP' and [i for i in step['done']['issues'] if i['kind']=='MISSING_LEGAL_SOURCE']==referral['issues'],'Historical semantic referral changed')
    ras,metrics=adaptation_projection(reg,corpus,sources)
    if status.get('semantic_replay'):sr.verify_frozen(r,folder,reg,sources,corpus,d,handoff,metrics)
    check(metrics==r.read(folder/'reference_adaptation_assessment.private.json'),'Adaptation assessment changed')
    check(all(status.get(k)==metrics[k] for k in ('assessment_counts','effective_assessment_counts','synthetic_norm_count','synthetic_rule_count','explicit_legal_evidence_target_count','explicit_legal_evidence_coverage','effective_explicit_legal_evidence_target_count','effective_explicit_legal_evidence_coverage')),'Assessment or synthetic counts changed')
    check(status.get('model_class')==ras['model_class'] and status.get('adaptation_count')==metrics['adaptation_count'] and status.get('strict_corpus_eligible')==metrics['strict_corpus_eligible'],'Model classification changed')
    if ras['adaptations']:
        project['reference_adaptations.json']=ras
        check(status.get('adaptation_sha256')==r.sha((folder/'projection/reference_adaptations.json').read_bytes()),'Adaptation digest changed')
    else:check(status.get('adaptation_sha256') is None and not (folder/'projection/reference_adaptations.json').exists(),'Unexpected adaptation artifact')
    check(set(status['projection_sha256'])==set(project),'Projection manifest changed')
    for name,obj in project.items():f=folder/'projection'/name;check(r.sha(f.read_bytes())==status['projection_sha256'][name] and r.read(f)==obj,'Reviewed projection changed: '+name)
    return project
