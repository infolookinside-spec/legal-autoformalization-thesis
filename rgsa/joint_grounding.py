#!/usr/bin/env python3
"""RGSA 5.0 stage 2: joint request, strict patch/review contracts, freeze selection.
Offline dry-run entry point. Production retrieval/review journals and adaptation
integration are deliberately not activated by this module yet.
"""
from __future__ import annotations
import source_paths
import refactor_binding
import argparse, copy, json, re
from dataclasses import dataclass
from pathlib import Path
import runtime, legal_grounding, fixed_inputs, reference_input_behavior as behavior
import reference_input_domain as domain, semantic_alignment as semantics
import bounded_grounding as bg, reachability_projection as reach, wire_protocol
import normative_mapping as mapping, unified_retrieval as retrieval
import source_policy as scope_policy
import validation as validation
import prompt_context as prompt_context
import preflight as preflight
import search_address as addresses
import source_view as source_view
import temporal_resolution as temporal
import static_presence as presence

ROOT=Path(__file__).resolve().parent
POLICY='RGSA_V50_JOINT_CONTRACT_V7_SCOPED_GROUNDING'
MAPPING_LEVELS={'RULE','NODE'}
IO_LEVELS={'INPUT','OUTPUT'}
ISSUE_KINDS={'LEGAL_MISMATCH','SOURCE_GAP','UNRESOLVED','SEMANTIC_MISMATCH','EVIDENCE_RETENTION','CONTEXT_REQUIRED','OTHER'}
require=preflight.require

def text(v): return isinstance(v,str) and bool(v.strip())
def keys_exact(obj, keys):return isinstance(obj,dict) and set(obj)==set(keys)
def unique_strings(v):return isinstance(v,list) and all(text(x) for x in v) and len(v)==len(set(v))

def target_aliases(plan,g):
    out={};by_key=plan['targets']; by_input={t['graph_id']:k for k,t in by_key.items() if t['level']=='INPUT'}
    for i in g['inputs']:out[by_input[i['id']]]=i['id']
    out['OUTPUT']='OUTPUT';rn=0
    for n in g['nodes']:
        for r in n['rules']:
            rn+=1;out['RULE:'+r['id']]=f'R{rn:03d}'
        if n['node_mapping_target']:
            ks=[k for k,t in by_key.items() if t['level']=='NODE' and t['graph_id']==n['id']];require(len(ks)==1,'Node target missing');out[ks[0]]=n['id']
    require(set(out)==set(by_key) and len(set(out.values()))==len(out),'Joint target alias inventory mismatch')
    return out

def graph_view(g,p,aliases):
    """Only compressed executable conditions plus original descriptive provenance.
    Raw technical rules are not independent mapping targets or graph nodes.
    """
    ix=p['original_index']; bynode={n['id']:n for n in ix['nodes']}; reverse={v:k for k,v in p['aliases'].items()}
    def rule_annotation(n,r):return next(x['annotations'] for x in n['rules'] if x['id']==r)
    nodes=[]
    for n in g['nodes']:
        old=bynode[reverse[n['id']]]; rows=[]
        for r in n['rules']:
            lineage=p['rule_lineage'][r['id']]
            contexts=[]
            for k in lineage['technical_ancestor_node_ids']:
                x=bynode[k]; ann=[a for rr in x['rules'] for a in rr['annotations']];item={'name':x['name']}
                if x['annotations']:item['annotations']=x['annotations']
                if ann:item['rule_annotations']=ann
                contexts.append(item)
            row={'target_key':aliases['RULE:'+r['id']],'condition':r['condition'],'output':r['output']}
            if (ann:=rule_annotation(old,r['id'])):row['annotations']=ann
            if contexts:row['inlined_origin_context']=contexts
            rows.append(row)
        item={'id':n['id'],'name':old['name'],'type':n['type'],'hit_policy':n['policy'],'rules':rows}
        # Compression provenance is identical for all rules of a node in the
        # current dataset. Share it once, but preserve rule-local exceptions.
        common=rows[0].get('inlined_origin_context',[]) if rows else []
        if common and all(r.get('inlined_origin_context',[])==common for r in rows):
            item['inlined_origin_context']=common
            for r in rows:r.pop('inlined_origin_context')
        if old['annotations']:item['annotations']=old['annotations']
        if n['node_mapping_target']:item['target_key']=aliases['NODE:'+old['id']]
        nodes.append(item)
    return {'model_id':g['model_id'],'inputs':g['inputs'],'terminal':g['terminal'],'nodes':nodes}

