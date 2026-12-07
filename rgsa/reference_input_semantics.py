"""Bounded private hints for reconstructing undocumented experimental input meaning.

This is NOT a source of law, STTR admissibility, frontend encoding, or final
reference outputs. Private input-local decision tables supplement label hints
only during semantic repair/review. No terminal table, execution result, or
benchmark evidence is included. The public contract contains only independently
reviewed external meaning, never these tables.
"""
import json
import re
import runtime

FIELD = 'reference_semantic_hints'
ID_FIELD = 'reference_semantic_evidence_id'
POLICY = 'LOCAL_INPUT_SEMANTICS_RECONSTRUCTION_V2'
MAX_TABLES = 8
MAX_ROWS_PER_TABLE = 32
MAX_TOTAL_ROWS = 128
MAX_TABLE_BYTES = 16000
MAX_IDENTITY_HOPS = 8


def evidence_id(name):
    return 'INPUT_SEMANTICS_' + runtime.digest(name)[:16]


def typ(value):
    return str(value).split(':')[-1].lower()


def concept_label(label):
    # Graus often appends the activity name, a legal address, and a decision role.
    # The label is an unverified hint, not an assertion of statutory equivalence.
    label = label.split(' - ', 1)[0].replace(' _', ' ').replace('_ ', ' ')
    label = re.split(r'\s+(?:Op|Bal|Bbl|Bkl|Ow|Abm|Or)\s+(?:\d+\s+)?Artikel\s+', label, maxsplit=1, flags=re.I)[0]
    label = re.sub(r'\s+', ' ', label).strip(' _-')
    if not label or len(label) > 240 or not re.search(r'[a-zA-Z]{3}', label):
        return None
    if re.search(r'(?i)\b(?:RULE|NODE):|__GRAUS_OTHER__|[{}<>]|(?<!\w)_[0-9a-f]{5,}', label):
        return None
    return label


def normative_label(label):
    return bool(re.search(r'(?i)\b(?:niet van toepassing|toepassingsbereik|toestemmingsvrij|vergunningplicht\w*|meldplicht\w*|informatieplicht\w*|neem contact op|indieningsvereisten|permit required|authorization|outcome)\b', label))


def literal_test(test):
    """Recognize a narrow, exact unary literal/complement grammar, not general FEEL."""
    if not isinstance(test, str):
        return None
    string = r'("(?:[^"\\]|\\.)*")'
    cases = [
        (r'\s*' + string + r'\s*', 'EXACT_LITERAL', True),
        (r'\s*not\s*\(\s*' + string + r'\s*\)\s*', 'EXACT_LITERAL', False),
        (r'\s*if\s*\?\s*=\s*null\s*then\s*false\s*else\s*contains\s*\(\s*\?\s*,\s*' + string + r'\s*\)\s*', 'SUBSTRING_LITERAL', True),
        (r'\s*if\s*\?\s*=\s*null\s*then\s*false\s*else\s*not\s*\(\s*contains\s*\(\s*\?\s*,\s*' + string + r'\s*\)\s*\)\s*', 'SUBSTRING_LITERAL', False),
    ]
    for pat, kind, positive in cases:
        m = re.fullmatch(pat, test)
        if m:
            try:
                value = json.loads(m.group(1))
            except ValueError:
                return None
            if isinstance(value, str) and value and len(value) <= 200 and value != '__GRAUS_OTHER__':
                return kind, value, positive
    return None


def unary_boolean_pairs(n, source_id, source_name, source_kind):
    """Only exact complementary Boolean tables; no claim about null/no-hit."""
    deps, cols, outputs, rows = (n.get(k, []) for k in ('dependencies','columns','outputs','rules'))
    if not (len(deps) == 1 and deps[0].get('id') == source_id
            and deps[0].get('kind') == source_kind and len(cols) == 1
            and cols[0].get('expression') == source_name and typ(cols[0].get('type')) == 'boolean'
            and not cols[0].get('input_values') and typ(n.get('type')) == 'boolean'
            and len(outputs) == 1 and outputs[0].get('default') in (None, '')
            and not outputs[0].get('output_values') and not n.get('aggregation')
            and n.get('hit_policy') in ('UNIQUE','ANY','FIRST') and len(rows) == 2
            and all(len(r.get('when', [])) == len(r.get('then', [])) == 1 for r in rows)):
        return None
    pairs = {r['when'][0].strip(): r['then'][0].strip() for r in rows}
    return pairs if set(pairs) == {'true','false'} and set(pairs.values()) == {'true','false'} else None


