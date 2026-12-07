"""Deterministic pruning of redundant NODE/RULE mapping targets, not DMN logic.
Singleton, verified projected Boolean ANY, unchanged Boolean identity tables
and verified inactive hit policies qualify. All execution nodes, rules and edges remain in the reference context.
"""
from itertools import product

POLICY = 'STRUCTURAL_BOOLEAN_IDENTITY_AND_HIT_POLICY_PRUNING_V410'
RECEIPT = 'structural_mapping_pruning.private.json'
FIELD = 'structural_mapping_pruning'
ANY_CLASS = 'PROJECTED_ANY_BOOLEAN_DISJUNCTION'
IDENTITY_CLASS = 'BOOLEAN_IDENTITY'
HIT_POLICY_CLASS = 'VERIFIED_NO_INDEPENDENT_HIT_POLICY_EFFECT'
BOOL = {'feel:boolean', 'boolean'}


def owners(record):
    """Preserve the singleton receipt schema; multi-owner entries are explicit."""
    if 'owner_targets' in record:
        if 'owner_target' in record or record.get('classification') not in (ANY_CLASS, IDENTITY_CLASS, HIT_POLICY_CLASS):
            raise ValueError('Invalid multi-owner pruning record')
        return record['owner_targets']
    return [record['owner_target']]


def _any_candidate(n, old, ix, excluded):
    rows = n['rules']; original = old['rules']; cols = n['columns']
    if not (n['hit_policy'] == old['hit_policy'] == 'ANY'
            and len(rows) == 2 and len(original) == 3 and len(cols) == 2
            and n.get('type') in BOOL and n['id'] not in ix.get('terminal_ids', [])
            and all(c.get('type') in BOOL for c in cols)):
        return False
    byid = {v['id']: v for v in ix['nodes']}
    deps = n.get('dependencies', [])
    if not (len(deps) == 2 and all(d['kind'] == 'requiredDecision' and d['id'] in byid and d['id'] != n['id'] for d in deps)
            and len({d['id'] for d in deps}) == 2
            and all(byid[d['id']].get('type') in BOOL for d in deps)
            and {c['expression'] for c in cols} == {byid[d['id']]['name'] for d in deps}
            and len({c['expression'] for c in cols}) == 2):
        return False
    if not (all(r['then'] == ['true'] and len(r['when']) == 2 and r['when'].count('-') == 1
                and all(v in ('true','false','-') for v in r['when']) for r in rows)
            and rows[0]['when'].index('-') != rows[1]['when'].index('-')):
        return False
    kept = {r['id'] for r in rows}
    missing = [r for r in original if r['id'] not in kept]
    if len(kept) != 2 or len(missing) != 1 or any(r not in original for r in rows):
        return False
    r = missing[0]
    if not (r['then'] == ['false'] and len(r['when']) == 2 and all(v in ('true','false') for v in r['when'])):
        return False
    evidence = excluded.get((n['id'],r['id']), {})
    if not (evidence.get('classification') == 'UNREACHABLE_IN_VERIFIED_PROJECTED_FINITE_GRID'
            and evidence.get('original_match_count') == 0
            and evidence.get('projected_match_count') == 0
            and evidence.get('projected_selected_count') == 0
            and evidence.get('projected_evaluated_count',0) > 0):
        return False
    # The removed row must be precisely the Boolean complement of the two
    # retained alternatives; do not infer any behavior for null/no-hit.
    for ab in product(('false','true'), repeat=2):
        hits = [x['then'][0] for x in original if all(v=='-' or v==b for v,b in zip(x['when'],ab))]
        if set(hits) != ({'false'} if list(ab)==r['when'] else {'true'}):
            return False
    return True