@dataclass
class Context:
    root:Path
    plan:dict
    original_pkg:dict
    semantic_pkg:dict
    graph:dict
    targets:dict
    canonical_targets:dict
    evidence:dict
    source_aliases:dict
    sources:dict
    canonical_sources:dict
    source_records:dict
    scoped_local:dict
    scoped_external:dict
    scope:dict
    catalog_index:list
    external_index:list
    initial_source_ids:list
    reference_lookup_index:list
    binding_sha256:str
    prompt_evidence:dict
    static_presence_evidence:dict|None = None
    joint_prompt_dir:Path|None = None


def make_context(root,model_id,preflight_dir=None,*,threshold=50,working_source_ids=None,policy=None,behavior_registry=None,reach_registry=None,static_presence=True,joint_prompt_dir=None):
    root=Path(root);joint_prompt_dir=Path(joint_prompt_dir) if joint_prompt_dir is not None else root/'prompts'; preflight_dir=Path(preflight_dir or root/'verification_v50_preflight')
    pp=source_paths.prepared(root)/'packages'/f'{model_id}.json';gp=root/'compression_v5/graphs'/f'{model_id}.json';vp=root/'compression_v5/private'/f'{model_id}.json'
    manifest=preflight.read(preflight_dir/'private'/f'{model_id}.json'); receipt=manifest.pop('receipt_sha256')
    require(runtime.digest(manifest)==receipt and manifest['verification_mode']=='RECOMPUTED','Independent graph replay receipt required')
    require(manifest['graph_sha256']==preflight.sha(gp) and manifest['provenance_sha256']==preflight.sha(vp) and manifest['package_sha256']==preflight.sha(pp),'Compression/preflight identity changed')
    summary=preflight.read(preflight_dir/'summary.json')
    require(summary['model_receipts'][model_id]==receipt and refactor_binding.matches(root, 'compress_graph.py', summary['compressor_sha256']) and refactor_binding.matches(root, 'preflight.py', summary['preflight_sha256']),'Preflight implementation/manifest changed')
    pkg=preflight.read(pp);g=preflight.read(gp);p=preflight.read(vp); br=behavior_registry or behavior.load(root); rr=reach_registry or reach.load(root,br)
    plan=preflight.inventory(g,p,pkg,br['models'][model_id],threshold)
    require(plan['targets']==manifest['targets'],'Joint target inventory differs from verified compression')
    raw=(source_paths.prepared(root)/pkg['audit_only']['reference_model']['xml_path']).read_bytes()
    require(legal_grounding.sha(raw)==pkg['audit_only']['reference_model']['sha256'] and legal_grounding.xml_index(raw)==pkg['audit_only']['reference_model']['index'],'Original XML changed')
    projected,sem,_=fixed_inputs.project(pkg,raw);bg.attach_semantic_projection(sem,projected);sem.pop('input_domain_constraints',None)
    reach.apply(pkg,projected,rr);behavior.attach(pkg,projected,sem,br);domain.attach(pkg,projected,sem)
    static_evidence=None
    if static_presence:
        profiles,static_evidence=presence.combine(g,sem[behavior.ATTACHMENT])
        for profile in profiles.values():behavior.validate_profile(profile)
        for target_pkg in (sem,projected):target_pkg[behavior.ATTACHMENT]=copy.deepcopy(profiles)
    # Use the original initial source references, not the compressed rule inventory.
    if policy is None:policy=scope_policy.Policy(source_paths.policy(root),source_paths.prepared(root),source_paths.external(root),preflight.read(source_paths.prepared(root)/'source_catalog.json'))
    local,ext,initial,scope=temporal.scoped_pool(*policy.scope(model_id,pkg['audit_only']['initial_source_ids']))
    sa=legal_grounding.alias_map(local,ext,{})
    actual={**local,**ext}; ids=set(initial) if working_source_ids is None else set(working_source_ids)
    require(set(initial)<=ids<=set(actual),'Working pool outside independently established source scope')
    canon={k:actual[k] for k in sorted(ids)}; sources={sa[k]:v for k,v in canon.items()}
    # The v4.11 semantic validator can use the complete working pool; selection
    # is separate and includes any necessary legislation cited only by I/O.
    corpus=legal_grounding.legal_projection({'model_id':model_id,'source_decisions':[{'source_id':k,'decision':'INCLUDE'} for k in canon]},canon,pkg)
    evidence=semantics.prepare(sem,legal_grounding.convert_refs(corpus,sa))
    ta=target_aliases(plan,g); wire=wire_protocol.inventory(pkg)
    for row in [*evidence['inputs'],evidence['output']]:
        row['target_key']=ta[row['target_key']]
    # Distinct raw original aliases for bounded reference hints; never alter
    # executable compressed predicates or typed literal values.
    raw_alias={k:v for k,v in wire.items() if not k.startswith(('RULE:','NODE:','INPUT:'))}
    for row in [*evidence['inputs'],evidence['output']]:
        for field in ('reference_semantic_hints','output_reference_semantic_hints'):
            if field in row:row[field]=wire_protocol.translate(row[field],raw_alias)
    # Check public text for both target aliases and original private aliases.
    sem[wire_protocol.FIELD]={**wire,**ta}
    targets={}
    for k,t in plan['targets'].items():
        key=ta[k];row={'target_key':key,'level':t['level'],'graph_id':t['graph_id']}
        if t['level']=='NODE':row['children']=[ta[c] for c in t['children']]
        targets[key]=row
    li,ei=legal_grounding.retrieval_index(local,ext,sa)
    rli=[{'source_id':sa[k],'incoming_count':len(v['incoming']),'outgoing_count':len(v['outgoing'])} for k,v in sorted(scope['reference_lookup_graph'].items())]
    source_records=source_view.compact_sources(canon,sa)
    view=graph_view(g,p,ta)
    names={n['id']:n['name'] for n in p['original_index']['nodes']}
    removed_by_name={names[x['node_id']]:x['kind'] for x in p['removed_adapters']}
    ev=prompt_context.compact_interface(evidence,view,removed_by_name)
    binding=runtime.digest({'preflight_receipt':receipt,'policy_sha256':policy.sha256,'target_aliases':ta,'threshold':threshold,'working_sources':{k:runtime.digest(v) for k,v in canon.items()},'graph_view_sha256':runtime.digest(view),'prompt_evidence_sha256':runtime.digest(ev),'prompt_sha256':{k:preflight.sha(joint_prompt_dir/f'v50_joint_{k}.txt') for k in ('common','solver','review')}})
    if static_evidence is not None:binding=runtime.digest({'context_sha256':binding,'static_presence_sha256':runtime.digest(static_evidence)})
    return Context(root,plan,pkg,sem,view,targets,{v:k for k,v in ta.items()},evidence,sa,sources,canon,source_records,local,ext,scope,li,ei,[sa[k] for k in initial],rli,binding,ev,static_evidence,joint_prompt_dir)


