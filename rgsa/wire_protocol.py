"""V4 private wire aliases. Canonical registries and public artifacts are unchanged.
Alias only complete identifier values/keys, never replace substrings in legal text.
Separate target and raw DMN aliases make decoding unambiguous.
"""
import copy

FIELD='_wire_aliases'


def inventory(pkg):
    idx=pkg['audit_only']['reference_model']['index']
    nodes=sorted({n['id'] for n in idx['nodes']})
    rules=sorted({r['id'] for n in idx['nodes'] for r in n['rules']})
    inputs=sorted(pkg['interface_source_metadata']['inputs'],key=lambda i:i['name'])
    result={}
    for prefix,values in [('N',nodes),('R',rules)]:
        for i,k in enumerate(values,1):
            result[prefix=='N' and 'NODE:'+k or 'RULE:'+k]=f'{prefix}{i:03d}'
            result[k]=f'{prefix.lower()}{i:03d}'
    for i,rec in enumerate(inputs,1):
        result['INPUT:'+rec['name']]=f'I{i:03d}'
        result[rec['input_id']]=f'i{i:03d}'
    if len(set(result.values()))!=len(result):raise ValueError('Wire alias collision')
    return result

# These fields are semantic content, not identifiers. In particular do not
# translate an actual response literal that happens to look like R001.
PROSE={'text','name','variable_name','rationale','reason','description','instruction','question','definition','null_meaning','meaning','explanation','suggested_action','repair_hint','query','category','categories','semantic_categories','explicit_values','explicit_literals','semantic_constraints','when','then','annotations','expression','heading','label','allowed_labels','value','values','literal','literals','option','options','field_path','summary','notes','error','feedback_text'}


def translate(obj, aliases):
    if isinstance(obj,dict):
        out={}
        for k,v in obj.items():
            dest=aliases.get(k,k)
            if dest in out:raise ValueError('Wire key collision: '+dest)
            out[dest]=copy.deepcopy(v) if k in PROSE else translate(v,aliases)
        return out
    if isinstance(obj,list):return [translate(v,aliases) for v in obj]
    if isinstance(obj,str):return aliases.get(obj,obj)
    return obj


def omit_empty_rationale(obj):
    if isinstance(obj,dict):
        return {k:omit_empty_rationale(v) for k,v in obj.items() if not (k=='rationale' and v=='' and obj.get('assessment')=='SUPPORTED')}
    if isinstance(obj,list):return [omit_empty_rationale(v) for v in obj]
    return obj


def encode(payload):
    return translate(omit_empty_rationale({k:v for k,v in payload.items() if k!=FIELD}),payload.get(FIELD,{}))


def decode(reply,aliases):
    return translate(reply,{v:k for k,v in aliases.items()})

INSTRUCTIONS='''V4 WIRE IDENTIFIERS: R001/N001/I001 (and similarly numbered aliases) are the exact RULE/NODE/external INPUT target keys; lower-case r001/n001/i001 are their raw reference IDs. OUTPUT is unchanged. Use the supplied short target keys in every target_key/target_keys field. The short raw IDs are for reference graph navigation only. Never emit invented identifiers or put internal identifiers into public semantic/adaptation prose. Legal-source aliases retain their existing meaning. Do not copy raw reference identifiers from source text.'''