def local_tables(ix, ident, name):
    """Bounded forward slice from a single input, on the *original* DMN index.

    Include complete direct nonterminal tables and the first substantive
    nonterminal consumer on each pure identity path. Do not follow substantive
    decisions any further. Retain the column expressions and exact row order,
    including false/no-hit possibilities omitted by evaluation projection.
    Omit whole tables, never partial rows, when the budget is reached.
    """
    terminals = set(ix.get('terminal_ids', []))
    by_source = {}
    for n in ix.get('nodes', []):
        for d in n.get('dependencies', []):
            by_source.setdefault(d['id'], []).append(n)
    queue = [(ident, name, 'requiredInput', 0)]
    seen_edges, seen_tables, tables, omissions = set(), set(), {}, set()
    total_rows = 0
    while queue:
        source, label, dep_kind, hops = queue.pop(0)
        for n in sorted(by_source.get(source, []), key=lambda x:x['id']):
            nid = n['id']; edge = (source, nid)
            if edge in seen_edges:
                continue
            seen_edges.add(edge)
            if nid in terminals:
                omissions.add((nid,'TERMINAL_EXCLUDED'))
                continue
            if hops > MAX_IDENTITY_HOPS:
                omissions.add((nid,'HOP_LIMIT'))
                continue
            if nid not in seen_tables:
                seen_tables.add(nid)
                rows=n.get('rules',[])
                if not rows or len(rows)>MAX_ROWS_PER_TABLE or len(tables)>=MAX_TABLES or total_rows+len(rows)>MAX_TOTAL_ROWS:
                    omissions.add((nid,'TABLE_BUDGET'))
                    continue
                table = {'node_id':nid,'node_name':n['name'],'type':n.get('type'),
                         'hit_policy':n.get('hit_policy'),'aggregation':n.get('aggregation'),
                         'dependencies':n.get('dependencies',[]),
                         'columns':n.get('columns',[]),'outputs':n.get('outputs',[]),
                         'rules':[{k:r[k] for k in ('id','when','then')} for r in rows],
                         'input_path_edges':[]}
                table['input_path_edges'].append({'source_id':source,'identity_hops':hops})
                if len(runtime.canonical([*tables.values(),table]).encode('utf-8'))>MAX_TABLE_BYTES:
                    omissions.add((nid,'BYTE_LIMIT'))
                    continue
                tables[nid]=table;total_rows+=len(rows)
            elif nid in tables:
                edge_rec={'source_id':source,'identity_hops':hops}
                if edge_rec not in tables[nid]['input_path_edges']:
                    # Even additional edges are covered by the byte limit.
                    tables[nid]['input_path_edges'].append(edge_rec)
                    if len(runtime.canonical(list(tables.values())).encode('utf-8'))>MAX_TABLE_BYTES:
                        tables[nid]['input_path_edges'].pop();omissions.add((nid,'BYTE_LIMIT'))
            else:
                continue
            pairs=unary_boolean_pairs(n,source,label,dep_kind)
            if pairs == {'true':'true','false':'false'}:
                tables[nid]['boolean_identity_on_non_null_boolean_domain']=True
                queue.append((nid,n['name'],'requiredDecision',hops+1))
    # Keep a hard size bound even after adding derived flags and paths.
    while tables and len(runtime.canonical(list(tables.values())).encode('utf-8'))>MAX_TABLE_BYTES:
        nid=next(reversed(tables));tables.pop(nid);omissions.add((nid,'BYTE_LIMIT'))
    # Remove any downstream table whose only included path lost its predecessor.
    reachable={ident}
    for _ in range(MAX_IDENTITY_HOPS+2):
        reachable.update(nid for nid,t in tables.items() if any(e['source_id'] in reachable for e in t['input_path_edges']))
    for nid in list(tables):
        if nid not in reachable:
            tables.pop(nid);omissions.add((nid,'PATH_OMITTED'))
        else:
            tables[nid]['input_path_edges']=[e for e in tables[nid]['input_path_edges'] if e['source_id'] in reachable]
    return {'scope':'ORIGINAL_NONTERMINAL_DIRECT_AND_IDENTITY_FRONTIER_TABLES',
            'tables':list(tables.values()),
            'omissions':{reason:sum(r==reason for _,r in omissions) for reason in sorted({r for _,r in omissions})},
            'terminal_tables_excluded':True,'benchmark_evidence_included':False}


