"""Private benchmark-scoped mapping projection for RGSA 3.8.17.

Only rules with zero matches in the complete fixed-STTR test grid, established
by the supported deterministic DMN reconstruction and checked against the prior
Drools final arrays and all decision result distributions, are excluded. The
original executable XML, legal texts, external I/O contract, test domains and
frozen dataset split are never edited. No proof evidence or removed rule IDs
is sent to an LLM; this is a private preprocessing receipt, not a normative
assessment or a reference adaptation.
"""
import refactor_binding
from pathlib import Path
from collections import Counter
import runtime, fixed_inputs, reference_input_behavior as behavior

FILE='rule_reachability_reconstruction.private.json'
RECEIPT='reachability_projection.private.json'
POLICY='FINITE_GRID_REACHABILITY_PROJECTION_V1'
REPLAY_POLICY='COMPACT_GRID_RULE_REPLAY_V1'
SCOPE='FINITE_TEST_GRID_WITH_FIXED_STTR_PROJECTION'
CLASSES={'REACHABLE','UNREACHABLE','SHADOWED','UNKNOWN'}
EXPOSURE='REFERENCE_GUIDED_PRIVATE_SCOPE_SELECTION'


def check(ok,msg):
    if not ok:raise ValueError(msg)


def _record_identity(m,b):
    return (m.get('source_sha256')==b['reference_sha256'] and
            m.get('package_signature')==b['package_signature'] and
            m.get('golden_grid_sha256')==b['grid_sha256'] and
            m.get('fixed_inputs')==b['fixed_inputs'] and
            m.get('original_cases')==b['original_cases'] and
            m.get('projected_cases')==b['projected_cases'])


def _count(v):return type(v) is int and v>=0


def validate_rule_scope(record,total,eligible,policy):
    fields={'evaluated','matched','selected','unknown_predicate','unknown_selection','classification'}
    check(isinstance(record,dict) and set(record)==fields,'Invalid reachability rule fields')
    check(all(_count(record[k]) for k in fields-{'classification'}) and record['evaluated']==total,'Invalid reachability rule coverage')
    matched,selected,u,us=(record[k] for k in ('matched','selected','unknown_predicate','unknown_selection'))
    check(0<=selected<=matched<=total and matched+u<=total and us<=total,'Inconsistent reachability counts')
    if not eligible or u or us:expected='UNKNOWN'
    elif matched==0:expected='UNREACHABLE'
    elif selected==0 and policy=='FIRST':expected='SHADOWED'
    elif selected>0:expected='REACHABLE'
    else:expected='UNKNOWN'
    check(record['classification']==expected,'Reachability classification disagrees with evidence')
    return expected


