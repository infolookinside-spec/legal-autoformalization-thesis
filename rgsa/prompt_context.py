"""Compact, private LLM view of independently prepared v5 evidence.

The verified compressed graph is the only decision-logic representation.
Original bounded tables remain available to the private audit/legacy code, but
are never serialized into the active joint prompts. Preserve target-scoped
label provenance and exact direct encoding hints; no new semantic inference,
input categories, source permissions, or public data are created here.
"""
from __future__ import annotations
import copy
import runtime
import reference_input_semantics as inp
import reference_output_semantics as out
import wire_protocol

POLICY = 'COMPRESSED_GRAPH_INTERFACE_EVIDENCE_V1'

# Factor only repetitive provenance/qualification metadata, not domain values,
# evidence IDs, labels, sensitivity results, STTR associations, or definitions.
COMMON_FIELDS = {
    'domain.reference_scope': ('policy','authority','frontend_reachability','null_admissibility','missing_input_admissibility'),
    'input_encoding': ('policy','scope','evidence_origin','reference_exposure','frontend_serialization','compound_string_coverage'),
    'operational_semantics': ('scope','expected_domain_verified','evidence_origin','reference_exposure'),
    inp.FIELD: ('policy','scope','reference_exposure','frontend_meaning_verified','null_meaning_established'),
}


def _get(row,path):
    for key in path.split('.'):
        row=row.get(key) if isinstance(row,dict) else None
    return row


def _factor_inputs(rows):
    defaults={}
    if len(rows)<2:return defaults
    for path,fields in COMMON_FIELDS.items():
        sections=[_get(r,path) for r in rows]
        if not all(isinstance(s,dict) for s in sections):continue
        shared={}
        for f in fields:
            if all(f in s for s in sections) and all(runtime.canonical(s[f])==runtime.canonical(sections[0][f]) for s in sections[1:]):
                shared[f]=copy.deepcopy(sections[0][f])
                for s in sections:s.pop(f)
        if shared:defaults[path]=shared
    return defaults


def _label(name,retained):
    # The graph already carries the exact name of every retained node. Use its
    # actual graph alias rather than repeating the name; otherwise keep the
    # original name (removed/fixed nodes are provenance, not targets).
    return {'graph_node':retained[name]} if name in retained else {'original_decision_name':name}


def _input_hint(hint,row,retained,removed):
    result=copy.deepcopy({k:v for k,v in hint.items() if k!='local_table_evidence'})
    result['reference_exposure']='PRIVATE_COMPRESSED_GRAPH_AND_LOCAL_LABEL_HINTS'
    local=hint.get('local_table_evidence',{}); tables=local.get('tables',[])
    names={t['node_id']:t['node_name'] for t in tables}
    uses=[]
    for table in tables:
        name=table['node_name'];use=_label(name,retained)
        edges=table.get('input_path_edges',[])
        # Preserve the input-to-label association and identity frontier, not the
        # old table's columns, rule combinations, outputs or identifiers.
        paths=[]
        for edge in edges:
            hops=edge['identity_hops']
            if hops==0: path={'identity_hops':0}
            else:
                source=names.get(edge['source_id'])
                path={'identity_hops':hops,**(_label(source,retained) if source is not None else {'original_source_alias':edge['source_id']})}
            if path not in paths:paths.append(path)
        use['input_paths']=paths
        kind=removed.get(name)
        if kind:use['inlined_encoding']=kind
        # Only a removed direct string classifier needs an extra exact label-to-
        # literal association when the general local label hints do not express
        # it. The verified graph, not these declared cases, determines behaviour.
        # No multi-input or terminal rule combination is duplicated here.
        if kind=='STRING_DECODER' and any(e['identity_hops']==0 for e in edges):
            cols=table.get('columns',[]);deps=table.get('dependencies',[])
            if len(cols)==len(deps)==1 and cols[0].get('expression')==row['name'] and deps[0].get('kind')=='requiredInput':
                cases=[]
                for rule in table.get('rules',[]):
                    if len(rule.get('when',[]))==len(rule.get('then',[]))==1 and rule['then'][0] in ('true','false'):
                        case=[rule['when'][0],rule['then'][0]=='true']
                        if case not in cases:cases.append(case)
                if cases:
                    use['declared_literal_label_cases']=cases
                    use['original_hit_policy']=table['hit_policy']
        uses.append(use)
    result['local_uses']=uses
    if local.get('omissions'):result['local_hint_omissions']=copy.deepcopy(local['omissions'])
    return result


def neutral_output_contract(row):
    """The output vocabulary is known; graph evidence establishes operational
    meaning. Do not leak old stage-specific default uncertainty into a prompt.
    Authoritative/public contract fields are not changed."""
    contract=row.get('external_contract',{})
    if contract.get('status')=='VOCABULARY_ONLY':
        contract['status']='DECLARED_OUTPUT_VALUES'
    contract.pop('label_semantics',None)
    if contract.get('undetermined_convention')=='UNSPECIFIED':
        contract.pop('undetermined_convention')
    return row


def _output_hint(hint,retained):
    result=copy.deepcopy({k:v for k,v in hint.items() if k not in ('tables','null_meaning_established')})
    result['reference_exposure']='PRIVATE_COMPRESSED_GRAPH_AND_LOCAL_LABEL_HINTS'
    result['local_uses']=[{'role':t['table_role'],**_label(t['decision_name'],retained)} for t in hint.get('tables',[])]
    return result


def compact_interface(evidence,graph,removed_by_name):
    """Private request projection; never mutate the authoritative I/O evidence."""
    result=copy.deepcopy({k:v for k,v in evidence.items() if k not in ('legal_corpus',wire_protocol.FIELD)})
    retained={n['name']:n['id'] for n in graph['nodes']}
    for row in result['inputs']:
        if inp.FIELD in row:row[inp.FIELD]=_input_hint(row[inp.FIELD],row,retained,removed_by_name)
        # The same exact categories already appear in groups. Only omit an
        # exactly identical array, not different/extra domain values.
        scope=row.get('domain',{}).get('reference_scope',{})
        if 'semantic_categories' in scope and runtime.canonical(scope['semantic_categories'])==runtime.canonical([g['category'] for g in row['groups']]):
            scope.pop('semantic_categories')
    neutral_output_contract(result['output'])
    if out.FIELD in result['output']:result['output'][out.FIELD]=_output_hint(result['output'][out.FIELD],retained)
    defaults=_factor_inputs(result['inputs'])
    if defaults:result['input_profile_defaults']=defaults
    result['evidence_view']=POLICY
    return result


def adaptation_sttr(evidence):
    """Only official question/option associations not repeated domains/tables."""
    return {'sttr_texts':copy.deepcopy(evidence.get('sttr_texts',{})),
            'inputs':[{'target_key':r['target_key'],'sttr_links':copy.deepcopy(r.get('sttr_links',[]))} for r in evidence['inputs']],
            'output':{'target_key':'OUTPUT','sttr_links':copy.deepcopy(evidence['output'].get('sttr_links',[]))}}
