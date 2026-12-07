"""Deterministic RGSA-only restriction and elimination of proven constants.

The original verified package and XML are never modified. The implementation is
intentionally conservative: only exact dependency-bound columns, Boolean literal
unary tests, and conservative literal single-output decision tables are evaluated.
No test-domain or executed-reference data are consulted.
"""
import copy
import json
import re
from sttr_metadata_extractor import extract, parse, kids, child

POLICY = 'FIXED_INPUT_PROJECTION_V2_CONSTANT_ELIGIBILITY'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def walk(tree):
    yield tree
    for child in tree.get('children', []):
        yield from walk(child)


def declaration(i):
    declarations = []
    for r in i['rules']:
        for tree in r.get('metadata', {}).get('children', []):
            if tree.get('tag') not in ('vasteWaarde', 'vasteWaardeVoorbehoud'):
                continue
            constants = [x for x in walk(tree) if x.get('tag') == 'vasteWaarde']
            require(len(constants) == 1, 'Ambiguous fixed STTR declaration: '+i['name'])
            fields = constants[0].get('children', [])
            vals = [x.get('text') for x in fields if x.get('tag') == 'waarde']
            types = [x.get('text') for x in fields if x.get('tag') == 'gegevensType']
            require(len(vals) == len(types) == 1 and vals[0] in ('true','false') and types[0] == 'boolean' and i['type_ref'].split(':')[-1] == 'boolean', 'Unsupported fixed STTR type/value: '+i['name'])
            declarations.append({'rule_id':r['rule_id'], 'kind':tree['tag'], 'value':vals[0]=='true', 'type':'boolean'})
    if not declarations:
        return None
    require(not i.get('issues'), 'Unresolved STTR references for fixed input: '+i['name'])
    require(len({x['value'] for x in declarations}) == 1, 'Conflicting fixed values: '+i['name'])
    require({x['rule_id'] for x in declarations} == {x['rule_id'] for x in i['rules']}, 'Mixed fixed and non-fixed STTR rules: '+i['name'])
    return {'input_id':i['input_id'], 'name':i['name'], 'type_ref':i['type_ref'], 'value':declarations[0]['value'], 'declarations':declarations}


def inventory(inputs):
    return {i['input_id']:d for i in inputs if (d:=declaration(i)) is not None}


def literal(value):
    return 'true' if value else 'false'


def unary(test, value):
    """True/False are proven matches/mismatches; None = unsupported/unknown."""
    if not isinstance(test,str): return None
    t=test.strip()
    if t=='-': return True
    if t in ('true','false'): return t==literal(value)
    return None


def value_of_node(node, column_values):
    """Infer only fully determined Boolean UNIQUE/ANY/FIRST tables.

    Never assume exhaustiveness, ignore unsupported tests or resolve ambiguous
    hits. COLLECT and other policies are not constant-evaluated.
    """
    if not column_values or len(column_values)!=len(node['columns']): return None
    if node['type'].split(':')[-1]!='boolean' or len(node['outputs'])!=1 or node['aggregation'] or node['hit_policy'] not in ('UNIQUE','ANY','FIRST'): return None
    if node['outputs'][0].get('output_values') or any(c.get('input_values') for c in node['columns']): return None
    matches=[]
    for row in node['rules']:
        tests=[unary(t,column_values[j]) for j,t in enumerate(row['when'])]
        if False in tests: continue
        if None in tests: return None
        if len(row['then'])!=1 or row['then'][0] not in ('true','false'): return None
        matches.append((row['id'],row['then'][0]=='true'))
        if node['hit_policy']=='FIRST': break
    if not matches or (node['hit_policy']=='UNIQUE' and len(matches)!=1) or len({v for _,v in matches})!=1: return None
    return {'value':matches[0][1],'matching_rule_ids':[rid for rid,_ in matches],'hit_policy':node['hit_policy']}


