#!/usr/bin/env python3
"""Exact finite-grid audit. One gzip pass; independent NumPy model workers. Python 3.9+."""
import argparse, csv, gzip, hashlib, json, math, os, sys, time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
import numpy as np

MISSING=object()
def canon(x): return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def val(x): return 'M' if x is MISSING else 'V'+canon(x)
def expected_val(x): return 'M' if x=={'$missing':True} else val(x)
def decode(x): return {'$missing':True} if x=='M' else json.loads(x[1:])
def ptr(x,p):
    for k in p.split('/')[1:]:
        if not isinstance(x,dict): return MISSING
        x=x.get(k.replace('~1','/').replace('~0','~'),MISSING)
    return x
def dump(p,x):
    tmp=p.with_suffix(p.suffix+'.tmp'); tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(tmp,p)
def read(p): return json.loads(p.read_text(encoding='utf-8'))
def csvwrite(p,rs):
    fields=list(dict.fromkeys(k for r in rs for k in r)) or ['model_id']
    with p.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rs)
def signature(a):
    s=a.file.stat(); return dict(path=str(a.file.resolve()),size=s.st_size,mtime_ns=s.st_mtime_ns,domains=hashlib.sha256(a.expected_domains.read_bytes()).hexdigest(),outputs=hashlib.sha256(a.output_map.read_bytes()).hexdigest(),intermediate=a.intermediate,version=3)
def ingest(a,domains,om,sig):
    root=a.out/'grid'; root.mkdir(parents=True,exist_ok=True); marker=root/'manifest.json'
    if marker.exists():
        m=read(marker)
        if m['signature']!=sig: raise RuntimeError('Checkpoint configuration mismatch; use new --out directory')
        for z in m['models']:
            if (root/(z['key']+'.i32')).stat().st_size!=4*z['size']: raise RuntimeError('Incomplete grid file')
        print('Reusing completed ingestion checkpoint',flush=True); return m
    # Incomplete ingestion is rebuilt, never appended to.
    zs={}; arrays={}; lookup={}; start=time.monotonic(); total=0; unknown=Counter()
    for i,(m,d) in enumerate(sorted(domains.items())):
        keys=list(d); vs=[[expected_val(x) for x in d[k]] for k in keys]; shape=[len(v) for v in vs]
        if any(not v or len(set(v))!=len(v) for v in vs): raise ValueError(f'Invalid domain: {m}')
        size=math.prod(shape); key=f'm{i:03d}'; arr=np.memmap(root/(key+'.i32'),dtype=np.int32,mode='w+',shape=(size,)); arr[:]=-1
        arrays[m]=arr; lookup[m]=[{v:j for j,v in enumerate(xs)} for xs in vs]
        zs[m]=dict(model_id=m,key=key,keys=keys,values=vs,shape=shape,size=size,rows=0,valid_rows=0,error_rows=0,out_of_domain_rows=0,duplicates=0,conflicts=0,outputs=[],distribution={},intermediate={})
    maps={m:{} for m in zs}; inter={m:{} for m in zs}
    opener=gzip.open if str(a.file).endswith('.gz') else open
    with opener(a.file,'rb') as f:
        for line in f:
            if not line.strip(): continue
            total+=1
            try: r=json.loads(line); m=r['model']
            except Exception as e: raise ValueError(f'Invalid row {total}: {e}') from e
            if m not in zs: unknown[m]+=1; continue
            z=zs[m]; z['rows']+=1; x=r.get('inputs'); ref=r.get('reference',{}); y=ptr(r,om[m]); st=ptr(r,om[m][:-6]+'/status')
            if ref.get('status')!='OK' or ref.get('has_errors') is True or st!='SUCCEEDED' or y is MISSING or not isinstance(x,dict): z['error_rows']+=1; continue
            idx=0
            if x.keys()-set(z['keys']): z['out_of_domain_rows']+=1; continue
            for k,ds,l in zip(z['keys'],z['shape'],lookup[m]):
                j=l.get(val(x.get(k,MISSING)))
                if j is None: idx=-1; break
                idx=idx*ds+j
            if idx<0: z['out_of_domain_rows']+=1; continue
            yy=val(y); code=maps[m].get(yy)
            if code is None: code=len(maps[m]); maps[m][yy]=code; z['outputs'].append(yy)
            z['valid_rows']+=1; z['distribution'][yy]=z['distribution'].get(yy,0)+1
            prev=int(arrays[m][idx]);
            if prev!=-1:
                z['duplicates']+=1
                if prev!=code: z['conflicts']+=1; arrays[m][idx]=-2
            else: arrays[m][idx]=code
            if a.intermediate:
                for name,rec in ref.get('decisions',{}).items():
                    if not isinstance(rec,dict): continue
                    t=inter[m].setdefault(name,{'statuses':Counter(),'values':Counter()}); t['statuses'][str(rec.get('status'))]+=1
                    if rec.get('status')=='SUCCEEDED' and 'value' in rec: t['values'][val(rec['value'])]+=1
            if total%100000==0: print(f'Ingest {total:,} rows | {total/max(time.monotonic()-start,.001):,.0f} rows/s',flush=True)
    for m,z in zs.items():
        arrays[m].flush(); z['intermediate']=inter[m]
    manifest=dict(signature=sig,total_rows=total,unknown_models=dict(unknown),models=list(zs.values())); dump(marker,manifest); return manifest