def plan(original, projected, reachability_receipt=None, *, identity=True, reachability_registry=None):
    orig = original['audit_only']['reference_model']['index']
    ix = projected['audit_only']['reference_model']['index']
    originals = {n['id']: n for n in orig['nodes']}
    values = {v['name'] for v in ix['inputs'] + ix['nodes']}
    # Active callers pass the independently validated reachability receipt.
    # Without one, no additional ANY table may be removed.
    excluded = {}
    if (reachability_receipt and reachability_receipt.get('model_id') == original['model_id']
            and reachability_receipt.get('policy') == 'FINITE_GRID_REACHABILITY_PROJECTION_V1'
            and reachability_receipt.get('scope') == 'FINITE_TEST_GRID_WITH_FIXED_STTR_PROJECTION'):
        import runtime
        if reachability_receipt.get('projected_index_sha256') != runtime.digest(ix):
            raise ValueError('ANY pruning requires the exact verified projection')
        excluded = {(r['node_id'],r['rule_id']):r for r in reachability_receipt['excluded_rules']}
    removed = {}
    for n in ix['nodes']:
        rows = n['rules']
        if not (n['hit_policy'] in ('FIRST', 'ANY', 'UNIQUE')
                and n['aggregation'] is None and len(n['outputs']) == 1
                and all(o.get('default') is None and o.get('output_values') is None for o in n['outputs'])
                and all(c.get('input_values') is None and c['expression'] in values for c in n['columns'])):
            continue
        old = originals[n['id']]
        key = 'NODE:' + n['id']
        base = {'node_id': n['id'], 'hit_policy': n['hit_policy'], 'original_rule_count': len(old['rules']), 'retained_rule_count': len(rows)}
        if len(rows) == 1:
            removed[key] = {**base, 'owner_target': 'RULE:' + rows[0]['id'],
                            'classification': 'ORIGINAL_SINGLE_RULE' if len(old['rules']) == 1 else 'PROJECTED_SINGLE_RULE'}
        elif _any_candidate(n, old, ix, excluded):
            removed[key] = {**base, 'owner_targets': ['RULE:'+r['id'] for r in rows], 'classification': ANY_CLASS}
    # The original replay is validated by reachability_projection.load/apply.
    # Use its full original scope, not the smaller fixed-input projection.
    policy_audit = {}
    if reachability_registry is not None:
        extra, policy_audit = _hit_policy_plan(original, projected, reachability_receipt,
                                             reachability_registry, removed)
        removed.update(extra)
    if identity:
        removed.update(_identity_plan(orig, ix, removed))
    rules = {r: k for k,v in removed.items() if v['classification']==IDENTITY_CLASS for r in v['removed_rule_targets']}
    total = len(ix['nodes']) + sum(len(n['rules']) for n in ix['nodes'])
    return {'policy': POLICY, 'removed_node_targets': removed, 'removed_rule_targets': rules,
            **({'hit_policy_audit': policy_audit} if reachability_registry is not None else {}),
            'counts': {'targets_before': total, 'targets_after': total-len(removed)-len(rules),
                       'pruned_node_targets': len(removed),
                       **({'pruned_rule_targets':len(rules), 'boolean_identity_nodes':sum(v['classification']==IDENTITY_CLASS for v in removed.values()), 'boolean_identity_child_nodes':sum(v['classification']==IDENTITY_CLASS and v['source_kind']=='requiredDecision' for v in removed.values()), 'boolean_identity_input_nodes':sum(v['classification']==IDENTITY_CLASS and v['source_kind']=='requiredInput' for v in removed.values())} if identity else {}),
                       'original_single_rule': sum(x['classification']=='ORIGINAL_SINGLE_RULE' for x in removed.values()),
                       'projected_single_rule': sum(x['classification']=='PROJECTED_SINGLE_RULE' for x in removed.values()),
                       'projected_any_boolean_disjunction': sum(x['classification']==ANY_CLASS for x in removed.values()),
                       **({'hit_policy_pruned_nodes':sum(x['classification']==HIT_POLICY_CLASS for x in removed.values())} if reachability_registry is not None else {})}}



