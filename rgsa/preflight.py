#!/usr/bin/env python3
"""RGSA 5.0 stage 1: verified compression and unified target inventory.
Private preprocessing only. No legal inference, API calls or public export.
"""
from __future__ import annotations
import source_paths
import argparse, csv, hashlib, json
from pathlib import Path
from collections import Counter
import fixed_inputs, reference_input_behavior as behavior, reachability_projection as reach
import runtime, legal_grounding, compress_graph as compressor, audit_rule_reachability as audit

ROOT = Path(__file__).resolve().parent
POLICY = 'RGSA_V50_COMPRESSED_JOINT_PREFLIGHT_V1'
THRESHOLD = 50

def require(ok, message):
    if not ok:
        raise ValueError(message)

def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path): return json.loads(Path(path).read_text(encoding='utf-8'))
def dump(path, obj):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
def reasoning(count, threshold=THRESHOLD):
    require(type(count) is int and count > 0 and type(threshold) is int and threshold > 0, 'Invalid target count/threshold')
    return 'high' if count > threshold else 'medium'

def predicate_refs(p):
    if type(p) is bool: return set()
    require(isinstance(p, list) and bool(p), 'Invalid predicate')
    op = p[0]
    if op == 'test':
        require(len(p) == 4 and isinstance(p[1], str) and isinstance(p[2], str) and isinstance(p[3], list), 'Malformed unary test')
        return {p[1]}
    require((op == 'not' and len(p) == 2) or (op in ('and','or') and len(p) >= 3), 'Unknown predicate operator/arity')
    return set().union(*(predicate_refs(q) for q in p[1:]))

