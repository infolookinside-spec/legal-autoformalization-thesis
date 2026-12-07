"""Data-only predicate utilities for explicitly verified model-contract constraints.

This module does not infer a restriction, run an LLM, read STTR or authorize a
benchmark exclusion. Callers must supply a separately established, frozen
model-domain contract. RGSA v3.8.23 does not infer cross-input exclusions.
"""
import argparse
import json
import math
import re
from pathlib import Path
import runtime

EXCLUDED = 'OUT_OF_SCOPE_MODEL_DOMAIN'

def require(ok, message):
    if not ok:
        raise ValueError(message)


def safe_text(value):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= 1800
            and not re.search(r'(?i)\b(?:RULE|NODE|INPUT):|\b(?:DMN|FEEL|benchmark|truth table|decision table|test vector|test case)\b|__GRAUS_OTHER__|(?<!\w)_[0-9a-f]{5,}|[{}<>]', value))


def scalar(v, typ):
    if v is None:
        return True
    typ = typ.split(':')[-1].lower()
    if typ == 'boolean':
        return type(v) is bool
    if typ == 'string':
        return isinstance(v, str) and v != '__GRAUS_OTHER__' and len(v) <= 2000
    if typ in ('number', 'integer', 'long', 'double', 'decimal'):
        return type(v) in (int, float) and math.isfinite(v)
    return False


def validate_predicate(p, types, depth=0):
    """Strict data-only, bounded Boolean grammar. No eval or executable expressions."""
    require(depth <= 12 and isinstance(p, dict), 'Invalid domain predicate')
    op = p.get('op')
    if op in ('all', 'any'):
        require(set(p) == {'op', 'args'} and isinstance(p['args'], list) and 1 <= len(p['args']) <= 64, 'Invalid predicate arguments')
        names = set()
        for item in p['args']:
            names.update(validate_predicate(item, types, depth+1))
        return names
    if op == 'not':
        require(set(p) == {'op', 'arg'}, 'Invalid negation')
        return validate_predicate(p['arg'], types, depth+1)
    require(op in ('eq', 'in', 'is_null', 'contains_text') and isinstance(p.get('input'), str) and p['input'] in types, 'Predicate must use an exact external input')
    name = p['input']; typ = types[name]
    if op == 'is_null':
        require(set(p) == {'op', 'input'}, 'Invalid null predicate')
    elif op == 'in':
        require(set(p) == {'op', 'input', 'values'} and isinstance(p['values'], list) and 1 <= len(p['values']) <= 64 and all(scalar(v, typ) for v in p['values']), 'Invalid typed membership')
    else:
        require(set(p) == {'op', 'input', 'value'} and scalar(p['value'], typ), 'Invalid typed predicate literal')
        if op == 'contains_text':
            require(typ.split(':')[-1].lower() == 'string' and isinstance(p['value'], str) and bool(p['value']), 'Invalid substring operand')
    return {name}


def evaluate_predicate(p,values,types):
    """Three-valued evaluation: absent input or incompatible type is unknown."""
    op=p['op']
    if op in ('all','any'):
        results=[evaluate_predicate(q,values,types) for q in p['args']]
        if op=='all':return False if False in results else None if None in results else True
        return True if True in results else None if None in results else False
    if op=='not':
        x=evaluate_predicate(p['arg'],values,types);return None if x is None else not x
    name=p['input']
    if name not in values or not scalar(values[name],types[name]):return None
    value=values[name]
    def eq(x,y):return (x is None and y is None) or (x is not None and y is not None and x==y)
    if op=='is_null':return value is None
    if op=='eq':return eq(value,p['value'])
    if op=='in':return any(eq(value,v) for v in p['values'])
    if op=='contains_text':return None if value is None else p['value'] in value
    raise ValueError('Unknown predicate operation')


def validate_contract(contract):
    types={i['name']:i['type_ref'] for i in contract['inputs']};require(len(types)==len(contract['inputs']),'Duplicate external input')
    constraints=contract.get('input_domain_constraints',[]);require(isinstance(constraints,list),'Invalid domain constraints array')
    seen=set()
    for c in constraints:
        require(isinstance(c,dict) and set(c)=={'constraint_id','inputs','description','forbidden_when','evaluation_policy'} and c['evaluation_policy']=='EXCLUDE_INADMISSIBLE' and safe_text(c['description']),'Invalid public domain constraint')
        names=validate_predicate(c['forbidden_when'],types)
        require(c['inputs']==sorted(names),'Public constraint input scope changed')
        data={k:v for k,v in c.items() if k!='constraint_id'}
        require(c['constraint_id']=='IDC-'+runtime.digest(data)[:20] and c['constraint_id'] not in seen,'Invalid/duplicate constraint identity');seen.add(c['constraint_id'])
    return types,constraints


def classify(contract,values):
    """Call before scoring; only a proven violation may be excluded."""
    types,cs=validate_contract(contract);require(isinstance(values,dict),'Scenario inputs must be an object')
    hit=[];unknown=[]
    for c in cs:
        value=evaluate_predicate(c['forbidden_when'],values,types)
        if value is True:hit.append(c['constraint_id'])
        elif value is None:unknown.append(c['constraint_id'])
    return {'evaluation_status':EXCLUDED if hit else 'DOMAIN_CHECK_UNRESOLVED' if unknown else 'IN_SCOPE',
            'violated_constraints':hit,'unresolved_constraints':unknown}


def main():
    parser=argparse.ArgumentParser(description='Annotate raw JSONL benchmark scenarios; do not remove or score any rows.')
    parser.add_argument('--contract',required=True);parser.add_argument('--scenarios',required=True);parser.add_argument('--out',required=True)
    parser.add_argument('--input-key',default='inputs',help='JSON object field containing raw external input values')
    a=parser.parse_args();contract=json.loads(Path(a.contract).read_text());validate_contract(contract)
    source=Path(a.scenarios);dest=Path(a.out);require(source.resolve()!=dest.resolve(),'Use a new annotation output, never overwrite the raw benchmark')
    counts={};dest.parent.mkdir(parents=True,exist_ok=True)
    with source.open() as inp,dest.open('x') as out:
        for line in inp:
            if not line.strip():continue
            row=json.loads(line);require('domain_evaluation' not in row,'Scenario already contains domain evaluation');require(a.input_key in row,'Missing scenario input object')
            label=classify(contract,row[a.input_key]);row['domain_evaluation']=label
            k=label['evaluation_status'];counts[k]=counts.get(k,0)+1
            out.write(json.dumps(row,ensure_ascii=False)+'\n')
    print(json.dumps({'contract_sha256':runtime.digest(contract),'scenario_count':sum(counts.values()),'counts':counts},indent=2))
    return 2 if counts.get('DOMAIN_CHECK_UNRESOLVED') else 0

if __name__=='__main__':raise SystemExit(main())