def analyze(job):
    root,z,phase=job; root=Path(root); dest=root/(z['key']+'_'+phase+'.json')
    if dest.exists(): return read(dest)
    arr=np.memmap(root/(z['key']+'.i32'),dtype=np.int32,mode='r',shape=tuple(z['shape']) or (1,)); good=arr>=0; covered=int(np.count_nonzero(good)); complete=covered==z['size'] and not any(z[k] for k in ('error_rows','out_of_domain_rows','conflicts'))
    nout=len(z['outputs']); label='CONFLICTING_OUTPUTS' if z['conflicts'] else 'NO_VALID_OUTPUT' if not nout else 'VARIABLE' if nout>1 else 'CONSTANT_IN_EXPECTED_DOMAIN' if complete else 'CONSTANT_IN_OBSERVED_ROWS'
    m=z['model_id']; model=dict(model_id=m,rows=z['rows'],valid_rows=z['valid_rows'],error_or_missing_rows=z['error_rows'],out_of_domain_rows=z['out_of_domain_rows'],duplicates=z['duplicates'],conflicting_rows=z['conflicts'],unique_outputs=nout,distinct_input_vectors=covered,expected_cartesian_size=z['size'],expected_domain_verified=complete,classification=label)
    result=dict(model=model,inputs=[],distribution=[dict(model_id=m,output_json=canon(decode(y)),count=c) for y,c in z['distribution'].items()],intermediate=[])
    if phase=='A':
        for name,t in z['intermediate'].items():
            result['intermediate'].append(dict(model_id=m,decision=name,unique_outputs=len(t['values']),status_counts=canon(t['statuses']),output_distribution=canon([{'value':decode(v),'count':c} for v,c in t['values'].items()]),constant_in_valid_rows=len(t['values'])==1,complete_success=complete and t['statuses'].get('SUCCEEDED',0)==z['rows']))
    if phase=='B':
        for axis,(k,vs) in enumerate(zip(z['keys'],z['values'])):
            # Compare slices along one axis; all other coordinates are identical.
            a=np.moveaxis(arr,axis,0); contexts=math.prod(a.shape[1:]); maskshape=a.shape[1:]; anycomp=np.zeros(maskshape,bool); anychange=np.zeros(maskshape,bool); pc=np.zeros(maskshape,bool); pv=np.zeros(maskshape,bool); ac=np.zeros(maskshape,bool); av=np.zeros(maskshape,bool); bc=np.zeros(maskshape,bool); bv=np.zeros(maskshape,bool); mv=np.zeros(maskshape,bool)
            for i in range(len(vs)):
                for j in range(i+1,len(vs)):
                    comp=(a[i]>=0)&(a[j]>=0); diff=comp&(a[i]!=a[j]); anycomp|=comp; anychange|=diff
                    absent_i=vs[i] in ('M','Vnull'); absent_j=vs[j] in ('M','Vnull')
                    if not absent_i and not absent_j: pc|=comp; pv|=diff
                    elif absent_i!=absent_j: ac|=comp; av|=diff
                    else: mv|=diff
                    if {vs[i],vs[j]}=={'Vtrue','Vfalse'}: bc|=comp; bv|=diff
            count=lambda a:int(np.count_nonzero(a))
            c,change,pcomp,pchange,acomp,achange,bcomp,bchange,mchange=map(count,(anycomp,anychange,pc,pv,ac,av,bc,bv,mv))
            observed=[v for i,v in enumerate(vs) if np.any(a[i]>=0)]
            if z['conflicts'] or not covered: cls='INSUFFICIENT_OR_CONFLICTING'
            elif len(vs)==1 and complete: cls='FIXED_IN_EXPECTED_DOMAIN'
            elif pchange: cls='VALUE_SENSITIVE'
            elif achange and pcomp and complete and not mchange: cls='PRESENCE_ONLY_IN_EXPECTED_DOMAIN'
            elif achange: cls='PRESENCE_SENSITIVE_VALUE_EFFECT_UNRESOLVED'
            elif mchange: cls='MISSING_VS_NULL_SENSITIVE'
            elif c and complete: cls='IRRELEVANT_IN_EXPECTED_DOMAIN'
            else: cls='INSUFFICIENT_COVERAGE'
            result['inputs'].append(dict(model_id=m,input_id=k,observed_values_json=canon([decode(v) for v in observed]),expected_values_json=canon([decode(v) for v in vs]),contexts=contexts,comparable_contexts=c,changed_contexts=change,present_value_comparisons=pcomp,present_value_changes=pchange,presence_comparisons=acomp,presence_changes=achange,boolean_comparisons=bcomp,boolean_polarity_changes=bchange,missing_vs_null_changes=mchange,conditional_influence=bool(change and change<c),expected_domain_verified=complete,classification=cls))
    dump(dest,result); return result

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('file',type=Path); p.add_argument('--output-map',type=Path,default=Path('reference_output_map.json')); p.add_argument('--expected-domains',type=Path,default=Path('reference_expected_domains.json')); p.add_argument('--out',type=Path,default=Path('reference_behavior_audit_v3')); p.add_argument('--workers',type=int,default=16); p.add_argument('--phase',choices=['A','B','all'],default='all'); p.add_argument('--intermediate',action='store_true',help='Also inventory intermediate decision values during initial ingest (use same flag on resume)'); a=p.parse_args()
    if a.workers<1: p.error('workers must be positive')
    domains=read(a.expected_domains); om=read(a.output_map)
    if set(domains)!=set(om): p.error('Output map and expected domains have different model sets')
    a.out.mkdir(parents=True,exist_ok=True); manifest=ingest(a,domains,om,signature(a)); root=a.out/'grid'; phases=['A','B'] if a.phase=='all' else [a.phase]
    for phase in phases:
        results=[]; models=sorted(manifest['models'],key=lambda z:-z['size']); print(f'Phase {phase}: {len(models)} models, {a.workers} workers',flush=True)
        with ProcessPoolExecutor(max_workers=a.workers) as pool:
            fs=[pool.submit(analyze,(str(root),z,phase)) for z in models]
            for i,f in enumerate(as_completed(fs),1):
                r=f.result(); results.append(r); print(f'{phase} {i}/{len(models)}: {r["model"]["model_id"]} {r["model"]["classification"]}',flush=True)
        results.sort(key=lambda r:r['model']['model_id']); ms=[r['model'] for r in results]; ins=[x for r in results for x in r['inputs']]
        csvwrite(a.out/'model_output_inventory.csv',ms); csvwrite(a.out/'output_distribution.csv',[x for r in results for x in r['distribution']]); dump(a.out/'constant_output_models.json',[x for x in ms if x['classification'].startswith('CONSTANT')]);
        if phase=='A' and a.intermediate: csvwrite(a.out/'intermediate_decision_inventory.csv',[x for r in results for x in r['intermediate']])
        if phase=='B':
            csvwrite(a.out/'input_influence_inventory.csv',ins); dump(a.out/'presence_only_inputs.json',[x for x in ins if x['classification'].startswith('PRESENCE_ONLY')]); dump(a.out/'irrelevant_inputs.json',[x for x in ins if x['classification'].startswith('IRRELEVANT')]);
        dump(a.out/('audit_summary_'+phase+'.json'),dict(total_rows=manifest['total_rows'],expected_rows=sum(z['size'] for z in models),models=len(ms),observed_models=sum(x['rows']>0 for x in ms),unknown_models=manifest['unknown_models'],model_classes=Counter(x['classification'] for x in ms),input_classes=Counter(x['classification'] for x in ins),verified_models=sum(x['expected_domain_verified'] for x in ms),note='Only declared finite domains are audited; out-of-domain rows are counted separately. Intermediate inventory is descriptive, not an influence audit.'))
    print(f'Reports: {a.out}',flush=True)
if __name__=='__main__': main()
