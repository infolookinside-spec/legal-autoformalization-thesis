"""Registry-first RGSA. Model-scoped retrieval; independent pre-assembly review.

No LLM Assembly. Public projections are generated only from an approved registry.
The old legal_grounding.py audit remains available solely for historical reproducibility.
"""

import collections, copy, re
import runtime, semantic_alignment, source_verification
import historical_definitions as hd
import structural_pruning as sp
import bounded_grounding as bg

POLICY = 'RGSA_V411_SEMANTICS_BEFORE_ADAPTATION'


ASSESSMENTS = {'SUPPORTED','LEGAL_MISMATCH','SOURCE_GAP','UNRESOLVED','NON_NORMATIVE'}


BASE_FIELDS = {'target_key','assessment','rationale','basis'}


def check(ok,msg):
    if not ok: raise ValueError(msg)


def text(s): return isinstance(s,str) and bool(s.strip())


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


def bounded_scope_assessment(reg):
    """Private diagnostics; original-law assessments do not imply process failure."""
    records=effective_records(reg);baseline=reg.get('legal_freeze',{}).get('records',records)
    journal=reg.get('review_journal',[]);last=journal[-1]['review'] if journal else {}
    counts=collections.Counter(v['assessment'] for v in baseline.values())
    effective=collections.Counter(v['assessment'] for v in records.values())
    gaps=[{'target_key':k,'assessment':v['assessment'],'description':v['rationale'],'source_ids':sorted(b['source_id'] for b in v['basis'])} for k,v in baseline.items() if v['assessment'] not in ('SUPPORTED','NON_NORMATIVE')]
    provisions=[{'target_key':k,'rationale':v['rationale'],**a} for k,v in records.items() for a in v.get('adaptations',[])]
    return {'policy':POLICY,'assessment_counts':{k:counts[k] for k in sorted(ASSESSMENTS)},'effective_assessment_counts':{k:effective[k] for k in sorted(ASSESSMENTS)},'original_legal_gaps':gaps,'latest_review_verdict':last.get('verdict'),'latest_review_issues':last.get('issues',[]),'reference_mismatch_candidate_targets':[k for k,v in baseline.items() if v['assessment']=='LEGAL_MISMATCH'],'reference_adaptation_proposals':provisions,'human_confirmation_required':bool(gaps or provisions),'automatic_model_exclusion':False}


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


def approval_sha(status):
    return runtime.digest({k:v for k,v in status.items() if k!='approval_sha256'})
