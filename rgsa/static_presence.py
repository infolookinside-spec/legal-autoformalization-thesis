"""Conservative proof of non-null value independence on the verified compressed graph.

All external values are consumed by unary predicates; graph node results are
constant literals selected by hit policies. Therefore if every predicate reading
an external input is invariant across all non-null values of its declared type,
substituting any such value preserves every intermediate result (induction in
topological order) and the terminal result. This proof is about the compressed
representation, not an extrapolation of original-DMN equivalence beyond the
independently verified finite grid. Presence sensitivity itself comes from a
witness in the existing exhaustive grid. Missing is not equated with null.
"""
from __future__ import annotations
import argparse, collections, copy, json, math
from pathlib import Path
import runtime

POLICY = 'STATIC_COMPRESSED_GRAPH_PRESENCE_V1'
EVIDENCE = 'STATIC_COMPRESSED_GRAPH_ANALYSIS'
VALUE_SCOPE = 'COMPRESSED_GRAPH_ALL_VALID_NON_NULL_VALUES_OF_DECLARED_TYPE_WITH_FIXED_STTR_INPUTS'
TYPES = {'string','boolean','number','date'}
POLICIES = {'ANY','FIRST','UNIQUE','COLLECT'}


def require(ok, message):
    if not ok: raise ValueError(message)


def literal(x):
    if not isinstance(x,list) or not x: return False
    if x == ['null']: return True
    if len(x)!=2:return False
    tag,value=x
    return ((tag=='bool' and type(value) is bool) or
            (tag=='str' and type(value) is str) or
            (tag=='num' and type(value) in (int,float) and math.isfinite(value)))


def contains_expr(x):
    if not isinstance(x,list) or not x:return False
    if x[0]=='contains':return len(x)==2 and type(x[1]) is str
    if x[0]=='not':return len(x)==2 and contains_expr(x[1])
    if x[0] in ('and','or'):return len(x)>=3 and all(contains_expr(y) for y in x[1:])
    return False


def test_kind(t,typ):
    require(isinstance(t,list) and bool(t),'Malformed unary test')
    if t==['any']:return 'IGNORED'
    if t==['eq',['null']] or t==['not_in',[['null']]]:return 'PRESENCE'
    if len(t)==2 and t[0]=='eq' and literal(t[1]):return 'VALUE'
    if len(t)==2 and t[0] in ('in','not_in') and isinstance(t[1],list) and t[1] and all(literal(x) for x in t[1]):
        if t[0]=='in' and typ=='string' and t[1]==[['null']]:return 'PRESENCE'
        return 'VALUE'
    if len(t)==2 and t[0]=='guarded_contains' and typ=='string' and contains_expr(t[1]):return 'VALUE'
    raise ValueError('Unsupported unary test')


def analyze(graph):
    """Return a private proof inventory. Any unknown graph construct fails closed.

    This is deliberately sufficient, not complete: value-dependent tests that
    might cancel downstream do not earn a proof. No inference from names.
    """
    result={'policy':POLICY,'model_id':graph.get('model_id'), 'graph_sha256':runtime.digest(graph),'proof_scope':VALUE_SCOPE,'inputs':{}}
    try:
        require(set(graph)=={'model_id','inputs','terminal','nodes'} and isinstance(graph.get('model_id'),str) and isinstance(graph.get('inputs'),list) and isinstance(graph.get('nodes'),list),'Unsupported graph envelope')
        known={}; uses={}; names=set()
        for i in graph['inputs']:
            require(set(i)=={'id','name','type'} and all(isinstance(i[k],str) for k in i),'Invalid input shape')
            require(i['id'] not in known and i['name'] not in names,'Duplicate input')
            typ=i['type'].split(':')[-1];require(typ in TYPES,'Unsupported input type')
            known[i['id']]=typ;uses[i['id']]=[];names.add(i['name'])
        rules=set();nodes=set()
        def visit(c,node_id,rule_id,path=()):
            if type(c) is bool:return
            require(isinstance(c,list) and bool(c),'Invalid condition')
            op=c[0]
            if op=='test':
                require(len(c)==4 and isinstance(c[1],str) and c[1] in known and c[2] in TYPES,'Unknown or forward predicate dependency')
                key,typ=c[1:3]
                require(typ==known[key],'Predicate type differs from declared type')
                kind=test_kind(c[3],typ)
                if key in uses:uses[key].append({'node_id':node_id,'rule_id':rule_id,'condition_path':list(path),'test':c[3],'kind':kind})
                return
            require((op=='not' and len(c)==2) or (op in ('and','or') and len(c)>=3),'Unsupported condition')
            for k,sub in enumerate(c[1:],1):visit(sub,node_id,rule_id,(*path,k))
        for n in graph['nodes']:
            require(set(n)=={'id','policy','rules','type','node_mapping_target'} and isinstance(n['id'],str) and n['id'] not in known,'Unsupported or duplicate node shape')
            typ=n['type'].split(':')[-1];require(typ in TYPES and n['policy'] in POLICIES and isinstance(n['rules'],list),'Unsupported decision semantics')
            for r in n['rules']:
                require(set(r)=={'id','condition','output'} and isinstance(r['id'],str) and r['id'] not in rules,'Unsupported or duplicate rule')
                require(literal(r['output']),'Nonliteral rule output')
                visit(r['condition'],n['id'],r['id']);rules.add(r['id'])
            known[n['id']]=typ;nodes.add(n['id'])
        require(graph.get('terminal') in nodes,'Unknown terminal')
        for i in graph['inputs']:
            u=uses[i['id']]; kinds={x['kind'] for x in u}
            independent='VALUE' not in kinds
            result['inputs'][i['name']]={'input_id':i['id'],'type_ref':i['type'],'value_independence_proven':independent,'presence_test_seen':'PRESENCE' in kinds,'uses':u,
                'reason':'ALL_USES_NULL_ONLY_OR_IGNORED' if independent else 'VALUE_DEPENDENT_PREDICATE_EXISTS'}
        result['status']='ANALYZED'
    except (ValueError,TypeError,KeyError,IndexError,AttributeError) as e:
        result.update(status='UNSUPPORTED_GRAPH',reason=str(e),inputs={})
    return result