def inventory(graph, private, pkg, model_evidence, threshold=THRESHOLD):
    mid = pkg['model_id']; ref = pkg['audit_only']['reference_model']; ix = ref['index']
    require(graph['model_id'] == mid and private['source_sha256'] == ref['sha256'] == model_evidence['reference_sha256'], 'Model/XML identity mismatch')
    require(private['original_index'] == ix and private['original_legal_corpus'] == pkg['initial_legal_corpus'] and private['original_reference_conditions'] == pkg['audit_only'].get('reference_conditions',[]), 'Original legal/reference evidence differs')
    require(behavior.package_signature(pkg) == model_evidence['package_signature'], 'Package signature mismatch')
    _, sem, receipt = fixed_inputs.project(pkg)
    require(receipt == private['fixed_projection'], 'Fixed projection receipt changed')
    aliases = private['aliases']; originals = {v['id']:v for v in ix['inputs']+ix['nodes']}
    require(set(aliases) == set(originals) and len(set(aliases.values())) == len(aliases), 'Invalid compression aliases')
    free = {i['name']:i for i in sem['interface_source_metadata']['inputs']}
    ins = graph['inputs']; require(len(ins)==len(free) and {i['name'] for i in ins}==set(free), 'Compressed external interface differs')
    for i in ins:
        orig = free[i['name']]; require(i['type']==orig['type_ref'] and i['id']==aliases[orig['input_id']], 'Input binding changed')
    require(len(ix['terminal_ids'])==1 and graph['terminal']==aliases[ix['terminal_ids'][0]], 'Terminal binding changed')
    by_node={n['id']:n for n in ix['nodes']}; by_rule={r['id']:(n,r) for n in ix['nodes'] for r in n['rules']}
    require(len(by_rule)==sum(len(n['rules']) for n in ix['nodes']), 'Duplicate original rule IDs')
    reverse={v:k for k,v in aliases.items()}; seen={i['id'] for i in ins}; retained_nodes=set(); retained_rules=set(); targets={}; lineage=private['rule_lineage']
    verification=private['verification']; require(verification['cases']==model_evidence['projected_cases'] and verification['mismatches']==0 and not verification['first_mismatches'], 'Incomplete/failed behavioral verification receipt')
    for i in ins:
        k='INPUT:'+i['name']; targets[k]={'target_key':k,'level':'INPUT','graph_id':i['id']}
    targets['OUTPUT']={'target_key':'OUTPUT','level':'OUTPUT','graph_id':graph['terminal']}
    for n in graph['nodes']:
        nid=reverse.get(n['id']); require(nid in by_node and nid not in retained_nodes and n['id'] not in seen,'Unknown/duplicate graph node')
        old=by_node[nid]; require(n['policy']==(old['hit_policy'] or 'UNIQUE') and n['type']==old['type'], 'Node policy/type changed')
        overlap=verification['overlap_cases'][n['id']]; require(type(overlap) is int and 0<=overlap<=verification['cases'], 'Invalid overlap receipt')
        expected_node=bool(overlap and n['policy'] in ('FIRST','COLLECT'))
        require(type(n['node_mapping_target']) is bool and n['node_mapping_target']==expected_node, 'Node target classification changed')
        retained_nodes.add(nid); children=[]
        for r in n['rules']:
            rid=r['id']; require(rid in by_rule and by_rule[rid][0]['id']==nid and rid not in retained_rules,'Unknown, foreign or duplicate rule')
            require(predicate_refs(r['condition'])<=seen, 'Forward/unknown predicate dependency')
            prov=lineage[rid]; require(prov['original_node_id']==nid, 'Rule provenance owner changed')
            require(set(prov['technical_ancestor_node_ids'])<=set(by_node) and all(by_rule[x][0]['id'] in prov['technical_ancestor_node_ids'] for x in prov['technical_ancestor_rule_ids']), 'Invalid technical provenance')
            hits=verification['rule_hits'][rid]; require(type(hits) is int and 0<hits<=verification['cases'],'Unreachable/unverified retained rule')
            retained_rules.add(rid); key='RULE:'+rid; children.append(key);targets[key]={'target_key':key,'level':'RULE','node_id':nid,'rule_id':rid,'graph_id':n['id'],'children':[]}
        if expected_node:
            key='NODE:'+nid;targets[key]={'target_key':key,'level':'NODE','node_id':nid,'graph_id':n['id'],'children':children}
        seen.add(n['id'])
    require(graph['terminal'] in seen and bool(retained_rules), 'No retained terminal/rules')
    require(set(lineage)>=retained_rules and set(verification['overlap_cases'])=={n['id'] for n in graph['nodes']}, 'Incomplete graph provenance')
    require(set(verification['rule_hits'])>=retained_rules, 'Incomplete rule verification')
    removed={x['node_id'] for x in private['removed_adapters']}; require(not removed&retained_nodes and removed<=set(by_node),'Removed adapter still present')
    counts={k:0 for k in ('INPUT','OUTPUT','RULE','NODE')}; counts.update(Counter(x['level'] for x in targets.values()))
    return {'policy':POLICY,'model_id':mid,'target_counts':counts,'total_targets':len(targets),'threshold':threshold,'initial_solver_reasoning':reasoning(len(targets),threshold),'first_global_review_reasoning':'high','repair_reasoning':'medium','targets':targets,'compression_scope':reach.SCOPE,'verified_cases':verification['cases'],'mismatches':verification['mismatches']}

def expected_graph(model, registry):
    # Freshly reconstruct from original XML + independently bound benchmark.
    g,p=compressor.compress(model,registry)
    compressor.finalize(model,g,p,65536)
    # Canonical JSON roundtrip normalizes the compressor's private tuples.
    return json.loads(json.dumps(g)),json.loads(json.dumps(p))

