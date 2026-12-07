#!/usr/bin/env python3
"""Private compressed predicate graph for RGSA v4.11; no API, no XML mutation."""
import argparse, sys, json, csv
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np

def AND(*xs):
    if False in xs:return False
    xs=tuple(dict.fromkeys(x for x in xs if x is not True))
    return True if not xs else xs[0] if len(xs)==1 else ('and',*xs)
def OR(*xs):
    if True in xs:return True
    xs=tuple(dict.fromkeys(x for x in xs if x is not False))
    return False if not xs else xs[0] if len(xs)==1 else ('or',*xs)
def NOT(x):return not x if isinstance(x,bool) else ('not',x)

def compress(m, reg):
    import audit_rule_reachability as a, fixed_inputs, reachability_projection as rp
    from replay_compact_grid import topological
    pkg=m.pkg; orig=pkg['audit_only']['reference_model']['index']; projected,_,receipt=fixed_inputs.project(pkg); rp.apply(pkg,projected,reg)
    ix=projected['audit_only']['reference_model']['index']; kept={n['id']:{r['id'] for r in n['rules']} for n in ix['nodes']}; fixed={i['id']:m.fixed[i['name']] for i in m.ins if i['name'] in m.fixed}; fixed.update({k:a.freeze(v['value']) for k,v in receipt['derived_decisions'].items() if k not in kept})
    variables=m.ins+m.nodes; aliases={v['id']:f'I{i+1:03}' for i,v in enumerate(m.ins)}; aliases.update({n['id']:f'N{i+1:03}' for i,n in enumerate(m.nodes)}); adapters={}; removed=[]; graph=[]; provenance={}; rawtests={}
    def predicate(pos,typ,test):
        nid=variables[pos]['id']; key=aliases[nid]
        if test==('any',):return True
        if nid in fixed:
            v=a.eval_test(test,fixed[nid],typ); assert v>=0;return bool(v)
        if nid in adapters:
            mode,data=adapters[nid]
            if mode=='identity':return predicate(*data,test)
            return OR(*(p for v,p in data if a.eval_test(test,v,typ)==1))
        if test==('any',):return True
        return ('test',key,typ,test)
    for i in topological(m.plan):
        n=m.plan[i]; raw=m.nodes[i]; nid=n['id']; assert not n['unsupported'],(m.mid,n['unsupported']); assert all(p>=0 for p,t in n['cols'])
        if nid in fixed:continue
        rows=n['rules']; direct=len(n['cols'])==1 and n['cols'][0][0]<len(m.ins); scalar=len(n['cols'])==1 and len(raw['dependencies'])==1 and raw['type'].split(':')[-1]=='boolean' and n['policy'] in ('FIRST','ANY','UNIQUE')
        kind=None
        if scalar and nid not in orig['terminal_ids']:
            pos,typ=n['cols'][0]; pairs={(r['tests'][0],r['out']) for r in rows}
            if typ=='boolean' and (len(rows)==2 or n['policy'] in ('ANY','FIRST')) and pairs=={(('eq',a.TRUE),a.TRUE),(('eq',a.FALSE),a.FALSE)}:kind='IDENTITY';adapters[nid]=('identity',(pos,typ))
            elif direct and len(rows)==1 and pairs=={(('not_in',(a.NULL,)),a.TRUE)}:kind='PRESENCE'
            elif direct and typ=='string' and {r['out'] for r in rows}=={a.TRUE,a.FALSE} and all(r['tests'][0][0] in ('eq','in','not_in','guarded_contains') for r in rows):kind='STRING_DECODER'
            if kind and kind!='IDENTITY':
                tests=[predicate(pos,typ,r['tests'][0]) for r in rows]; selected=[AND(t,NOT(OR(*tests[:j]))) if n['policy']=='FIRST' else t for j,t in enumerate(tests)]
                adapters[nid]=('preimage',[(v,OR(*(p for r,p in zip(rows,selected) if r['out']==v))) for v in (a.TRUE,a.FALSE)]+[(a.NULL,NOT(OR(*tests)))])
            if kind:
                removed.append({'node_id':nid,'kind':kind,'rule_ids':[r['id'] for r in rows]});continue
        assert nid in kept
        out=[]
        for r in rows:
            if r['id'] not in kept[nid]:continue
            p=AND(*(predicate(pos,typ,t) for (pos,typ),t in zip(n['cols'],r['tests'])))
            if p is not False:out.append({'id':r['id'],'condition':p,'output':r['out']})
        graph.append({'id':aliases[nid],'policy':n['policy'],'rules':out,'type':raw['type']})
    # Link every retained rule to original technical ancestors (conservative superset).
    byid={n['id']:n for n in m.nodes}; rev={v:k for k,v in aliases.items()}; removed_ids={x['node_id'] for x in removed}|(set(fixed)&set(byid))
    def ancestors(nid):
        found=set();todo=[d['id'] for d in byid[nid]['dependencies']]
        while todo:
            k=todo.pop()
            if k in removed_ids and k not in found:
                found.add(k);todo.extend(d['id'] for d in byid[k]['dependencies'])
        return sorted(found)
    lineage={r['id']:{'original_node_id':rev[n['id']],'technical_ancestor_node_ids':ancestors(rev[n['id']]),'technical_ancestor_rule_ids':[r0['id'] for k in ancestors(rev[n['id']]) for r0 in byid[k]['rules']]} for n in graph for r in n['rules']}
    # Full original provenance retained privately, including annotations and names
    # of removed nodes, original corpus, and original source XML hash.
    return {'model_id':m.mid,'inputs':[{'id':aliases[v['id']],'name':v['name'],'type':v['type']} for v in m.ins if v['id'] not in fixed], 'terminal':aliases[orig['terminal_ids'][0]],'nodes':graph}, {'rule_lineage':lineage,'original_index':orig,'original_legal_corpus':pkg['initial_legal_corpus'],'original_reference_conditions':pkg['audit_only'].get('reference_conditions',[]),'aliases':aliases,'removed_adapters':removed,'fixed_projection':receipt,'source_sha256':m.xml_sha}