def profile(pkg, item):
    """Private input-specific evidence; standalone support is a candidate only.

    Multiple descriptive predicates can support the same Boolean polarity when
    all direct uses are exact complementary unary tables with consistent
    polarity. Their substantive labels still require independent interpretation.
    """
    ix = pkg.get('audit_only', {}).get('reference_model', {}).get('index', {})
    name, kind = item['name'], typ(item['type_ref'])
    ident = item.get('input_id')
    matches = [i for i in ix.get('inputs', []) if i['id'] == ident and i['name'] == name and typ(i['type']) == kind]
    if len(matches) != 1 or sum(i['name'] == name for i in ix.get('inputs', [])) != 1:
        return None
    local = local_tables(ix, ident, name)
    if not local['tables']:
        return None
    included = {t['node_id'] for t in local['tables']}
    hints, omitted = [], 0
    for n in ix.get('nodes', []):
        deps = n.get('dependencies', [])
        if not any(d.get('id') == ident for d in deps):
            continue
        label = concept_label(n.get('name', ''))
        cols, outputs, rows = n.get('columns', []), n.get('outputs', []), n.get('rules', [])
        if n['id'] not in included or not label:
            omitted += 1
            continue
        if kind == 'boolean':
            pairs=unary_boolean_pairs(n,ident,name,'requiredInput')
            if pairs is None:
                omitted += 1
                continue
            hints.append({'kind':'BOOLEAN_PREDICATE_LABEL','label':label,
                          'affirmative_value':pairs['true']=='true',
                          'label_role':'NORMATIVE_CONTEXT_ONLY' if normative_label(label) else 'DESCRIPTIVE_PREDICATE_HINT'})
            continue
        exact = (kind == 'string' and len(deps) == 1 and deps[0].get('kind') == 'requiredInput'
                 and len(cols) == 1 and cols[0].get('expression') == name and typ(cols[0].get('type')) == kind
                 and not cols[0].get('input_values') and typ(n.get('type')) == 'boolean'
                 and len(outputs) == 1 and outputs[0].get('default') in (None, '')
                 and not outputs[0].get('output_values') and not n.get('aggregation')
                 and n.get('hit_policy') in ('UNIQUE','ANY','FIRST')
                 and len(rows) == 2 and all(len(r.get('when', [])) == len(r.get('then', [])) == 1 for r in rows))
        if not exact:
            omitted += 1
            continue
        pairs = {r['when'][0].strip(): r['then'][0].strip() for r in rows}
        p = [(literal_test(k), v) for k, v in pairs.items()]
        if len(p) == 2 and all(x is not None for x, _ in p) and p[0][0][:2] == p[1][0][:2] and {x[2] for x, _ in p} == {True, False} and all(v == ('true' if x[2] else 'false') for x, v in p):
            hints.append({'kind': 'LITERAL_PREDICATE_LABEL', 'literal_kind': p[0][0][0], 'literal': p[0][0][1],
                          'label': label, 'label_role': 'NORMATIVE_CONTEXT_ONLY' if normative_label(label) else 'DESCRIPTIVE_PREDICATE_HINT'})
        else:
            omitted += 1
    unique = {runtime.canonical(h): h for h in hints}
    hints = [unique[k] for k in sorted(unique)]
    standalone = bool(kind == 'boolean' and not omitted and hints
                      and len({h['affirmative_value'] for h in hints}) == 1
                      and any(h['label_role'] == 'DESCRIPTIVE_PREDICATE_HINT' for h in hints))
    return {'policy': POLICY, 'scope': 'EXPERIMENTAL_INPUT_MEANING_ONLY',
            'local_label_hints': hints, 'other_direct_uses_not_analysed': bool(omitted),
            'standalone_boolean_polarity_candidate': standalone,
            'local_table_evidence':local,
            'frontend_meaning_verified': False, 'null_meaning_established': False,
            'reference_exposure': 'PRIVATE_LOCAL_DECISION_TABLES'}