def run(root, compressed, baseline, out, selection=(), threshold=THRESHOLD, reverify=False):
    root,compressed,baseline,out=map(Path,(root,compressed,baseline,out)); require(not out.exists() or not any(out.iterdir()), 'Use fresh output directory')
    model_reg=behavior.load(root); reach_reg=reach.load(root,model_reg)
    require(sha(baseline)==model_reg['archive_sha256'],'Baseline archive hash mismatch')
    package_manifest={r['model_id']:r for r in read(source_paths.prepared(root)/'manifest.json')}
    expected=set(model_reg['models']); names=set(selection) if selection else expected
    require(names and names<=expected,'Unknown model selection')
    require({p.stem for p in (compressed/'graphs').glob('*.json')}==expected and {p.stem for p in (compressed/'private').glob('*.json')}==expected,'Compression inventory incomplete or foreign')
    models=audit.load_models(root,baseline,sorted(names))[0] if reverify else None
    manifests=[]
    for mid in sorted(names):
        pp=source_paths.prepared(root)/'packages'/f'{mid}.json'; pkg=read(pp); require(sha(pp)==package_manifest[mid]['package_sha256'],'Prepared package checksum changed')
        ref=pkg['audit_only']['reference_model']; raw=(source_paths.prepared(root)/ref['xml_path']).read_bytes()
        require(hashlib.sha256(raw).hexdigest()==ref['sha256'] and legal_grounding.xml_index(raw)==ref['index'],'Original XML/index mismatch')
        gp=compressed/'graphs'/f'{mid}.json'; vp=compressed/'private'/f'{mid}.json'; g,p=read(gp),read(vp)
        plan=inventory(g,p,pkg,model_reg['models'][mid],threshold)
        if reverify:
            eg,ep=expected_graph(models[mid],reach_reg); require(g==eg and p==ep,'Stored compression differs from independently reconstructed graph/provenance: '+mid)
        plan.update(graph_sha256=sha(gp),provenance_sha256=sha(vp),package_sha256=sha(pp),reference_sha256=ref['sha256'],golden_grid_sha256=model_reg['models'][mid]['grid_sha256'],verification_mode='RECOMPUTED' if reverify else 'EXISTING_RECEIPT_CHECKED',pipeline_stage='PREFLIGHT_ONLY')
        plan['receipt_sha256']=runtime.digest(plan); dump(out/'private'/f'{mid}.json',plan); manifests.append(plan)
        print(f"{mid}: {plan['total_targets']} targets / {plan['initial_solver_reasoning']}",flush=True)
    rows=[{'model_id':p['model_id'],**p['target_counts'],'total_targets':p['total_targets'],'reasoning':p['initial_solver_reasoning'],'verified_cases':p['verified_cases'],'mismatches':p['mismatches']} for p in manifests]
    with (out/'inventory.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    summary={'policy':POLICY,'stage':'PREFLIGHT_ONLY','models':len(rows),'complete_dataset':names==expected,'threshold':threshold,'reasoning':dict(Counter(r['reasoning'] for r in rows)),'targets':{k:sum(r[k] for r in rows) for k in ('INPUT','OUTPUT','RULE','NODE','total_targets')},'verified_cases':sum(r['verified_cases'] for r in rows),'mismatches':sum(r['mismatches'] for r in rows),'verification_mode':'RECOMPUTED' if reverify else 'EXISTING_RECEIPT_CHECKED','baseline_sha256':sha(baseline),'compressor_sha256':sha(root/'compress_graph.py'),'preflight_sha256':sha(root/'preflight.py'),'model_receipts':{p['model_id']:p['receipt_sha256'] for p in manifests},'llm_requests':0}
    dump(out/'summary.json',summary);return summary

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--compressed',type=Path,default=ROOT/'compression_v5');p.add_argument('--baseline',type=Path,default=ROOT/'reference_behavior_audit_v3.zip');p.add_argument('--out',type=Path,required=True);p.add_argument('--select',action='append',default=[]);p.add_argument('--threshold',type=int,default=THRESHOLD);p.add_argument('--check-receipts-only',action='store_true',help='Diagnostic: do not independently replay behavior');a=p.parse_args(); print(json.dumps(run(a.root,a.compressed,a.baseline,a.out,a.select,a.threshold,not a.check_receipts_only),indent=2))
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Verification requires assertions enabled')
    main()