def validate_model(m,b):
    check(_record_identity(m,b) and m.get('coverage')=='COMPLETE_ORIGINAL_AND_FIXED_PROJECTED_GRIDS','Reference reachability identity/coverage mismatch')
    check(m.get('paired_intermediate_verification') is False,'Unexpected reachability evidence method')
    check(type(m.get('original_final_mismatches')) is int and 0<=m['original_final_mismatches']<=m['original_cases'] and type(m.get('projected_final_mismatches')) is int and 0<=m['projected_final_mismatches']<=min(m['projected_cases'],m['original_final_mismatches']),'Invalid final replay counts')
    check(m.get('final_outputs_verified_against_baseline') is (m['original_final_mismatches']==0),'Inconsistent final replay verification')
    nodes=m.get('nodes');rules=m.get('rules');check(isinstance(nodes,list) and nodes and isinstance(rules,list) and rules,'Missing reachability targets')
    bynode={n['node_id']:n for n in nodes};check(len(bynode)==len(nodes),'Duplicate decision in reachability evidence')
    bad=[];unsupported=[]
    for n in nodes:
        check(type(n.get('original_distribution_matches_drools')) is bool,'Missing decision distribution verification')
        if not n['original_distribution_matches_drools']:bad.append(n['node_id'])
        for scope,total in (('original',m['original_cases']),('projected',m['projected_cases'])):
            x=n[scope];fields={'evaluated','unknown','invalid_hit_policy','output_mismatch','verified','no_hit'}
            check(set(x)==fields and x['output_mismatch'] is None and all(_count(x[k]) for k in fields-{'output_mismatch'}),'Invalid reconstructed decision coverage')
            check(x['evaluated']==total and x['unknown']+x['invalid_hit_policy']+x['verified']==total and x['no_hit']<=x['verified'],'Inconsistent reconstructed decision coverage')
        if n['original']['verified']!=m['original_cases']:unsupported.append(n['node_id'])
        check(not n['unsupported'] or n['original']['unknown']==m['original_cases'],'Unsupported node marked verified')
    check(set(bad)==set(m.get('intermediate_distribution_mismatch_node_ids',[])) and set(unsupported)==set(m.get('unsupported_or_invalid_node_ids',[])),'Decision verification summary differs')
    check(m.get('intermediate_distributions_verified_against_baseline') is (not bad),'Inconsistent distribution verification')
    eligible=not m['original_final_mismatches'] and not m['projected_final_mismatches'] and not bad and not unsupported
    check(m.get('reconstruction_verified') is bool(eligible),'Inconsistent model replay verification')
    seen=set()
    for r in rules:
        k=(r['node_id'],r['rule_id']);check(k not in seen and r['node_id'] in bynode and r['hit_policy']==bynode[r['node_id']]['hit_policy'],'Duplicate/foreign rule or hit policy mismatch');seen.add(k)
        for scope,total in (('original',m['original_cases']),('projected',m['projected_cases'])):validate_rule_scope(r[scope],total,eligible,r['hit_policy'])
        for field in ('matched','selected','unknown_predicate','unknown_selection'):
            check(r['projected'][field]<=r['original'][field],'Projected rule count exceeds original')
    return m


def load(root,behavior_registry=None):
    root=Path(root);reg=behavior.read(root/FILE);b=behavior_registry if behavior_registry is not None else behavior.load(root)
    check(reg.get('policy')==REPLAY_POLICY and reg.get('scope')==SCOPE and reg.get('method')=='DETERMINISTIC_DMN_RECONSTRUCTION_FROM_COMPACT_GOLDEN_GRID' and reg.get('complete_all_models') is True,'Invalid/incomplete reachability registry')
    check(reg.get('baseline_archive_sha256')==b['archive_sha256'] and reg.get('input_behavior_registry_file_sha256')==behavior.sha((root/behavior.FILE).read_bytes()),'Reachability registry has different benchmark provenance')
    check(refactor_binding.matches(root, 'replay_compact_grid.py', reg.get('audit_implementation_sha256')) and refactor_binding.matches(root, 'audit_rule_reachability.py', reg.get('unary_and_raw_audit_implementation_sha256')),'Reachability audit implementation changed')
    check(isinstance(reg.get('models'),dict) and set(reg['models'])==set(b['models']),'Reachability model inventory differs')
    for mid,m in reg['models'].items():
        check(m.get('model_id')==mid,'Reachability model ID mismatch');validate_model(m,b['models'][mid])
    s=reg['summary'];models=reg['models'].values();rules=[r for m in models for r in m['rules']]
    check(s.get('completed_models')==s.get('models')==len(reg['models']) and s.get('rules')==len(rules) and s.get('nodes')==sum(len(m['nodes']) for m in models),'Reachability inventory summary differs')
    check(s.get('original_cases')==b['original_cases']==sum(m['original_cases'] for m in models) and s.get('projected_cases')==b['projected_cases']==sum(m['projected_cases'] for m in models),'Reachability scenario summary differs')
    for scope in ('original','projected'):check(s.get(scope+'_classes')==dict(Counter(r[scope]['classification'] for r in rules)),'Reachability classification summary differs')
    check(s.get('reconstruction_verified_models')==sum(m['reconstruction_verified'] for m in models),'Reachability verified model summary differs')
    return reg