def prove_constant(node, column_values, *, terminal=False):
    """Sound, deliberately incomplete literal-table constant proof.

    Unknown column tests remain possible matches. Only wildcard tests on an
    unknown column are definitely true. Never infer totality from equal row
    outputs. FIRST may stop at a definite hit, ANY needs a definite hit and
    agreement of all possible hits, UNIQUE needs exactly one possible hit.
    For terminal COLLECT, all matching rows must be determined and ordering
    must be immaterial (one hit or identical literals). No aggregation, output
    constraints or nonliteral values are evaluated.
    """
    typ=node['type'].split(':')[-1]
    policy=node['hit_policy']
    if typ not in ('boolean','string') or (typ!='boolean' and not terminal):return None
    if len(node['outputs'])!=1 or node['aggregation'] or node['outputs'][0].get('output_values') or any(c.get('input_values') for c in node['columns']):return None
    if policy not in ('UNIQUE','ANY','FIRST') and not (terminal and policy=='COLLECT'):return None
    possible=[];definite=[]
    for row in node['rules']:
        if len(row['when'])!=len(node['columns']):return None
        tests=[unary(t,column_values[j]) if j in column_values else True if isinstance(t,str) and t.strip()=='-' else None for j,t in enumerate(row['when'])]
        if False in tests:continue
        # Unsupported unary tests may error. Only recognized literal tests
        # can participate in a constant proof, even under a wildcard.
        if any(t is None and (not isinstance(row['when'][j],str) or row['when'][j].strip() not in ('true','false') or node['columns'][j].get('type','boolean').split(':')[-1]!='boolean') for j,t in enumerate(tests)):return None
        if len(row['then'])!=1:return None
        try:value=json.loads(row['then'][0])
        except (ValueError,TypeError):return None
        if type(value) is not (bool if typ=='boolean' else str):return None
        if typ=='string' and (not re.fullmatch(r'[\w .-]{1,100}',value) or row['then'][0]!='"'+value+'"'):return None
        possible.append((row['id'],value))
        if all(t is True for t in tests):
            definite.append(row['id'])
            if policy=='FIRST':break
    if not definite:return None
    if policy=='UNIQUE' and len(possible)!=1:return None
    if policy=='COLLECT' and len(definite)!=len(possible):return None
    if len({v for _,v in possible})!=1:return None
    value=possible[0][1]
    if policy=='COLLECT':value=[v for _,v in possible]
    return {'value':value,'matching_rule_ids':[rid for rid,_ in possible],
            'definite_rule_ids':definite,'hit_policy':policy,
            'proof_kind':'LITERAL_TABLE_WITH_GUARANTEED_MATCH'}