def blank_state(ctx):return {'model_id':ctx.plan['model_id'],'io_records':{},'mappings':{},'source_requests':[]}

def validate_request(q,ctx,assigned,records):
    """One lookup shape/scope check. Search success is not a record requirement."""
    known=set(ctx.source_aliases.values()); roots={x['source_id'] for x in ctx.reference_lookup_index}
    require(isinstance(q,dict),'Invalid request');kind=q.get('request_type')
    common={'request_type','target_keys','source_ids','reason'}
    require(kind in ('DIRECT_LOOKUP','DEFINITION_LOOKUP','KEYWORD_SEARCH','REFERENCE_LOOKUP') and common<=set(q),'Unknown source request shape')
    ks=q['target_keys']; ids=q['source_ids']
    require(unique_strings(ks) and bool(ks) and set(ks)<=set(assigned),'Lookup outside editable target scope')
    require(not any(records.get(k,{}).get('assessment')=='NON_NORMATIVE' for k in ks),'Lookup on NON_NORMATIVE')
    require(unique_strings(ids) and set(ids)<=known and text(q['reason']),'Unknown source address/empty reason')
    if kind=='REFERENCE_LOOKUP':
        require(set(q)==common|{'direction'} and ids and set(ids)<=roots and q['direction'] in ('INCOMING','OUTGOING','BOTH'),'Reference lookup must use a primary indexed root')
    elif kind=='KEYWORD_SEARCH':
        require(set(q)==common|{'document','query'},'Malformed keyword request')
        addresses.keyword_request(q)
    else:
        return addresses.normalize(q,ctx)
    return copy.deepcopy(q)