# The production patch deliberately changes only the seven audited models.
# Other packaged graphs and their v5.0.11 results remain byte-for-byte unchanged.
PATCH_MODELS = frozenset({
    'Outcome - AnderBouwwerkBouwen', 'Outcome - Dakkapel',
    'Outcome - Erfafscheiding', 'Outcome - RecreatiefNachtverblijfBouw',
    'Outcome - TuinmeubilairBouwen', 'SR Permit - MadenVliegInsectKweken',
    'Outcome - KleinschaligGravenBovenInt',
})


def simplify_compressed(graph, private):
    """Fixed-point, conservative scalar Boolean identity and exact duplicate elimination.

    Never remove the terminal, collapse COLLECT, infer false from no-hit, or
    infer equivalence from sampled output agreement. Retain private lineage.
    Predicates/outputs are the compressor's typed tuples, not FEEL text.
    """
    import audit_rule_reachability as a
    reverse={v:k for k,v in private['aliases'].items()}
    nodes=graph['nodes']; terminal=graph['terminal']; changes=[]
    def scalar(n):
        return (n['type'].split(':')[-1]=='boolean' and n['policy'] in ('ANY','FIRST','UNIQUE')
                and all(r['output'] in (a.TRUE,a.FALSE,a.NULL) for r in n['rules']))
    def rewrite(p,old,new):
        if isinstance(p,bool):return p
        if p[0]=='test':return (p[0],new if p[1]==old else p[1],*p[2:])
        if p[0]=='not':return NOT(rewrite(p[1],old,new))
        if p[0] in ('and','or'):
            return (AND if p[0]=='and' else OR)(*(rewrite(x,old,new) for x in p[1:]))
        raise ValueError('Unsupported compressed predicate: '+repr(p))
    while True:
        known={i['id'] for i in graph['inputs'] if i['type'].split(':')[-1]=='boolean'}
        signatures={}; chosen=None
        for n in nodes:
            key=n['id']; rs=n['rules']; signature=None
            if scalar(n):
                signature=(n['type'],n['policy'],tuple((r['condition'],r['output']) for r in rs))
                # An exact total identity on the valid Boolean/null domain.
                if key!=terminal and len(rs)==2:
                    conditions=[r['condition'] for r in rs]
                    if all(isinstance(c,tuple) and len(c)==4 and c[0]=='test' and c[2]=='boolean' for c in conditions):
                        upstream=conditions[0][1]
                        if upstream in known and all(c[1]==upstream for c in conditions) and {(c[3],r['output']) for c,r in zip(conditions,rs)}=={(('eq',a.TRUE),a.TRUE),(('eq',a.FALSE),a.FALSE)}:
                            chosen=(n,upstream,'POST_BOOLEAN_IDENTITY');break
                # Exact ordered, typed, scalar table equality, with identical
                # dependencies and hit policy. Keep the earlier representative.
                if key!=terminal and signature in signatures:
                    chosen=(n,signatures[signature],'POST_EXACT_DUPLICATE');break
                signatures.setdefault(signature,key);known.add(key)
        if chosen is None:break
        n,replacement,kind=chosen;key=n['id']; original=reverse[key]
        old_rules=[r['id'] for r in n['rules']]
        receipt={'node_id':original,'kind':kind,'rule_ids':old_rules,'replacement_id':reverse[replacement]}
        private['removed_adapters'].append(receipt);changes.append(receipt)
        nodes.remove(n)
        for consumer in nodes:
            for r in consumer['rules']:
                r['condition']=rewrite(r['condition'],key,replacement)
    if changes:
        byid={n['id']:n for n in private['original_index']['nodes']}
        removed_ids={x['node_id'] for x in private['removed_adapters']}
        # Preserve fixed-node lineage already recorded, as well as newly
        # eliminated original dependency chains and representative links.
        for n in nodes:
            for r in n['rules']:
                record=private['rule_lineage'][r['id']];found=set(record['technical_ancestor_node_ids']);todo=[d['id'] for d in byid[reverse[n['id']]]['dependencies']];visited=set()
                while todo:
                    k=todo.pop()
                    if k in visited:continue
                    visited.add(k)
                    if k in removed_ids:
                        found.add(k);todo.extend(d['id'] for d in byid[k]['dependencies'])
                record['technical_ancestor_node_ids']=sorted(found)
                record['technical_ancestor_rule_ids']=[r0['id'] for k in sorted(found) for r0 in byid[k]['rules']]
        for x in changes:
            for rid in x['rule_ids']:private['rule_lineage'].pop(rid,None)
    return changes


