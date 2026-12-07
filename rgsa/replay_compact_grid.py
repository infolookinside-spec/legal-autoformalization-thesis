#!/usr/bin/env python3
"""Independent compact-grid reconstruction, using source DMN + finite domains.
Checks every reconstructed terminal output against the stored golden array and
all intermediate distributions against the original execution audit. Unlike
raw-row audit, does not independently check per-row intermediate values.
"""
from __future__ import annotations
import argparse, json, os, sys, time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor,as_completed
from pathlib import Path
import numpy as np
import audit_rule_reachability as a

POLICY='COMPACT_GRID_RULE_REPLAY_V1'
EMPTY=('list',())

def topological(plan):
    by_pos={n['position']:i for i,n in enumerate(plan)}
    waiting=set(range(len(plan)));done=set();order=[]
    while waiting:
        ready=[i for i in sorted(waiting) if all(pos not in by_pos or by_pos[pos] in done for pos,_ in plan[i]['cols'])]
        a.require(ready,'Cycle or unresolved table dependency')
        for i in ready:order.append(i);done.add(i);waiting.remove(i)
    return order

def replay_model(m,batch_size):
    # codebook for typed literals and finite-grid representatives
    book=[];lookup={}
    def enc(v):
        if v not in lookup:lookup[v]=len(book);book.append(v)
        return lookup[v]
    for v in (a.MISSING,a.NULL,a.TRUE,a.FALSE,EMPTY):enc(v)
    domain_codes=[np.array([enc(v) for v in d],dtype=np.int32) for d in m.domains]
    for n in m.plan:
        for r in n['rules']:enc(r['out'])
    for v in m.expected_outputs:enc(v)
    order=topological(m.plan);rule_stats=[np.zeros((len(n['rules']),4,2),dtype=np.int64) for n in m.plan]
    node_stats=[np.zeros((6,2),dtype=np.int64) for n in m.plan];dist=[Counter() for n in m.plan]
    final_mismatches=np.zeros(2,dtype=np.int64);first_bad=[];projected_total=0;bad_nodes=[]
    terminal_pos=len(m.ins)+m.terminal_index;expected_map={v:i for i,v in enumerate(m.expected_outputs)}
    for start in range(0,m.size,batch_size):
        stop=min(start+batch_size,m.size);N=stop-start;indices=np.arange(start,stop,dtype=np.int64);q=indices.copy()
        js=[None]*len(m.domains)
        for j in reversed(range(len(js))):js[j]=q%m.sizes[j];q//=m.sizes[j]
        projected=np.ones(N,dtype=bool)
        for k,v in m.fixed.items():j=m.keys.index(k);projected &= js[j]==m.lookups[j][v]
        S=np.array([N,int(projected.sum())],dtype=np.int64);projected_total+=int(S[1]);count=lambda v:a._scoped_count(v,projected)
        matrix=np.full((N,len(m.ins)+len(m.nodes)),lookup[a.MISSING],dtype=np.int32)
        for i,j in enumerate(m.input_indices):matrix[:,i]=domain_codes[j][js[j]]
        lut_cache={};allfalse=np.zeros(N,dtype=bool)
        for i in order:
            n=m.plan[i];nr=len(n['rules']);matches=np.zeros((nr,N),dtype=bool);unknown=np.zeros((nr,N),dtype=bool);cache={}
            for k,r in enumerate(n['rules']):
                miss=np.zeros(N,dtype=bool);uncertain=np.zeros(N,dtype=bool)
                for (pos,typ),t in zip(n['cols'],r['tests']):
                    if pos<0:uncertain[:]=True;continue
                    ck=(pos,typ,t)
                    if ck not in cache:
                        key=(typ,t)
                        if key not in lut_cache:lut_cache[key]=np.array([a.eval_test(t,v,typ) for v in book],dtype=np.int8)
                        cache[ck]=lut_cache[key][matrix[:,pos]]
                    v=cache[ck];miss|=v==0;uncertain|=v<0
                unknown[k]=~miss & uncertain;matches[k]=~miss & ~uncertain
            unknown_rows=unknown.any(axis=0)
            if n['unsupported']:unknown_rows[:]=True
            known=~unknown_rows;hits=matches.sum(axis=0,dtype=np.int32);has=hits>0;first=np.argmax(matches,axis=0) if nr else np.zeros(N,dtype=np.int32)
            invalid=np.zeros(N,dtype=bool);selected=matches
            outcodes=np.array([lookup[r['out']] for r in n['rules']],dtype=np.int32)
            if n['policy']=='FIRST':selected=matches & (np.arange(nr)[:,None]==first[None,:])
            elif n['policy']=='UNIQUE':invalid=hits>1
            elif n['policy']=='ANY' and nr:
                for v in set(outcodes):
                    mask=outcodes==v
                    invalid|=has & mask[first] & (matches[~mask].any(axis=0) if (~mask).any() else allfalse)
            invalid &= known;valid=known & ~invalid
            result=np.full(N,lookup[a.NULL] if n['policy']!='COLLECT' else lookup[EMPTY],dtype=np.int32)
            if nr:result[has]=outcodes[first[has]]
            if n['policy']=='COLLECT' and not n['unsupported']:
                multi=hits>1
                if multi.any():
                    # No multi-output collections were present in prior audit;
                    # still support all hits and preserve their multiplicity.
                    patterns,inv=np.unique(matches[:,multi].T,axis=0,return_inverse=True)
                    v=np.array([enc(('list',tuple(r['out'] for r,yes in zip(n['rules'],pattern) if yes))) for pattern in patterns],dtype=np.int32)
                    result[multi]=v[inv];lut_cache.clear()
            result[~valid]=lookup[a.MISSING];matrix[:,n['position']]=result
            for k in range(nr):
                rule_stats[i][k,0]+=count(matches[k]);rule_stats[i][k,1]+=count(selected[k]&valid)
                rule_stats[i][k,2]+=count(unknown[k] | (np.ones(N,dtype=bool) if n['unsupported'] else allfalse));rule_stats[i][k,3]+=count(~valid)
            node_stats[i]+=np.stack([S,count(unknown_rows),count(invalid),np.zeros(2,dtype=np.int64),count(valid),count(valid & ~has)])
            dist[i].update({book[k]:int(c) for k,c in enumerate(np.bincount(result,minlength=len(book))) if c})
        actual=np.array([expected_map.get(v,-1) for v in book],dtype=np.int32)[matrix[:,terminal_pos]]
        mismatch=actual!=m.grid[start:stop];final_mismatches+=count(mismatch)
        if mismatch.any() and len(first_bad)<5:first_bad.extend((indices[mismatch][:5-len(first_bad)]).tolist())
    a.require(projected_total==m.projected_size,m.mid+': projected size mismatch')
    for i,n in enumerate(m.plan):
        obs=m.intermediate[n['name']];expected=Counter({a.freeze(x['value']):x['count'] for x in json.loads(obs['output_distribution'])})
        a.require(obs['complete_success']=='True' and json.loads(obs['status_counts'])=={'SUCCEEDED':m.size},m.mid+': incomplete baseline decision')
        if dist[i]!=expected:bad_nodes.append(n['id'])
    unsupported_nodes=[n['id'] for i,n in enumerate(m.plan) if node_stats[i][4,0]!=m.size]
    eligible=not final_mismatches.any() and not bad_nodes and not unsupported_nodes
    rr=[];nn=[]
    for i,n in enumerate(m.plan):
        row={'node_id':n['id'],'name':n['name'],'hit_policy':n['policy'],'unsupported':n['unsupported'],'original_distribution_matches_drools':n['id'] not in bad_nodes}
        for j,scope in enumerate(('original','projected')):
            row[scope]=dict(zip(('evaluated','unknown','invalid_hit_policy','output_mismatch','verified','no_hit'),map(int,node_stats[i][:,j])))
            # "verified" in this replay means computable under the supported
            # FEEL subset, not an independent paired intermediate check.
            row[scope]['output_mismatch']=None
        nn.append(row)
        for k,r in enumerate(n['rules']):
            row={'node_id':n['id'],'rule_id':r['id'],'hit_policy':n['policy']}
            for j,scope in enumerate(('original','projected')):
                matched,selected,unknown,selection_unknown=map(int,rule_stats[i][k,:,j]);total=m.size if j==0 else m.projected_size
                if not eligible or unknown or selection_unknown:cls='UNKNOWN'
                elif matched==0:cls='UNREACHABLE'
                elif selected==0 and n['policy']=='FIRST':cls='SHADOWED'
                elif selected>0:cls='REACHABLE'
                else:cls='UNKNOWN'
                row[scope]={'evaluated':total,'matched':matched,'selected':selected,'unknown_predicate':unknown,'unknown_selection':selection_unknown,'classification':cls}
            rr.append(row)
    return {'model_id':m.mid,'source_sha256':m.xml_sha,'package_signature':m.signature,'reference_index_sha256':m.index_sha,'golden_grid_sha256':m.refrec['grid_sha256'],'fixed_inputs':m.refrec['fixed_inputs'],'original_cases':m.size,'projected_cases':m.projected_size,'coverage':'COMPLETE_ORIGINAL_AND_FIXED_PROJECTED_GRIDS','final_outputs_verified_against_baseline':not final_mismatches.any(),'intermediate_distributions_verified_against_baseline':not bad_nodes,'paired_intermediate_verification':False,'original_final_mismatches':int(final_mismatches[0]),'projected_final_mismatches':int(final_mismatches[1]),'first_final_mismatch_indices':first_bad,'intermediate_distribution_mismatch_node_ids':bad_nodes,'unsupported_or_invalid_node_ids':unsupported_nodes,'reconstruction_verified':bool(eligible),'nodes':nn,'rules':rr}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--rgsa',type=Path,required=True);p.add_argument('--baseline-audit',type=Path,required=True);p.add_argument('--out',type=Path,default=Path('compact_rule_replay'));p.add_argument('--workers',type=int,default=4);p.add_argument('--batch-size',type=int,default=65536);p.add_argument('--select',action='append',default=[]);args=p.parse_args()
    a.require(args.workers>0 and args.batch_size>0,'Invalid worker/batch settings');root=args.rgsa.resolve()
    models,registry,regsha,_=a.load_models(root,args.baseline_audit,args.select);info=a.preflight(models,registry);print(json.dumps(info,indent=2),flush=True)
    args.out.mkdir(parents=True,exist_ok=True);a.require(not any(args.out.iterdir()),'Output must be empty');a.write(args.out/'preflight.json',info)
    start=time.monotonic();results={}
    def save(mid,x):
        results[mid]=x;print(f'{len(results):2}/{len(models)} {mid} | {x["original_cases"]:,} cases | final mismatch={x["original_final_mismatches"]} | intermediate mismatch={len(x["intermediate_distribution_mismatch_node_ids"])} | verified={x["reconstruction_verified"]}',flush=True)
    # Model contains only arrays, dictionaries, and counters (no unpicklable handles).
    if args.workers==1:
        for mid,m in models.items():save(mid,replay_model(m,args.batch_size))
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futs={pool.submit(replay_model,m,args.batch_size):mid for mid,m in sorted(models.items(),key=lambda x:-x[1].size)}
            for f in as_completed(futs):save(futs[f],f.result())
    results=dict(sorted(results.items()));preview=a.preview_projection(root,models,results)
    rules=[{'model_id':mid,**{k:v for k,v in r.items() if k not in ('original','projected')},**{scope+'_'+k:v for scope in ('original','projected') for k,v in r[scope].items()}} for mid,m in results.items() for r in m['rules']]
    nodes=[{'model_id':mid,**{k:v for k,v in n.items() if k not in ('original','projected')},**{scope+'_'+k:v for scope in ('original','projected') for k,v in n[scope].items()}} for mid,m in results.items() for n in m['nodes']]
    summary={**info,'policy':POLICY,'completed_models':len(results),'reconstruction_verified_models':sum(m['reconstruction_verified'] for m in results.values()),'original_final_output_mismatches':sum(m['original_final_mismatches'] for m in results.values()),'projected_final_output_mismatches':sum(m['projected_final_mismatches'] for m in results.values()),'intermediate_distribution_mismatch_nodes':sum(len(m['intermediate_distribution_mismatch_node_ids']) for m in results.values()),'unsupported_or_invalid_nodes':sum(len(m['unsupported_or_invalid_node_ids']) for m in results.values()),'original_classes':dict(Counter(r['original_classification'] for r in rules)),'projected_classes':dict(Counter(r['projected_classification'] for r in rules)),'additional_unreachable_rules_after_fixed_projection':sum(x['additional_unreachable_rules'] for x in preview),'additional_shadowed_rules_not_excluded':sum(x['additional_shadowed_rules_not_excluded'] for x in preview),'mapping_targets_before':sum(x['mapping_targets_before'] for x in preview),'mapping_targets_after_rule_only_exclusion':sum(x['mapping_targets_after_rule_only_exclusion'] for x in preview),'new_empty_nodes':sum(len(x['new_empty_node_ids']) for x in preview),'elapsed_seconds':round(time.monotonic()-start,2)}
    report={'policy':POLICY,'scope':'FINITE_TEST_GRID_WITH_FIXED_STTR_PROJECTION','method':'DETERMINISTIC_DMN_RECONSTRUCTION_FROM_COMPACT_GOLDEN_GRID','complete_all_models':info['all_models_selected'],'baseline_archive_sha256':registry['archive_sha256'],'input_behavior_registry_file_sha256':regsha,'audit_implementation_sha256':a.sha(Path(__file__).read_bytes()),'unary_and_raw_audit_implementation_sha256':a.sha(Path(a.__file__).read_bytes()),'summary':summary,'models':results,'projection_preview':preview,'limitations':['No claim outside the finite tested representatives.','Matched and selected rules are reconstructed, not direct Drools rule-event traces.','Every final output and every intermediate marginal distribution is compared to the prior Drools audit; intermediate values are not compared scenario-by-scenario.','For a model with any unsupported/invalid table or any output/distribution discrepancy, all rule classifications remain UNKNOWN.','SHADOWED is reported but not proposed for exclusion.','Private audit evidence only.']}
    a.csvwrite(args.out/'rules.csv',rules);a.csvwrite(args.out/'nodes.csv',nodes);a.csvwrite(args.out/'projection_preview.csv',preview);a.write(args.out/'summary.json',summary);a.write(args.out/'rule_reachability_reconstruction.private.json',report)
    print(json.dumps(summary,indent=2),flush=True)

if __name__=='__main__':main()