def _hit_policy_plan(original, projected, receipt, registry, already_removed):
    """Finite-grid proof of no extra policy effect, not a proof of legal meaning.

    Use all original scenarios and rule matches, including subsequently pruned
    rules. The receipt binds the independently validated replay to these exact
    indices. Keep diagnostics private; only ownership is exposed to the LLM.
    """
    import runtime
    import reachability_projection as rp
    mid = original['model_id']
    orig = original['audit_only']['reference_model']['index']
    ix = projected['audit_only']['reference_model']['index']
    m = registry.get('models', {}).get(mid)
    if not (m and receipt and receipt.get('policy') == rp.POLICY
            and receipt.get('scope') == rp.SCOPE and receipt.get('model_id') == mid
            and receipt.get('registry_sha256') == runtime.digest(registry)
            and receipt.get('model_evidence_sha256') == runtime.digest(m)
            and receipt.get('projected_index_sha256') == runtime.digest(ix)
            and m.get('reference_index_sha256') == runtime.digest(orig)
            and m.get('source_sha256') == original['audit_only']['reference_model']['sha256']):
        raise ValueError('Hit policy pruning requires exact verified reachability evidence')
    audit = {'scope':'COMPLETE_ORIGINAL_FINITE_TEST_GRID',
             'method':registry['method'], 'model_evidence_sha256':runtime.digest(m),
             'paired_intermediate_verification':m['paired_intermediate_verification'],
             'nodes':{}}
    old = {n['id']:n for n in orig['nodes']}
    evidence = {n['node_id']:n for n in m['nodes']}
    rules = {(r['node_id'],r['rule_id']):r for r in m['rules']}
    total = m['original_cases']; out = {}
    for n in ix['nodes']:
        key = 'NODE:'+n['id']
        if key in already_removed: continue
        o = old[n['id']]; e = evidence.get(n['id'],{}); stats = e.get('original',{})
        policy = n['hit_policy']; rows = n['rules']; original_rows = o['rules']
        result = {'hit_policy':policy,'decision':'RETAIN','reason':'UNVERIFIED_OR_UNSUPPORTED'}
        audit['nodes'][key] = result
        if not (m.get('reconstruction_verified') is True
                and m.get('final_outputs_verified_against_baseline') is True
                and m.get('intermediate_distributions_verified_against_baseline') is True
                and type(total) is int and total > 0
                and e.get('original_distribution_matches_drools') is True and not e.get('unsupported')
                and e.get('hit_policy') == policy == o['hit_policy']
                and stats.get('evaluated') == stats.get('verified') == total
                and stats.get('unknown') == stats.get('invalid_hit_policy') == 0
                and type(stats.get('no_hit')) is int and 0 <= stats['no_hit'] <= total): continue
        if not (policy in ('UNIQUE','ANY','FIRST','COLLECT') and rows
                and all(v.get('aggregation') is None and len(v['outputs']) == 1
                        and all(x.get('default') is None and x.get('output_values') is None for x in v['outputs'])
                        and all(c.get('input_values') is None for c in v['columns']) for v in (o,n))):
            result['reason']='DEFAULT_AGGREGATION_OR_OUTPUT_CONSTRAINT'; continue
        # Retained rule outputs must not have been transformed by projection.
        original_by_id = {r['id']:r for r in original_rows}
        if any(r['id'] not in original_by_id or r['then'] != original_by_id[r['id']]['then'] for r in rows):
            result['reason']='PROJECTED_OUTPUT_CHANGED'; continue
        rr = [rules.get((n['id'],r['id']),{}) for r in original_rows]
        if not all(r.get('hit_policy') == policy and r.get('original',{}).get('evaluated') == total
                   and r['original'].get('unknown_predicate') == r['original'].get('unknown_selection') == 0
                   and type(r['original'].get('matched')) is int and 0 <= r['original']['matched'] <= total for r in rr): continue
        excess = sum(r['original']['matched'] for r in rr) - (total-stats['no_hit'])
        if excess < 0: raise ValueError('Inconsistent verified match/no-hit counts: '+key)
        result['excess_matches'] = excess
        # ANY validity verifies equal outputs for simultaneous matches. For FIRST,
        # aggregate counts alone cannot prove equal outputs; identical literal
        # output expressions suffice, otherwise retain on any overlap.
        if excess == 0 or policy == 'ANY' or (policy == 'FIRST' and all(r['then']==original_rows[0]['then'] for r in original_rows)):
            result.update(decision='PRUNE',reason='NO_CONFLICTING_POLICY_EFFECT')
            out[key]={'node_id':n['id'],'hit_policy':policy,'original_rule_count':len(original_rows),
                      'retained_rule_count':len(rows),'owner_targets':['RULE:'+r['id'] for r in rows],
                      'classification':HIT_POLICY_CLASS}
        else: result['reason']='OVERLAP_REQUIRES_ANALYSIS'
    return out, audit


