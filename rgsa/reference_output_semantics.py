"""Bounded private output-local evidence for experimental result semantics.

The terminal table and its immediate producer tables are never public evidence.
They are available only in the semantic stage after a material uncertainty or
review finding. No recursive traversal, benchmark execution, or new domain
inference. Eligibility to cite this evidence is not semantic approval.
"""
import copy
import json
import re
import runtime
import reference_input_semantics as input_semantics

FIELD = 'output_reference_semantic_hints'
ID_FIELD = 'output_reference_semantic_evidence_id'
POLICY = 'LOCAL_OUTPUT_SEMANTICS_RECONSTRUCTION_V1'
MAX_TABLES = 8
MAX_ROWS_PER_TABLE = 32
MAX_TOTAL_ROWS = 128
MAX_BYTES = 16000


def evidence_id(name):
    return 'OUTPUT_SEMANTICS_' + runtime.digest(name)[:16]


def _table(node, role):
    """Retain complete local table, but strip raw identifiers and annotations.

    Column names and row literals are private evidence. Do not copy upstream
    dependency links, other tables, XML, annotations, or execution information.
    """
    rows = node.get('rules', [])
    cols = node.get('columns', [])
    outs = node.get('outputs', [])
    if not (rows and len(rows) <= MAX_ROWS_PER_TABLE and cols and outs):
        return None
    if not all(len(r.get('when', [])) == len(cols) and len(r.get('then', [])) == len(outs) for r in rows):
        return None
    return {'table_role':role, 'decision_name':node['name'], 'type_ref':node.get('type'),
            'hit_policy':node.get('hit_policy'), 'aggregation':node.get('aggregation'),
            'columns':[{k:copy.deepcopy(c.get(k)) for k in ('expression','type','input_values')} for c in cols],
            'outputs':[{k:copy.deepcopy(o.get(k)) for k in ('output_values','default')} for o in outs],
            'rules':[{k:copy.deepcopy(r[k]) for k in ('when','then')} for r in rows]}


def profile(pkg, output):
    """Match one original terminal by exact declared name and type.

    Support complete Boolean or string literal terminal tables. Other result
    encodings remain subject to the existing external-contract gate. This is
    evidence for declared labels only: null/default semantics are not inferred.
    """
    ix = pkg.get('audit_only', {}).get('reference_model', {}).get('index', {})
    nodes = {n['id']:n for n in ix.get('nodes', [])}
    terminals = set(ix.get('terminal_ids', []))
    kind = input_semantics.typ(output.get('type_ref'))
    candidates = [n for n in nodes.values() if n['id'] in terminals and n['name']==output.get('name') and input_semantics.typ(n.get('type'))==kind]
    contract = output.get('external_contract', {})
    if len(candidates)!=1 or kind not in ('boolean','string') or contract.get('status')=='NEEDS_EXTERNAL_CONTRACT':
        return None
    node = candidates[0]
    terminal = _table(node,'TERMINAL')
    if not terminal or len(terminal['outputs'])!=1 or terminal['aggregation']:
        return None
    # The declared labels must be supported by actual terminal literals. This
    # check does not claim their reachability or interpret the decision logic.
    labels = contract.get('allowed_labels', [])
    try:
        actual = [json.loads(r['then'][0]) for r in terminal['rules']]
    except (ValueError,TypeError):
        return None
    expected_type = bool if kind=='boolean' else str
    if not labels or any(type(v) is not expected_type for v in [*labels,*actual]):
        return None
    if not set(actual)<=set(labels):
        return None
    tables=[terminal]; count=len(terminal['rules']); omitted=0
    result={'policy':POLICY,'scope':'EXPERIMENTAL_OUTPUT_MEANING_ONLY','terminal_complete':True,
            'tables':tables,'observed_result_literals':list(dict.fromkeys(actual)),
            'producer_tables_omitted':0,'maximum_dependency_depth':1,
            'benchmark_evidence_included':False,'null_meaning_established':False,
            'reference_exposure':'PRIVATE_OUTPUT_LOCAL_DECISION_TABLES'}
    if len(runtime.canonical(result).encode('utf-8'))>MAX_BYTES:
        return None
    # Only direct requiredDecision producers; never recurse, never include a
    # different terminal or expand based on the producer's dependency list.
    seen={node['id']}
    for dep in node.get('dependencies', []):
        ident=dep.get('id')
        if dep.get('kind')!='requiredDecision' or ident in seen:
            continue
        seen.add(ident)
        table=_table(nodes[ident],'DIRECT_PRODUCER') if ident in nodes and ident not in terminals else None
        if not table or len(tables)>=MAX_TABLES or count+len(table['rules'])>MAX_TOTAL_ROWS:
            omitted+=1; continue
        tables.append(table)
        if len(runtime.canonical(result).encode('utf-8'))>MAX_BYTES:
            tables.pop(); omitted+=1; continue
        count+=len(table['rules'])
    result['producer_tables_omitted']=omitted
    # Even the final omission count is covered by the byte limit.
    while len(runtime.canonical(result).encode('utf-8'))>MAX_BYTES and len(tables)>1:
        tables.pop(); result['producer_tables_omitted']+=1
    return result if len(runtime.canonical(result).encode('utf-8'))<=MAX_BYTES else None


def eligible(hint, base, category=None):
    """Structural citation gate, never a decision about substantive meaning."""
    if not hint or hint.get('policy')!=POLICY or hint.get('scope')!='EXPERIMENTAL_OUTPUT_MEANING_ONLY' or not hint.get('terminal_complete'):
        return False
    tables=hint.get('tables', [])
    if not tables or tables[0].get('table_role')!='TERMINAL' or tables[0].get('decision_name')!=base.get('name'):
        return False
    if len(tables)>MAX_TABLES or sum(len(t['rules']) for t in tables)>MAX_TOTAL_ROWS or len(runtime.canonical(hint).encode('utf-8'))>MAX_BYTES:
        return False
    # Boolean and string equality must not conflate values of different types.
    observed=hint.get('observed_result_literals', [])
    labels=base.get('external_contract', {}).get('allowed_labels', [])
    def contains(values, value):
        return any(type(v) is type(value) and v==value for v in values)
    if category is None:
        # A standalone variable definition must not extrapolate an unobserved
        # declared outcome. Existing law may still support missing meanings.
        return bool(labels) and all(contains(observed,v) for v in labels)
    return contains(labels,category) and contains(observed,category)


def safe_public_text(text):
    """Structural leakage guard; independent review still checks prose meaning."""
    return not re.search(r'(?i)OUTPUT_SEMANTICS_|INPUT_SEMANTICS_|\b(?:RULE|NODE|INPUT):|\b(?:DMN|FEEL|terminal table|direct producer|hit policy|output when|returns? true when|returns? false when|all inputs|alle invoerwaarden|truth table|decision table|waarheidstabel|beslistabel|beslisregel|referentiemodel|reference model|benchmark|test vector|test scenario)\b|\bif\b[^.\n]{0,300}\bthen\b|\b(?:true|false)\s*(?:=|=>|<-|->)|\b(?:[RNIrni]\d{3,}|[LK]\d{4,})\b|(?<!\w)_[0-9a-f]{5,}',text)