def collect_requests(requests,ctx,assigned,records,*,remaining=3):
    """Reject individual operational requests, never their valid mapping rows."""
    require(type(remaining) is int and remaining>=0,'Invalid source budget')
    accepted=[];errors=[];unique_addresses=set();reverse={v:k for k,v in ctx.source_aliases.items()}
    if not isinstance(requests,list):return [],[{'description':'source_requests: expected array','target_keys':[]}]
    for i,q in enumerate(requests):
        try:
            require(remaining>0,'Retrieval budget exhausted')
            v=validate_request(q,ctx,assigned,records)
            # Exact duplicates have no independent operational effect. Canonical
            # address grouping across variants is performed by the resolver.
            if v in accepted:continue
            key=addresses.request_key({**v,'source_ids':[reverse[x] for x in v['source_ids']]},ctx)
            require(key in unique_addresses or len(unique_addresses)<retrieval.MAX_REQUESTS,'Maximum source requests per round reached')
            unique_addresses.add(key)
            accepted.append(v)
        except validation.VALIDATION_ERRORS as e:
            keys=q.get('target_keys',[]) if isinstance(q,dict) else []
            details={k:q[k] for k in ('request_type','document','query','article','paragraph','term','direction') if isinstance(q,dict) and isinstance(q.get(k),str)}
            errors.append({'field':f'source_requests[{i}]','target_keys':[k for k in keys if isinstance(k,str) and k in assigned] if isinstance(keys,list) else [],'description':str(e),**details})
    return accepted,errors


def validate_requests(requests,ctx,assigned,records,*,remaining=3):
    """Strict standalone helper; runtime uses collect_requests instead."""
    rows,errors=collect_requests(requests,ctx,assigned,records,remaining=remaining)
    require(not errors,'Invalid source request: '+str(errors))
    return rows


def validate_io(ctx,k,row):
    return validation.io_record(row,semantics.targets(ctx.evidence)[k],ctx)


def validate_mapping(ctx,k,row):
    require(isinstance(row,dict) and set(row)<=mapping.BASE_FIELDS and set(row)>=(mapping.BASE_FIELDS-{'rationale'}),'Unexpected/missing mapping fields (referrals and adaptations forbidden)')
    result=mapping.validate_record(row,ctx.targets[k],ctx.sources,legal_grounding)
    if result['assessment'] in ('SUPPORTED','LEGAL_MISMATCH'):
        require(any(temporal.active(ctx.sources[b['source_id']]) for b in result['basis']), f'{k}: historical definition alone cannot establish a current normative assessment')
    return result