def _identity_plan(orig, ix, header_pruning):
    """Exclude only complete, unchanged literal Boolean identity tables.

    This is mapping ownership transfer, NOT execution-graph contraction. Keep
    exact labels, source/consumer boundaries and the original no-hit semantics.
    No legal inference, new domain assumption or automatic source retention.
    """
    nodes={n['id']:n for n in ix['nodes']}; inputs={n['id']:n for n in ix['inputs']}
    from collections import Counter
    names=Counter(v['name'] for v in ix['inputs']+ix['nodes'])
    old={n['id']:n for n in orig['nodes']}; terminal=set(ix.get('terminal_ids',[]))|set(orig.get('terminal_ids',[]))
    consumers={k:[] for k in nodes}
    for n in nodes.values():
        for d in n.get('dependencies',[]):
            if d['kind']=='requiredDecision' and d['id'] in nodes:consumers[d['id']].append(n['id'])
    candidates={}
    for k,n in nodes.items():
        rows=n.get('rules',[]); cols=n.get('columns',[]); deps=n.get('dependencies',[]); outs=n.get('outputs',[])
        if not (n==old.get(k) and k not in terminal and consumers[k] and n.get('type') in BOOL
                and n.get('hit_policy') in ('UNIQUE','ANY') and n.get('aggregation') is None
                and len(rows)==2 and len(cols)==len(deps)==len(outs)==1
                and cols[0].get('type') in BOOL and cols[0].get('input_values') is None
                and outs[0].get('default') is None and outs[0].get('output_values') is None
                and set(outs[0].get('attributes',{}))<={'id'}
                and not n.get('annotations') and not any(r.get('annotations') for r in rows)
                and {(tuple(r['when']),tuple(r['then'])) for r in rows}=={(('true',),('true',)),(('false',),('false',))}):continue
        d=deps[0]; src=(nodes if d['kind']=='requiredDecision' else inputs if d['kind']=='requiredInput' else {}).get(d['id'])
        if not src or d['id']==k or src.get('type') not in BOOL or cols[0]['expression']!=src['name'] or names[src['name']]!=1:continue
        candidates[k]=d
    # Fail closed on malformed cyclic identity chains or missing retained boundary.
    def origin(k):
        seen=set(); chain=[]
        while k in candidates:
            if k in seen:raise ValueError('Cyclic Boolean identity chain')
            seen.add(k);chain.append(k);k=candidates[k]['id']
        return k,chain
    def downstream(k,path):
        if k in path:raise ValueError('Cyclic Boolean identity consumers')
        if k not in candidates:return {k}
        return set().union(*(downstream(v,path|{k}) for v in consumers[k]))
    def boundary_targets(k):
        if k not in nodes:return []
        n=nodes[k];nk='NODE:'+k
        return (['RULE:'+r['id'] for r in n['rules']] if nk in header_pruning else [nk]+['RULE:'+r['id'] for r in n['rules']])
    result={}
    for k,d in candidates.items():
        root,chain=origin(k); dest=downstream(k,set())
        if not dest:raise ValueError('Identity mapping lacks retained consumer')
        n=nodes[k]; source=(nodes if d['kind']=='requiredDecision' else inputs)[d['id']]
        producer=boundary_targets(root); consumer=[t for v in nodes if v in dest for t in boundary_targets(v)]
        owner=list(dict.fromkeys(producer+consumer))
        if not owner:raise ValueError('Identity mapping lacks legal owner')
        result['NODE:'+k]={'classification':IDENTITY_CLASS,'node_id':k,'node_name':n['name'],
            'source_kind':d['kind'],'source_id':d['id'],'source_name':source['name'],
            'origin_id':root,'origin_name':(nodes.get(root) or inputs[root])['name'],
            'upstream_identity_chain':chain,'consumer_node_ids':[v for v in nodes if v in dest],
            'producer_targets':producer,'consumer_targets':consumer,'owner_targets':owner,
            'removed_rule_targets':['RULE:'+r['id'] for r in n['rules']],
            'hit_policy':n['hit_policy'],'original_rule_count':2,'retained_rule_count':2,
            'semantics':'LITERAL_BOOLEAN_IDENTITY_ONLY; KEEP_ORIGINAL_NULL_AND_NO_HIT'}
    return result


def internal_keys(pruning):
    return set((pruning or {}).get('removed_node_targets',{}))|set((pruning or {}).get('removed_rule_targets',{}))


def identity_context(pruning, keys):
    """Exact identity context needed when any retained boundary owner is assessed."""
    return {k:v for k,v in (pruning or {}).get('removed_node_targets',{}).items()
            if v['classification']==IDENTITY_CLASS and set(v['owner_targets'])&set(keys)}