def project(pkg, raw=None):
    """Return (Mapping package, semantic package, private proof receipt).

    Semantic package preserves original free-input and output vocabulary, but
    excludes all fixed input metadata. Its original index stays private and is
    used solely by the existing vocabulary extraction functions.
    """
    original=pkg['audit_only']['reference_model']['index']
    inputs=pkg['interface_source_metadata']['inputs']
    fixed=inventory(inputs)
    if raw is not None:
        original_metadata=extract(pkg['provenance']['source_file'],raw)
        require(original_metadata is not None and inventory(original_metadata['inputs'])==fixed,'Fixed-input declarations differ from original DMN XML')
        # Confirm actual FEEL variable names before evaluating dependencies.
        for d in kids(parse(raw),'decision'):
            v=child(d,'variable')
            require(v is not None and v.get('name')==d.get('name'),'Decision variable/name mismatch: '+str(d.get('id')))
    by_id={i['id']:i for i in original['inputs']+original['nodes']}
    for i,d in fixed.items():
        require(i in by_id and by_id[i]['name']==d['name'] and by_id[i]['type']==d['type_ref'],'Fixed input differs from verified DMN index: '+d['name'])
        meta=next(v for v in inputs if v['input_id']==i)
        require(meta['variable_name']==d['name'],'Fixed input variable/name mismatch: '+d['name'])
        require(sum(x['name']==d['name'] for x in original['inputs'])==1,'Ambiguous fixed input name: '+d['name'])
        require(meta.get('declared_domain') is None,'Explicit domain needs consistency validation: '+d['name'])
    # No fixed input can be removed unless every executable use is understood.
    # Current Graus models use exact input-expression names; other use is rejected
    # rather than silently deleting a needed external variable.
    fixed_names={d['name']:i for i,d in fixed.items()}
    require(len(fixed_names)==len(fixed),'Duplicate fixed input names')
    def contains_name(expr,name):
        return isinstance(expr,str) and bool(re.search(r'(?<![\w])'+re.escape(name)+r'(?![\w])',expr))
    def binding(n,c):
        matches=[d['id'] for d in n['dependencies'] if by_id[d['id']]['name']==c['expression']]
        return matches[0] if len(matches)==1 else None
    direct={}
    for n in original['nodes']:
        used=set()
        for j,c in enumerate(n['columns']):
            name=c['expression']; fid=fixed_names.get(name)
            if fid is not None:
                require(binding(n,c)==fid and c['type'].split(':')[-1]=='boolean' and not c.get('input_values'),'Unsupported fixed input binding: '+str(name))
                direct[(n['id'],j)]=fid;used.add(fid)
            else:
                require(not any(contains_name(name,k) for k in fixed_names),'Unsupported compound fixed-input expression: '+str(name))
        declared={d['id'] for d in n['dependencies'] if d['id'] in fixed}
        require(used==declared,'Fixed dependency without exact column binding: '+n['name'])
        # Reject embedded fixed variable references in unary tests, output entries,
        # or defaults unless they are literal strings (not variable references).
        for expr in [v for row in n['rules'] for v in row['when']+row['then']]+[o.get('default') for o in n['outputs']]:
            if isinstance(expr,str):
                unquoted=re.sub(r'"(?:[^"\\]|\\.)*"','',expr)
                require(not any(contains_name(unquoted,k) for k in fixed_names),'Unsupported fixed variable in rule expression: '+str(expr))
    known={k:v['value'] for k,v in fixed.items()};derived={}
    terminals=set(original['terminal_ids'])
    def known_columns(n):
        return {j:known[b] for j,c in enumerate(n['columns']) if (b:=binding(n,c)) in known and type(known[b]) is bool and c['type'].split(':')[-1]=='boolean' and not c.get('input_values')}
    def exact_columns(n):
        # Do not evaluate complex FEEL expressions or dependencies with ambiguous
        # names/types, even if a wildcard happens to ignore their values.
        bindings=[binding(n,c) for c in n['columns']]
        return None not in bindings and all(c['type'].split(':')[-1]==by_id[b]['type'].split(':')[-1] for c,b in zip(n['columns'],bindings)) and set(bindings)=={d['id'] for d in n['dependencies']}
    def infer(n,terminal=False):
        if not exact_columns(n):return None
        cols=known_columns(n);proof=prove_constant(n,cols,terminal=terminal)
        if proof is not None:
            return {**proof,'column_values':[{'column_id':n['columns'][j]['id'],'dependency_id':binding(n,n['columns'][j]),'value':v} for j,v in cols.items()]}
        return None
    # Monotone fixed point. Only scalar Boolean intermediate decisions are
    # propagated; terminal string/COLLECT output proof is separate.
    while True:
        added=False
        for n in original['nodes']:
            if n['id'] in known or n['id'] in terminals:continue
            proof=infer(n)
            if proof is not None and type(proof['value']) is bool:
                known[n['id']]=proof['value'];derived[n['id']]=proof;added=True
        if not added:break
    constant_output=None
    if len(terminals)==1:
        terminal=by_id[next(iter(terminals))];proof=infer(terminal,terminal=True)
        if proof is not None:
            constant_output={'node_id':terminal['id'],'name':terminal['name'],'type_ref':terminal['type'],**proof}

    # Only eliminate constant nodes whose executable references can all be
    # substituted safely. Retain any unsupported/ambiguous reference instead
    # of creating a dangling dependency or changing a compound expression.
    removable=set(derived);retained={}
    for nid in derived:
        name=by_id[nid]['name'];reason=None
        if sum(x['name']==name for x in by_id.values())!=1:reason='AMBIGUOUS_DECISION_NAME'
        for n in original['nodes']:
            bound={j for j,c in enumerate(n['columns']) if binding(n,c)==nid and c['type'].split(':')[-1]=='boolean' and not c.get('input_values')}
            declared=any(d['id']==nid for d in n['dependencies'])
            if declared!=bool(bound):reason='UNSUPPORTED_DEPENDENCY_BINDING'
            if any(contains_name(c['expression'],name) and binding(n,c) is None for c in n['columns']):reason='UNSUPPORTED_COMPOUND_EXPRESSION'
            for expr in [v for row in n['rules'] for v in row['when']+row['then']]+[o.get('default') for o in n['outputs']]:
                if isinstance(expr,str) and contains_name(re.sub(r'"(?:[^"\\]|\\.)*"','',expr),name):reason='UNSUPPORTED_RULE_EXPRESSION'
        if reason:removable.remove(nid);retained[nid]=reason

    mapping=copy.deepcopy(pkg);semantic=copy.deepcopy(pkg)
    for p in (mapping,semantic):
        p['interface_source_metadata']['inputs']=[i for i in p['interface_source_metadata']['inputs'] if i['input_id'] not in fixed]
    ix=mapping['audit_only']['reference_model']['index'];ix['inputs']=[i for i in ix['inputs'] if i['id'] not in fixed]
    excluded=[];removed_cols=[];removed_nodes=[]
    # Compact factual context of substituted decisions on surviving consumers.
    # Names may identify legal scope predicates, but are never normative evidence
    # or independent Mapping targets. Original STTR caveats remain private.
    def context(n):
        seen=set();todo=[d['id'] for d in n['dependencies'] if d['id'] in removable]
        while todo:
            k=todo.pop()
            if k in seen:continue
            seen.add(k);todo.extend(d['id'] for d in by_id[k]['dependencies'] if d['id'] in removable)
        return [{'condition':by_id[k]['name'],'value':derived[k]['value']} for k in sorted(seen)]
    kept_nodes=[]
    for n,on in zip(ix['nodes'],original['nodes']):
        cols=known_columns(on);kept=[]
        for row in n['rules']:
            failed=[{'column_id':on['columns'][j]['id'],'dependency_id':binding(on,on['columns'][j]),'value':v,'unary_test':row['when'][j]} for j,v in cols.items() if unary(row['when'][j],v) is False]
            if failed:excluded.append({'node_id':n['id'],'rule_id':row['id'],'status':'OUT_OF_DOMAIN','proof':failed})
            else:kept.append(row)
        if n['id'] in removable:
            removed_nodes.append({'node_id':n['id'],'name':n['name'],'status':'CONSTANT_DECISION',
                                  'value':derived[n['id']]['value'],'removed_surviving_rule_ids':[row['id'] for row in kept],
                                  'proof':derived[n['id']]})
            continue
        n['rules']=kept;drop=set()
        for j,c in enumerate(n['columns']):
            dep=binding(on,c)
            if dep not in fixed and dep not in removable:continue
            require(j in cols,'Cannot substitute unresolved constant column')
            value=cols[j]
            if all(unary(row['when'][j],value) is True for row in kept):
                drop.add(j);action='REMOVE_ALWAYS_MATCHING_COLUMN'
            else:
                c['expression']=literal(value);action='SUBSTITUTE_LITERAL_UNSUPPORTED_TEST_RETAINED'
            removed_cols.append({'node_id':n['id'],'column_id':c['id'],'dependency_id':dep,'value':value,'action':action})
        n['columns']=[c for j,c in enumerate(n['columns']) if j not in drop]
        for row in kept:row['when']=[v for j,v in enumerate(row['when']) if j not in drop]
        n['dependencies']=[d for d in n['dependencies'] if d['id'] not in fixed and d['id'] not in removable]
        if n['id'] in derived:n['fixed_domain_output']=literal(derived[n['id']]['value'])
        if drop or any(binding(on,c) in (set(fixed)|removable) for c in on['columns']):n['fixed_input_conditions_resolved']=True
        facts=context(on)
        if facts:n['substituted_decision_context']=facts
        kept_nodes.append(n)
    ix['nodes']=kept_nodes
    receipt={'policy':POLICY,'model_id':pkg['model_id'],'reference_sha256':pkg['audit_only']['reference_model']['sha256'],
             'fixed_inputs':list(fixed.values()),'derived_decisions':derived,'excluded_rules':excluded,
             'removed_constant_nodes':removed_nodes,'retained_constant_nodes':retained,'fixed_columns':removed_cols,
             'model_eligibility':'CONSTANT_OUTPUT' if constant_output is not None else 'NOT_PROVEN_CONSTANT',
             'constant_output':constant_output,
             'counts':{'original_inputs':len(original['inputs']),'free_inputs':len(ix['inputs']),
                       'original_rules':sum(len(n['rules']) for n in original['nodes']),
                       'retained_rules':sum(len(n['rules']) for n in ix['nodes']),
                       'original_nodes':len(original['nodes']),'nodes':len(ix['nodes']),
                       'removed_constant_nodes':len(removed_nodes),
                       'removed_constant_rules':sum(len(n['removed_surviving_rule_ids']) for n in removed_nodes)}}
    require(receipt['counts']['original_rules']-receipt['counts']['retained_rules']==len(excluded)+receipt['counts']['removed_constant_rules'],'Projection rule accounting mismatch')
    require(receipt['counts']['original_nodes']-receipt['counts']['nodes']==len(removed_nodes),'Projection node accounting mismatch')
    remaining_ids={i['id'] for i in ix['inputs']+ix['nodes']}
    require(terminals<=remaining_ids and all(d['id'] in remaining_ids for n in ix['nodes'] for d in n['dependencies']),'Projection has dangling dependency')
    return mapping,semantic,receipt


def inject_fixed_inputs(free_inputs, receipt):
    """Private reference-runner adapter; not a benchmark generator."""
    out=dict(free_inputs)
    for i in receipt['fixed_inputs']:
        name=i['name'];value=i['value']
        require(name not in out or (type(out[name]) is bool and out[name]==value),'Conflicting fixed input: '+name)
        out[name]=value
    return out