def finalize(m,g,p,batch,post_simplify=None):
    """Verify, prune unreachable rules, simplify to a fixed point, reverify."""
    if post_simplify is None:post_simplify=m.mid in PATCH_MODELS
    v=verify(m,g,batch);assert v['mismatches']==0,(m.mid,v);removed=[]
    for n in g['nodes']:
        removed.extend(r['id'] for r in n['rules'] if not v['rule_hits'][r['id']]);n['rules']=[r for r in n['rules'] if v['rule_hits'][r['id']]]
        n['node_mapping_target']=bool(v['overlap_cases'][n['id']] and n['policy'] in ('FIRST','COLLECT'))
    v=verify(m,g,batch) if removed else v;assert not v['mismatches']
    if post_simplify:
        changes=simplify_compressed(g,p)
        if changes:v=verify(m,g,batch);assert not v['mismatches'],(m.mid,v)
        for n in g['nodes']:
            n['node_mapping_target']=bool(v['overlap_cases'][n['id']] and n['policy'] in ('FIRST','COLLECT'))
        p['post_compression_simplification']={'policy':'SCALAR_BOOLEAN_IDENTITY_AND_EXACT_DUPLICATE_FIXED_POINT_V1','changes':changes}
    p['verification']=v;p['additional_unreachable_rules']=removed
    return v