def collect_patch(ctx,state,reply,assigned=None,*,source_rounds_remaining=3):
    """Preserve valid assigned records, report invalid/missing keys separately.

    The previous value of a failed replacement remains private context but
    does not satisfy the pending repair. No read-only record is ever modified.
    """
    assigned=list(ctx.targets if assigned is None else assigned)
    require(unique_strings(assigned) and bool(assigned) and set(assigned)<=set(ctx.targets),'Invalid assigned target set')
    require(keys_exact(reply,('model_id','io_records','mappings','source_requests')) and reply['model_id']==ctx.plan['model_id'],'Wrong joint response envelope')
    require(isinstance(reply['io_records'],list) and isinstance(reply['mappings'],list),'Wrong joint response arrays')
    io_keys=[k for k in assigned if ctx.targets[k]['level'] in IO_LEVELS]; map_keys=[k for k in assigned if ctx.targets[k]['level'] in MAPPING_LEVELS]
    ios,pi,ei=validation.collect_rows(reply['io_records'],io_keys,lambda k,r:validate_io(ctx,k,r),'io_records')
    maps,pm,em=validation.collect_rows(reply['mappings'],map_keys,lambda k,r:validate_mapping(ctx,k,r),'mappings')
    pending_set=set(pi)|set(pm);pending=[k for k in assigned if k in pending_set]
    trial=copy.deepcopy(state);require(trial['model_id']==ctx.plan['model_id'],'State/model identity mismatch')
    trial['io_records'].update(ios);trial['mappings'].update(maps)
    # For pending replacements the previous assessment is not authoritative.
    # The accumulated queue is checked against the complete repaired state
    # before any lookup can actually run.
    provisional_maps={k:v for k,v in trial['mappings'].items() if k not in pending_set}
    trial['source_requests'],request_errors=collect_requests(reply['source_requests'],ctx,assigned,provisional_maps,remaining=source_rounds_remaining)
    return trial,pending,ei+em,request_errors


def apply_patch(ctx,state,reply,assigned=None,*,source_rounds_remaining=3):
    """Strict complete-patch helper, retained for standalone callers/tests."""
    trial,pending,errors,request_errors=collect_patch(ctx,state,reply,assigned,source_rounds_remaining=source_rounds_remaining)
    require(not pending and not errors and not request_errors,'Invalid joint patch: '+str(errors+request_errors))
    return trial


def validate_state(ctx,state):
    require(keys_exact(state,('model_id','io_records','mappings','source_requests')) and state['model_id']==ctx.plan['model_id'],'Invalid joint state envelope')
    require(isinstance(state['io_records'],dict) and isinstance(state['mappings'],dict) and isinstance(state['source_requests'],list),'Invalid joint state collections')
    ios={k for k,t in ctx.targets.items() if t['level'] in IO_LEVELS}; maps=set(ctx.targets)-ios
    require(set(state['io_records'])==ios and set(state['mappings'])==maps,'Incomplete joint state')
    for k,row in state['io_records'].items():require(row==validate_io(ctx,k,row),'Noncanonical semantic record: '+k)
    for k,row in state['mappings'].items():require(set(row)==mapping.BASE_FIELDS and row==validate_mapping(ctx,k,row),'Noncanonical mapping record: '+k)
    return True


