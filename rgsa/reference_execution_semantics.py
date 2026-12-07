"""Private diagnostics for presence checks and no-match propagation.
Actual intermediate result *sets* are read from the complete execution audit.
No per-scenario result or output distribution enters formalization or semantics.
Marginal observations are not paired input/output proof and do not establish
runtime behavior outside the original finite grid.
"""
import json
from collections import Counter
import runtime

ATTACHMENT='_reference_execution_semantics'
POLICY='REFERENCE_EXECUTION_SEMANTICS_V1'
SCOPE='ORIGINAL_VERIFIED_FINITE_GRID_BEFORE_FIXED_STTR_PROJECTION'

def check(ok,msg):
    if not ok: raise ValueError(msg)

def shape_inventory(pkg):
    ix=pkg['audit_only']['reference_model']['index'];nodes={n['id']:n for n in ix['nodes']};inputs={i['id']:i for i in ix['inputs']};by_id={**inputs,**nodes};terminal=set(ix['terminal_ids'])
    def binding(n,c):
        ids=[d['id'] for d in n['dependencies'] if d['id'] in by_id and by_id[d['id']]['name']==c['expression']]
        return ids[0] if len(ids)==1 else None
    shapes={}
    for k,n in nodes.items():
        if k in terminal or len(n['columns'])!=1 or len(n['outputs'])!=1 or n['outputs'][0].get('default') is not None:continue
        c=n['columns'][0];up=binding(n,c)
        if up is None or c.get('input_values') or n.get('aggregation'):continue
        # One matching row or mutually exclusive literal Boolean rows.
        if n.get('hit_policy') not in ('FIRST','UNIQUE','ANY','PRIORITY',None):continue
        rr=n['rules'];pattern={(tuple(r['when']),tuple(r['then'])) for r in rr}
        if up in inputs and len(rr)==1 and pattern=={(('not(null)',),('true',))}:
            shapes[k]={'decision_id':k,'decision_name':n['name'],'shape':'DIRECT_PRESENCE_CHECK','source_kind':'EXTERNAL_INPUT','source_id':up,'source_name':by_id[up]['name']}
        elif up in nodes and len(rr)==2 and pattern=={(('true',),('true',)),(('false',),('false',))}:
            shapes[k]={'decision_id':k,'decision_name':n['name'],'shape':'BOOLEAN_IDENTITY_NO_DEFAULT','source_kind':'DECISION','source_id':up,'source_name':by_id[up]['name']}
    # Only identity tables on a chain originating at a direct presence check.
    eligible={k for k,v in shapes.items() if v['shape']=='DIRECT_PRESENCE_CHECK'}
    while True:
        extra={k for k,v in shapes.items() if v['source_id'] in eligible and v['shape']=='BOOLEAN_IDENTITY_NO_DEFAULT'}-eligible
        if not extra:break
        eligible|=extra
    return {k:v for k,v in shapes.items() if k in eligible}

def observation_inventory(pkg):
    """Also capture downstream nonterminal Boolean decision result sets.
    These are needed for negative aggregation branches, not just direct identity.
    """
    shapes=shape_inventory(pkg);ix=pkg['audit_only']['reference_model']['index'];term=set(ix['terminal_ids'])
    related=set(shapes)
    while True:
        extra={n['id'] for n in ix['nodes'] if n['id'] not in term and any(d['id'] in related for d in n['dependencies'])}-related
        if not extra:break
        related|=extra
    for n in ix['nodes']:
        k=n['id']
        if k in related and k not in shapes:
            shapes[k]={'decision_id':k,'decision_name':n['name'],'shape':'PRESENCE_DEPENDENT_DECISION','source_decision_ids':[d['id'] for d in n['dependencies'] if d['id'] in related]}
    return shapes


def observed_values(row, expected):
    if not row or row.get('complete_success')!='True':return None
    statuses=json.loads(row['status_counts']);dist=json.loads(row['output_distribution'])
    if statuses!={'SUCCEEDED':expected} or sum(x['count'] for x in dist)!=expected:return None
    if not dist or len(dist)!=int(row['unique_outputs']) or any(type(x['count']) is not int or x['count']<=0 for x in dist):return None
    values=[x['value'] for x in dist]
    if any(v is not None and type(v) is not bool for v in values):return None
    if len({runtime.canonical(v) for v in values})!=len(values):return None
    return sorted(values,key=runtime.canonical)

def from_observations(pkg, observations):
    """Rebuild all rule-unreachability claims from verified structure + result sets."""
    shapes=observation_inventory(pkg);ix=pkg['audit_only']['reference_model']['index'];nodes={n['id']:n for n in ix['nodes']};by_name={n['name']:n['id'] for n in ix['nodes']}
    decisions={}
    for k,values in observations.items():
        check(k in shapes and isinstance(values,list) and values and all(v is None or type(v) is bool for v in values) and len({runtime.canonical(v) for v in values})==len(values),'Invalid execution observation')
        decisions[k]={**shapes[k],'observed_values':sorted(values,key=runtime.canonical),'no_explicit_default':all(o.get('default') is None for o in nodes[k]['outputs']),'paired_input_output_verified':False}
    blocked=[]
    for n in ix['nodes']:
        for r in n['rules']:
            reasons=[]
            for col,cond in zip(n['columns'],r['when']):
                if cond not in ('true','false','null'):continue
                dep=by_name.get(col['expression']);v=decisions.get(dep)
                if v is None or not any(d['id']==dep for d in n['dependencies']):continue
                literal={'true':True,'false':False,'null':None}[cond]
                if runtime.canonical(literal) not in {runtime.canonical(x) for x in v['observed_values']}:
                    reasons.append({'dependency_decision_id':dep,'dependency_decision_name':v['decision_name'],'required_value':literal,'observed_values':v['observed_values']})
            if reasons:blocked.append({'node_id':n['id'],'rule_id':r['id'],'classification':'UNREACHABLE_IN_VERIFIED_FINITE_GRID','reasons':reasons})
    return {'policy':POLICY,'scope':SCOPE,'evidence_origin':'EXHAUSTIVE_REFERENCE_INTERMEDIATE_INVENTORY','decision_observations':list(decisions.values()),'unreachable_rules':blocked,'limitations':'Complete marginal intermediate result sets, not paired transitions. No claim outside the original tested grid. No rule is removed and no legal obligation is inferred.'}

def compile_model(pkg,rows,expected):
    observations={}
    for k,s in observation_inventory(pkg).items():
        vals=observed_values(rows.get(s['decision_name']),expected)
        if vals is not None:observations[k]=vals
    return from_observations(pkg,observations)

def validate(pkg,evidence):
    obs={v['decision_id']:v['observed_values'] for v in evidence['decision_observations']}
    check(evidence==from_observations(pkg,obs),'Execution semantics evidence differs from structure')
    return evidence

def restrict(evidence,index):
    """Keep only extant projected targets and relevant local evidence. No new proof."""
    nodes={n['id'] for n in index['nodes']};rules={r['id'] for n in index['nodes'] for r in n.get('rules',[])}
    rr=[r for r in evidence['unreachable_rules'] if r['rule_id'] in rules]
    needed=nodes|{v['dependency_decision_id'] for r in rr for v in r['reasons']}
    return {**evidence,'decision_observations':[v for v in evidence['decision_observations'] if v['decision_id'] in needed],'unreachable_rules':rr}
