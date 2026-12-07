"""V4.4 bounded legal grounding. No legal inference in Python.

The first phase has two independent retrieval budgets. Its last full review
is an immutable receipt, not necessarily a PASS. The second phase may edit
only separate local provisions over frozen Mapping and selected official law.
"""
import copy
import re
import runtime

FIELD='bounded_grounding_v44'
RESERVE=2
HINT_INDEX='_projected_semantic_reference_index'
FIXED_METADATA={'substituted_decision_context','fixed_input_conditions_resolved','fixed_domain_output'}


def active(reg):
    return reg.get(FIELD) is True


def strip_fixed(obj):
    """Keep projected executable columns and values; hide substitution audit metadata."""
    if isinstance(obj,dict):
        return {k:strip_fixed(v) for k,v in obj.items() if k not in FIXED_METADATA}
    if isinstance(obj,list):return [strip_fixed(v) for v in obj]
    return copy.deepcopy(obj)


def projected_view(view):
    out=strip_fixed(view)
    evidence=out.get('private_execution_semantics')
    if evidence is not None:
        nodes={v['id'] for v in out['reference_index']['nodes']}
        evidence['decision_observations']=[v for v in evidence['decision_observations'] if v['decision_id'] in nodes]
        evidence['unreachable_rules']=[v for v in evidence['unreachable_rules'] if all(q['dependency_decision_id'] in nodes for q in v['reasons'])]
    return out


def frozen_context(pl,reg,sources,aliases,r):
    """Expose selected official law only; the working pool remains audit-only."""
    selected=set(reg['legal_freeze']['mapping_handoff']['retained_source_ids'])
    pl['source_records']=r.compact_sources({k:v for k,v in sources.items() if k in selected},aliases)
    pl['reference_context']=r.compact_sources({k:v for k,v in sources.items() if v['kind'] in ('STTR','official_document')},aliases)
    pl['_initial_source_ids']=[x for x in pl['_initial_source_ids'] if x in pl['source_records']]
    for key in ('catalog_index','external_index','reference_lookup_index','known_requests','unfulfilled_requests','unresolved_definition_references'):
        pl.pop(key,None)
    return pl

def attach_semantic_projection(semantic_pkg,projected_pkg):
    # Original vocabulary/domain remains immutable. Local private table hints
    # use projected logic only; no removed input or constant producer is exposed.
    semantic_pkg[HINT_INDEX]=strip_fixed(projected_pkg['audit_only']['reference_model']['index'])


def retrieval_stage(reg):
    return 'REVIEWER' if reg.get('review_journal') else 'INITIAL'


def prior_count(reg):
    return reg.get('mapping_replay',{}).get('prior_retrieval_round_count',0)


def remaining(reg,initial):
    events=reg.get('source_retrieval_rounds',[])
    if not active(reg):return max(0,initial-len(events))
    stage=retrieval_stage(reg)
    return max(0,(RESERVE if stage=='REVIEWER' else initial)-sum(e.get('retrieval_stage')==stage for e in events[prior_count(reg):]))


def check_budget(reg,initial,check):
    rounds=reg.get('source_retrieval_rounds',[])
    if not active(reg):
        check(len(rounds)<=initial,'Unified source retrieval budget exceeded');return
    old=prior_count(reg)
    check(type(old) is int and 0<=old<=len(rounds),'Invalid historical retrieval count')
    check(all('retrieval_stage' not in e for e in rounds[:old]),'Historical replay rounds changed')
    stages=[e.get('retrieval_stage') for e in rounds[old:]]
    check(all(s in ('INITIAL','REVIEWER') for s in stages),'Missing retrieval stage')
    check(stages==sorted(stages,key=lambda s:s=='REVIEWER'),'Initial retrieval after reviewer reserve')
    check(stages.count('INITIAL')<=initial and stages.count('REVIEWER')<=RESERVE,'Stage-specific retrieval budget exceeded')


def handoff(reg,review,selected,structural_issues=()):
    issues=copy.deepcopy(review['issues'])
    issues.extend(copy.deepcopy(list(structural_issues)))
    assigned=set(review.get('adaptation_targets',[]))
    flagged={k for i in issues for k in i['target_keys']}
    eligible={k for k,v in reg['records'].items() if v['assessment']!='NON_NORMATIVE'}
    assigned &= eligible
    return {'status':'PASS' if review['verdict']=='PASS' and not issues else 'BUDGET_EXHAUSTED',
            'review_verdict':review['verdict'],'review_issues':copy.deepcopy(review['issues']),
            'structural_issues':copy.deepcopy(list(structural_issues)),
            'target_keys':[k for k in reg['targets'] if k in (assigned|flagged)&eligible],
            'residual_mapping_targets':[k for k in reg['targets'] if k in assigned],
            'unresolved_review_targets':[k for k in reg['targets'] if k in flagged],
            'retained_source_ids':sorted(selected)}


def check_membership(reg,selected,check):
    h=reg.get('legal_freeze',{}).get('mapping_handoff')
    if h is not None:
        check(set(selected)<=set(h['retained_source_ids']),
              'Official corpus membership is frozen; no new retained source IDs in adaptation')


def issue_for(issues,key,kind=None):
    return any(key in i['target_keys'] and (kind is None or i.get('kind')==kind) for i in issues)


def handoff_issues(reg):
    h=reg.get('legal_freeze',{}).get('mapping_handoff',{})
    return [*h.get('review_issues',[]),*h.get('structural_issues',[])]


# Explicit references not present in the current definition index are reported,
# never silently replaced by another edition or act. Existing exact current
# reference recursion remains unchanged in active_definitions.DefinitionIndex.
def missing_definition_refs(sources,requests):
    import active_definitions as ad
    out=[];seen=set()
    for q in requests:
        if not q.get('active_definition_lookup'):continue
        linked={v['source_id'] for v in q.get('definition_reference_links',[])}
        for sid in q.get('source_ids',[]):
            row=sources.get(sid,{})
            if row.get('kind')!='Begrip' or sid in linked or sid in seen:continue
            _,sep,body=row.get('text','').partition(':')
            if not sep:continue
            ref=ad.REF.fullmatch(' '.join(body.split()).strip())
            if not ref:continue
            term,address,title=ref.groups();seen.add(sid)
            out.append({'source_id':sid,'term':term,'address':address,'document':title.rstrip(';. '),
                        'status':'EXPLICIT_REFERENCE_NOT_RESOLVED_IN_CURRENT_DEFINITION_INDEX'})
    return out


def redact_replay_requests(reg,requests):
    out=copy.deepcopy(requests)
    historical=set(reg.get('mapping_replay',{}).get('prior_request_ids',[]))
    for q in out:
        if q['request_id'] in historical:
            for question in q['questions']:
                question['reason']='Prior lookup evidence or outcome; assess relevance only to the projected reference logic.'
    return out