def project_interface(ctx,state):
    result=semantics.project(ctx.evidence,state['io_records'],ctx.semantic_pkg,record_validator=lambda row,base,evidence:validation.io_record(row,base,ctx))
    # Report the evidence actually disclosed in v5.0.4, not the old semantic
    # stage's full-table exposure. External values and definitions are unchanged.
    result['policy']={**result['policy'],'version':'5.0.7','non_leakage':'Controlled public L2 exposure: input sensitivity, external encoding and independently reviewed reconstructed external meaning only. Private semantic evidence consists of the verified compressed graph and compact original local label/encoding hints. No reference decision logic, scenario-output associations, test vectors or output distributions in the exported contract.'}
    for row in result['inputs']:
        if 'semantic_reconstruction' in row:row['semantic_reconstruction']['private_evidence_scope']='COMPRESSED_GRAPH_AND_INPUT_LOCAL_HINTS'
    if 'semantic_reconstruction' in result['output']:result['output']['semantic_reconstruction']['private_evidence_scope']='COMPRESSED_GRAPH_AND_OUTPUT_LOCAL_HINTS'
    return result


def selected_source_aliases(ctx,state,*,validated=False):
    """Private source union. Include I/O-only legal support, not all working law."""
    if not validated:validate_state(ctx,state)
    selected={}
    for k,row in state['mappings'].items():
        for b in row['basis']:selected.setdefault(b['source_id'],set()).add(k)
    for k,row in state['io_records'].items():
        for s in semantics.refs(row)&set(ctx.sources):selected.setdefault(s,set()).add(k)
    return {s:sorted(ks) for s,ks in sorted(selected.items())}


def validate_review(ctx,state,review):
    validate_state(ctx,state);require(not state['source_requests'],'Cannot approve review while lookups await resolution')
    require(keys_exact(review,('verdict','issues','adaptation_targets','summary','notes')),'Wrong joint review envelope')
    verdict=review['verdict']; issues=review['issues']; require(verdict in ('PASS','REVISE') and isinstance(issues,list) and (verdict=='PASS')== (not issues),'Verdict/issues mismatch')
    require(text(review['summary']) and isinstance(review['notes'],list) and all(text(x) for x in review['notes']),'Invalid review summary/notes')
    for i in issues:
        required={'target_keys','source_ids','kind','description'}
        require(isinstance(i,dict) and required<=set(i)<=required|{'repair_hint','counterexample_id'},'Malformed review issue')
        require('counterexample_id' not in i or isinstance(i['counterexample_id'],str) and re.fullmatch(r'CE[0-9]{3,8}',i['counterexample_id']) is not None,'Invalid counterexample identifier')
        require(unique_strings(i['target_keys']) and i['target_keys'] and set(i['target_keys'])<=set(ctx.targets),'Review issue outside targets')
        require(unique_strings(i['source_ids']) and set(i['source_ids'])<=set(ctx.sources),'Review issue cites invisible source')
        require(i['kind'] in ISSUE_KINDS and text(i['description']) and ('repair_hint' not in i or text(i['repair_hint'])),'Invalid review issue fields')
    a=review['adaptation_targets'];require(unique_strings(a) and set(a)<=set(state['mappings']) and all(state['mappings'][k]['assessment']!='NON_NORMATIVE' for k in a),'Illegal adaptation assignment')
    return {'policy':POLICY,'context_sha256':ctx.binding_sha256,'state_sha256':runtime.digest(state),'review':copy.deepcopy(review)}