def standalone(profile):
    return bool(profile and profile.get('policy') == POLICY and profile.get('standalone_boolean_polarity_candidate') is True)


def safe_public_text(text):
    """Reject obvious internal-logic leakage; semantic review is still required."""
    return not re.search(r'(?i)\b(?:RULE|NODE):|INPUT_SEMANTICS_|\b(?:DMN|FEEL|hit policy|decision table|truth table|downstream node|benchmark|test vector|test scenario|reference model|reference decision)\b|\bif\b[^.\n]{0,300}\bthen\b|\b(?:NietVanToepassing|Toestemmingsvrij|Vergunningplicht)\b|(?<!\w)_[0-9a-f]{5,}', text)


def reported_fact_candidate(profile, base, category=None):
    """Permit bounded *evidence* of a reported value; never certify its meaning.

    This is only an eligibility check for citing private local evidence without
    a separate STTR/legal citation. The independent semantic reviewer still
    checks actual labels, tests, conflicts, omissions and the proposed meaning.
    No terminal table, legal equivalence, or null inference is authorized.
    """
    if not profile or profile.get('policy')!=POLICY:
        return False
    if profile.get('scope')!='EXPERIMENTAL_INPUT_MEANING_ONLY':
        return False
    kind=typ(base.get('type_ref'))
    if kind=='boolean':
        if category is not None and type(category) is not bool:
            return False
        if standalone(profile):return True
        # A multi-input descriptive consumer can supply context for a reported
        # predicate, but a normative-only consumer cannot independently ground it.
        for table in profile.get('local_table_evidence',{}).get('tables',[]):
            label=concept_label(table.get('node_name',''))
            if not label or normative_label(label):continue
            # A bare activity label followed by a normative outcome is not a descriptive input classifier.
            if normative_label(table.get('node_name','')) and not re.search(r'(?i)\b(?:oordeel|grondslag|keuze|locatie|classificatie|classification|reported|answer|antwoord)\b',label):continue
            if not any(edge.get('identity_hops')==0 for edge in table.get('input_path_edges',[])):continue
            if len(table.get('columns',[]))<2:continue  # Do not bypass inconsistent unary polarity.
            for i,col in enumerate(table.get('columns',[])):
                if col.get('expression')!=base.get('name') or typ(col.get('type'))!='boolean':continue
                values={row['when'][i].strip() for row in table.get('rules',[]) if i<len(row.get('when',[])) and isinstance(row['when'][i],str)}
                if {'true','false'}<=values:return True
        return False
    if kind=='string':
        hints=[h for h in profile.get('local_label_hints',[]) if h.get('kind')=='LITERAL_PREDICATE_LABEL' and h.get('label_role')=='DESCRIPTIVE_PREDICATE_HINT']
        if not hints:return False
        if category is None:return True
        if isinstance(category,dict):
            return any(category.get('kind')==h.get('literal_kind') and category.get('literal')==h.get('literal') for h in hints)
        # Exact literal groups can also have the original JSON string value.
        return isinstance(category,str) and any(h.get('literal_kind')=='EXACT_LITERAL' and h.get('literal')==category for h in hints)
    return False