def apply(original_pkg,projected_pkg,registry,registry_sha256=None):
    """In-place restriction of the already separate Mapping package only."""
    mid=original_pkg['model_id'];check(projected_pkg is not original_pkg,'Never mutate the original reference package')
    check(projected_pkg['model_id']==mid and mid in registry['models'],'Reachability model mismatch')
    rec=registry['models'][mid];ix=original_pkg['audit_only']['reference_model']['index'];p=projected_pkg['audit_only']['reference_model']['index']
    check(p is not ix,'Never mutate the original reference index')
    check(rec['source_sha256']==original_pkg['audit_only']['reference_model']['sha256'] and rec['reference_index_sha256']==runtime.digest(ix) and rec['package_signature']==behavior.package_signature(original_pkg),'Reachability evidence differs from original package/index')
    check(rec['fixed_inputs']=={d['name']:d['value'] for d in fixed_inputs.inventory(original_pkg['interface_source_metadata']['inputs']).values()},'Reachability proof fixed-input scope differs')
    original={(n['id'],r['id']):n['hit_policy'] for n in ix['nodes'] for r in n['rules']};rows={(r['node_id'],r['rule_id']):r for r in rec['rules']}
    check(len(rows)==len(rec['rules']) and set(rows)==set(original) and {k:v['hit_policy'] for k,v in rows.items()}==original,'Reachability proof does not cover every original rule')
    check({n['node_id']:(n['name'],n['hit_policy']) for n in rec['nodes']}=={n['id']:(n['name'],n['hit_policy']) for n in ix['nodes']},'Reachability proof does not cover every original node')
    before=runtime.digest(p);excluded=[];retained=0;seen=set()
    for n in p['nodes']:
        kept=[]
        for rule in n['rules']:
            k=(n['id'],rule['id']);check(k in rows and k not in seen and rows[k]['hit_policy']==n['hit_policy'],'Projected rule identity mismatch');seen.add(k)
            row=rows[k];cls=validate_rule_scope(row['projected'],rec['projected_cases'],rec['reconstruction_verified'],n['hit_policy'])
            if cls=='UNREACHABLE':
                check(row['projected']['matched']==row['projected']['selected']==row['projected']['unknown_predicate']==row['projected']['unknown_selection']==0,'Unproven rule exclusion')
                excluded.append({'node_id':n['id'],'rule_id':rule['id'],'classification':'UNREACHABLE_IN_VERIFIED_PROJECTED_FINITE_GRID','original_match_count':row['original']['matched'],'projected_match_count':0,'projected_selected_count':0,'projected_evaluated_count':rec['projected_cases']})
            else:kept.append(rule)
        # Dataset currently has no such nodes. Fail closed if a new dataset
        # needs explicit no-hit node projection; never silently drop a node.
        check(not n['rules'] or bool(kept),'Reachability projection would create an empty table: '+n['id'])
        n['rules']=kept;retained+=len(kept)
    check(len(seen)==retained+len(excluded),'Reachability projection accounting mismatch')
    check({n['id'] for n in p['nodes']}<={n['id'] for n in ix['nodes']},'Projection introduced foreign nodes')
    return {'policy':POLICY,'scope':SCOPE,'model_id':mid,'registry_sha256':registry_sha256 or runtime.digest(registry),'model_evidence_sha256':runtime.digest(rec),'reference_sha256':rec['source_sha256'],'pre_reachability_index_sha256':before,'projected_index_sha256':runtime.digest(p),'fixed_inputs':rec['fixed_inputs'],'proof_method':registry['method'],'paired_intermediate_verification':False,'original_cases':rec['original_cases'],'projected_cases':rec['projected_cases'],'excluded_rules':excluded,'counts':{'rules_before':len(seen),'rules_after':retained,'excluded_unreachable_rules':len(excluded),'nodes':len(p['nodes']),'mapping_targets_before':len(seen)+len(p['nodes']),'mapping_targets_after':retained+len(p['nodes'])},'reference_exposure':EXPOSURE}