def freeze_selection(ctx,state,receipt,*,allow_exhausted=False,exit_reason=None):
    """Candidate freeze selection; NOT public export or source-verification gate."""
    require(receipt==validate_review(ctx,state,receipt['review']),'Stale joint review')
    review=receipt['review']; passed=review['verdict']=='PASS'
    require(passed or allow_exhausted,'Non-PASS joint review without exhausted-budget authorization')
    exit_reason=exit_reason or ('PASS' if passed else 'REPAIR_BUDGET_EXHAUSTED')
    require(exit_reason in ({'PASS'} if passed else {'REPAIR_BUDGET_EXHAUSTED','COUNTEREXAMPLE_LIMIT_REACHED'}),'Joint exit reason/verdict mismatch')
    candidates=set(review['adaptation_targets'])
    if not passed:
        candidates.update(k for issue in review['issues'] for k in issue['target_keys'] if k in state['mappings'] and state['mappings'][k]['assessment']!='NON_NORMATIVE')
    union=selected_source_aliases(ctx,state,validated=True); reverse={v:k for k,v in ctx.source_aliases.items()}
    return {'status':'JOINT_SELECTION_NOT_EXPORT_APPROVED','context_sha256':ctx.binding_sha256,'state_sha256':runtime.digest(state),'review_sha256':runtime.digest(receipt),'interface_contract':project_interface(ctx,state),'official_source_targets':{reverse[s]:ks for s,ks in union.items()},'official_source_fingerprints':{reverse[s]:runtime.digest(ctx.sources[s]) for s in union},'adaptation_targets':sorted(candidates),'joint_review_verdict':review['verdict'],'joint_exit_reason':exit_reason,'outstanding_joint_issues':copy.deepcopy(review['issues']),'unresolved_io_issues':semantics.blockers(state['io_records'])}


def task_payload(ctx,state=None,assigned=None,feedback=(),*,role='solver',source_rounds_remaining=3):
    require(role in ('solver','review'),'Invalid joint role')
    state=state or blank_state(ctx); assigned=list(ctx.targets if assigned is None else assigned)
    require(unique_strings(assigned) and bool(assigned) and set(assigned)<=set(ctx.targets),'Invalid task targets')
    if role=='review':require(set(assigned)==set(ctx.targets),'Global review must include all targets');validate_state(ctx,state)
    ev=copy.deepcopy(ctx.prompt_evidence)
    # No raw benchmark, verification counts, uncompressed graph, or private alias map.
    return {'model_id':ctx.plan['model_id'],'model':ctx.graph,'interface_evidence':ev,'source_records':ctx.source_records,'catalog_index':ctx.catalog_index,'external_index':ctx.external_index,'reference_lookup_index':ctx.reference_lookup_index,'targets':list(ctx.targets.values()),'assigned_target_keys':assigned,'io_records':list(state['io_records'].values()),'mappings':list(state['mappings'].values()),'feedback':list(feedback),'source_resolution_budget':{'unified_rounds_remaining':source_rounds_remaining,'max_unique_requests_per_round':retrieval.MAX_REQUESTS}}


def request_body(ctx,*,role='solver',state=None,assigned=None,feedback=(),review_index=0,model='gpt-6.1-terra',reviewer_model=None,source_rounds_remaining=3,cache_mode='explicit'):
    payload=task_payload(ctx,state,assigned,feedback,role=role,source_rounds_remaining=source_rounds_remaining)
    require(cache_mode in ('explicit','auto'),'Invalid cache mode')
    effort=('high' if review_index==0 else 'medium') if role=='review' else ctx.plan['initial_solver_reasoning'] if not state or not (state['io_records'] or state['mappings']) else 'medium'
    prompt_dir=ctx.joint_prompt_dir or ctx.root/'prompts'
    common=(prompt_dir/'v50_joint_common.txt').read_text();prompt=(prompt_dir/f'v50_joint_{role}.txt').read_text()
    def block(txt,mark=False):
        o={'type':'input_text','text':txt}
        if mark and cache_mode=='explicit':o['prompt_cache_breakpoint']={'mode':'explicit'}
        return o
    fixed_keys={'model_id','model','interface_evidence','source_records','catalog_index','external_index','reference_lookup_index','targets'}
    stable={k:v for k,v in payload.items() if k in fixed_keys};dynamic={k:v for k,v in payload.items() if k not in fixed_keys}
    # Preserve the initial cache prefix across retrieval rounds. The compact
    # initial records are independently lossless; additional records can refer
    # to either initial or other additional records by alias.
    initial=set(ctx.initial_source_ids)
    stable['source_records']=source_view.compact_sources({k:v for k,v in ctx.canonical_sources.items() if ctx.source_aliases[k] in initial},ctx.source_aliases)
    dynamic['additional_source_records']={k:v for k,v in ctx.source_records.items() if k not in initial}
    body={'model':(reviewer_model or model) if role=='review' else model,'input':[{'role':'developer','content':[block(common),block('Stable private task evidence (JSON):\n'+runtime.canonical(source_view.disclose(stable)),True),block('Current role instructions:\n'+prompt)]},{'role':'user','content':[block('Current task evidence (JSON):\n'+runtime.canonical(source_view.disclose(dynamic)))]}],'text':{'format':{'type':'json_object'}},'reasoning':{'effort':effort},'store':False,'service_tier':'default'}
    if cache_mode=='explicit':body['prompt_cache_options']={'mode':'explicit','ttl':'30m'}
    return body


