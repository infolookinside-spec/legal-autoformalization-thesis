"""Public contract contains vocabulary only, never rule-to-output associations."""

import json, re

def output_contract(pkg):
    raw=pkg['interface_source_metadata']['output']; idx=pkg['audit_only']['reference_model']['index']; nodes=[n for n in idx['nodes'] if n['id'] in idx['terminal_ids'] and n['name']==raw['name']]
    if raw.get('type_ref','').split(':')[-1]=='boolean':
        return {'status':'TYPED_BOOLEAN','allowed_labels':[False,True],'provenance':'DECLARED_PRIMITIVE_TYPE','undetermined_convention':'UNSPECIFIED'}
    if len(nodes)!=1 or len(nodes[0]['outputs'])!=1 or nodes[0].get('aggregation') or raw.get('type_ref','').split(':')[-1]!='string':
        return {'status':'NEEDS_EXTERNAL_CONTRACT','allowed_labels':[]}
    n=nodes[0]; vals=[r['then'][0] for r in n['rules']]; col=n['outputs'][0]
    if col.get('default') is not None: vals.append(col['default'])
    labels=[]
    for v in vals:
        try: x=json.loads(v)
        except (ValueError,TypeError):return {'status':'NEEDS_EXTERNAL_CONTRACT','allowed_labels':[]}
        if not isinstance(x,str) or not re.fullmatch(r'[\w .-]{1,100}',x) or x.startswith('__'):return {'status':'NEEDS_EXTERNAL_CONTRACT','allowed_labels':[]}
        labels.append(x)
    return {'status':'VOCABULARY_ONLY' if labels else 'NEEDS_EXTERNAL_CONTRACT','allowed_labels':sorted(set(labels)), 'provenance':'REFERENCE_TERMINAL_LITERAL_VOCABULARY_NOT_INDEPENDENT_LEGAL_EVIDENCE','undetermined_convention':'UNSPECIFIED','label_semantics':'Not independently established; labels only.'}