def combine(graph, profiles):
    """Use static proof only for value independence; never infer sensitivity to
    absence or change the original grid's scope. Contradictions block processing.
    """
    receipt=analyze(graph);out=copy.deepcopy(profiles)
    if receipt['status']!='ANALYZED':return out,receipt
    require(set(out)==set(receipt['inputs']),'Static/finite-grid input inventory differs')
    for name,p in out.items():
        r=receipt['inputs'][name];r['finite_grid_profile']=copy.deepcopy(p)
        if r['value_independence_proven']:
            require(p['value_sensitive'] is not True and p['boolean_polarity_sensitive'] is not True,
                    f'Static presence proof conflicts with reference execution: {graph["model_id"]}: {name}')
            # Missing input semantics are deliberately outside the static proof.
            if p['presence_sensitive'] is True and p['missing_vs_null_sensitive'] is not True:
                require(r['presence_test_seen'],f'Presence witness without any presence test: {name}')
                p.update(classification='PRESENCE_ONLY_STATICALLY_PROVEN',value_sensitive=False,
                         value_independence_evidence=EVIDENCE,value_independence_scope=VALUE_SCOPE)
            else:
                # Independently useful even when there is no presence witness.
                p.update(value_sensitive=False,value_independence_evidence=EVIDENCE,value_independence_scope=VALUE_SCOPE)
        r['combined_profile']=copy.deepcopy(p)
    return out,receipt


def audit(root):
    """No API, no original XML, no grid re-execution. Bind preflight receipts."""
    import reference_input_behavior as behavior
    import v50_preflight as preflight
    root=Path(root);reg=behavior.load(root); pp=root/'verification_v50_preflight'; summary=preflight.read(pp/'summary.json')
    paths={p.stem:p for p in (root/'compression_v5/graphs').glob('*.json')}
    require(set(paths)==set(reg['models'])==set(summary['model_receipts']),'Model inventory differs')
    counts=collections.Counter();classes=collections.Counter();models={};upgrades=[]
    for mid,path in sorted(paths.items()):
        manifest=preflight.read(pp/'private'/f'{mid}.json');digest=manifest.pop('receipt_sha256')
        require(runtime.digest(manifest)==digest==summary['model_receipts'][mid] and manifest['verification_mode']=='RECOMPUTED' and manifest['graph_sha256']==preflight.sha(path),'Unbound compressed graph: '+mid)
        profiles={k:v['projected_profile'] for k,v in reg['models'][mid]['inputs'].items() if v['projected_profile'] is not None}
        combined,r=combine(preflight.read(path),profiles);models[mid]=r;counts['models']+=1;counts['inputs']+=len(profiles);counts['unsupported_models']+=r['status']!='ANALYZED'
        for name,p in combined.items():
            behavior.validate_profile(p);classes[p['classification']]+=1
            if p['classification']=='PRESENCE_ONLY_STATICALLY_PROVEN':counts['presence_only_proven']+=1
            if profiles[name]['value_sensitive'] is None and p['value_sensitive'] is False:
                counts['new_value_independence_proofs']+=1;upgrades.append({'model_id':mid,'input_name':name,'before':profiles[name],'after':p})
    return {'policy':POLICY,'counts':dict(counts),'classes':dict(classes),'upgrades':upgrades,'models':models}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parent);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    r=audit(a.root);a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in r.items() if k not in ('models','upgrades')},indent=2))

if __name__=='__main__':main()