def verify(m,g,batch):
    import audit_rule_reachability as a
    book=list(dict.fromkeys([a.NULL,a.TRUE,a.FALSE,('list',())]+[v for d in m.domains for v in d]+[r['out'] for n in m.plan for r in n['rules']]+list(m.expected_outputs))); enc={v:i for i,v in enumerate(book)}; expected={v:i for i,v in enumerate(m.expected_outputs)}; luts={}; count=bad=0; first=[]; hits={r['id']:0 for n in g['nodes'] for r in n['rules']}; overlap={n['id']:0 for n in g['nodes']}
    for start in range(0,m.size,batch):
        stop=min(start+batch,m.size); q=np.arange(start,stop,dtype=np.int64); js=[None]*len(m.domains)
        for j in reversed(range(len(js))):js[j]=q%m.sizes[j];q//=m.sizes[j]
        mask=np.ones(stop-start,dtype=bool)
        for k,v in m.fixed.items():j=m.keys.index(k);mask &= js[j]==m.lookups[j][v]
        N=int(mask.sum());count+=N
        if not N:continue
        env={f'I{i+1:03}':np.array([enc[v] for v in m.domains[j]],dtype=np.int32)[js[j][mask]] for i,j in enumerate(m.input_indices)}; cache={}
        def ev(p):
            if isinstance(p,bool):return np.full(N,p,dtype=bool)
            if p in cache:return cache[p]
            op=p[0]
            if op=='test':
                _,key,typ,t=p; k=(typ,t)
                if k not in luts:luts[k]=np.array([a.eval_test(t,v,typ) for v in book],dtype=np.int8)
                z=luts[k][env[key]];assert (z>=0).all(),(m.mid,p);v=z==1
            elif op=='not':v=~ev(p[1])
            elif op=='and':v=np.logical_and.reduce([ev(x) for x in p[1:]])
            elif op=='or':v=np.logical_or.reduce([ev(x) for x in p[1:]])
            else:raise ValueError(op)
            cache[p]=v;return v
        for n in g['nodes']:
            rs=n['rules']; matches=np.array([ev(r['condition']) for r in rs],dtype=bool).reshape(len(rs),N); h=matches.sum(axis=0); overlap[n['id']]+=int((h>1).sum()); out=np.full(N,enc[a.NULL if n['policy']!='COLLECT' else ('list',())],dtype=np.int32)
            for r,ma in zip(rs,matches):hits[r['id']]+=int(ma.sum())
            if n['policy']=='COLLECT':
                patterns,inv=np.unique(matches.T,axis=0,return_inverse=True); codes=[]
                for pattern in patterns:
                    values=tuple(r['output'] for r,b in zip(rs,pattern) if b);v=values[0] if len(values)==1 else ('list',values)
                    if v not in enc:enc[v]=len(book);book.append(v);luts.clear()
                    codes.append(enc[v])
                out=np.array(codes,dtype=np.int32)[inv]
            else:
                if n['policy']=='UNIQUE':assert (h<=1).all()
                if n['policy']=='ANY':
                    assigned=np.zeros(N,dtype=bool)
                    for r,ma in zip(rs,matches):
                        assert not (ma & assigned & (out!=enc[r['output']])).any();out[ma]=enc[r['output']];assigned|=ma
                else:
                    for r,ma in reversed(list(zip(rs,matches))):out[ma]=enc[r['output']]
            env[n['id']]=out
        actual=np.array([expected.get(v,-1) for v in book])[env[g['terminal']]]; mismatch=actual!=m.grid[start:stop][mask];bad+=int(mismatch.sum());first.extend(np.arange(start,stop)[mask][mismatch][:max(0,5-len(first))].tolist())
    assert count==m.projected_size
    return {'cases':count,'mismatches':bad,'first_mismatches':first,'rule_hits':hits,'overlap_cases':overlap}

def run_one(m,reg,batch,out):
    g,p=compress(m,reg); v2=finalize(m,g,p,batch)
    (out/'graphs'/f'{m.mid}.json').write_text(json.dumps(g,ensure_ascii=False,indent=2));(out/'private'/f'{m.mid}.json').write_text(json.dumps(p,ensure_ascii=False,indent=2));return {'model':m.mid,'original_nodes':len(m.nodes),'original_rules':sum(len(n['rules']) for n in m.nodes),'compressed_nodes':len(g['nodes']),'compressed_rules':sum(len(n['rules']) for n in g['nodes']),'technical_nodes_removed':len(p['removed_adapters']),'cases':v2['cases'],'mismatches':v2['mismatches']}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--rgsa',type=Path,required=True);p.add_argument('--baseline-audit',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--workers',type=int,default=16);p.add_argument('--batch-size',type=int,default=65536);p.add_argument('--select',action='append',default=[]);x=p.parse_args();sys.path.insert(0,str(x.rgsa.resolve()));import audit_rule_reachability as a, reachability_projection as rp
    models,_,_,_=a.load_models(x.rgsa,x.baseline_audit,x.select);reg=rp.load(x.rgsa);x.out.mkdir(parents=True,exist_ok=True);assert not any(x.out.iterdir()),'Output must be empty';(x.out/'graphs').mkdir();(x.out/'private').mkdir();results=[]
    from concurrent.futures import as_completed
    with ProcessPoolExecutor(max_workers=x.workers) as pool:
        fs={pool.submit(run_one,m,reg,x.batch_size,x.out):mid for mid,m in models.items()}
        for f in as_completed(fs):
            try:r=f.result()
            except Exception as e:r={'model':fs[f],'error':repr(e)}
            results.append(r);print(json.dumps(r,ensure_ascii=False),flush=True)
    results.sort(key=lambda r:r['model']);a.csvwrite(x.out/'inventory.csv',results);(x.out/'summary.json').write_text(json.dumps(results,indent=2));return int(any('error' in r for r in results))
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Do not run with -O: verification assertions are mandatory')
    sys.exit(main())