def main():
    import csv
    from collections import Counter
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--preflight',type=Path)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--select',action='append',default=[])
    p.add_argument('--threshold',type=int,default=50);p.add_argument('--model',default='gpt-6.1-terra')
    p.add_argument('--inventory-only',action='store_true',help='Measure requests without retaining their private payloads')
    a=p.parse_args();require(not a.out.exists() or not any(a.out.iterdir()),'Use fresh output directory')
    br=behavior.load(a.root);rr=reach.load(a.root,br);names=a.select or sorted(br['models'])
    require(len(names)==len(set(names)) and set(names)<=set(br['models']),'Unknown/duplicate model selection')
    policy=scope_policy.Policy(source_paths.policy(a.root),source_paths.prepared(a.root),source_paths.external(a.root),preflight.read(source_paths.prepared(a.root)/'source_catalog.json'))
    rows=[];a.out.mkdir(parents=True,exist_ok=True)
    for mid in names:
        c=make_context(a.root,mid,a.preflight,threshold=a.threshold,policy=policy,behavior_registry=br,reach_registry=rr);body=request_body(c,model=a.model);payload=task_payload(c)
        require(len(payload['assigned_target_keys'])==len(c.targets)==c.plan['total_targets'] and set(payload['assigned_target_keys'])==set(c.targets),'Incomplete initial joint request')
        d=a.out/mid
        if not a.inventory_only:preflight.dump(d/'initial_joint_request.private.json',body)
        size=len(runtime.canonical(body).encode())
        info={'status':'DRY_RUN_NOT_AUDITED','model_id':mid,'target_counts':c.plan['target_counts'],'total_targets':len(c.targets),'initial_reasoning':body['reasoning']['effort'],'first_review_reasoning':'high','request_utf8_bytes':size,'context_sha256':c.binding_sha256,'llm_requests':0}
        if not a.inventory_only:preflight.dump(d/'dry_run_status.json',info)
        rows.append({'model_id':mid,**c.plan['target_counts'],'total_targets':len(c.targets),'reasoning':body['reasoning']['effort'],'request_utf8_bytes':size,'model_graph_bytes':len(runtime.canonical(c.graph).encode()),'interface_evidence_bytes':len(runtime.canonical(payload['interface_evidence']).encode()),'source_records_bytes':len(runtime.canonical(payload['source_records']).encode()),'llm_requests':0})
        print(json.dumps(info,ensure_ascii=False),flush=True)
    with (a.out/'request_inventory.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    summary={'status':'ALL_REQUESTS_BUILT_NO_API','models':len(rows),'reasoning':dict(Counter(v['reasoning'] for v in rows)),'targets':sum(v['total_targets'] for v in rows),'request_bytes_min':min(v['request_utf8_bytes'] for v in rows),'request_bytes_max':max(v['request_utf8_bytes'] for v in rows),'largest_request':max(rows,key=lambda x:x['request_utf8_bytes'])['model_id'],'llm_requests':0}
    preflight.dump(a.out/'summary.json',summary);print(json.dumps(summary,ensure_ascii=False))
if __name__=='__main__':main()
