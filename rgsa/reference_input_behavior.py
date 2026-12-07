"""Private finite-grid evidence compiler and minimal RGSA interface projection.

The runtime never reads golden outputs. Only the offline compiler uses the
archived grids. Public profiles describe sensitivity of the FINAL output over
finite domains, not local decision outcomes or statutory meanings.
"""
import argparse
import collections
import copy
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import zipfile
import runtime
import fixed_inputs
import reference_input_encoding as input_encoding
import reference_execution_semantics as execution_semantics

POLICY = 'REFERENCE_INPUT_BEHAVIOR_V2'
FILE = 'reference_input_behavior_registry.private.json'
ATTACHMENT = '_reference_input_behavior'
SCOPE = 'FINAL_OUTPUT_ON_VERIFIED_FINITE_GRID_WITH_FIXED_STTR_INPUTS'
CLASSES = {'VALUE_SENSITIVE', 'PRESENCE_ONLY_IN_EXPECTED_DOMAIN',
           'PRESENCE_SENSITIVE_VALUE_EFFECT_UNRESOLVED', 'FIXED_IN_EXPECTED_DOMAIN',
           'IRRELEVANT_IN_EXPECTED_DOMAIN', 'MISSING_VS_NULL_SENSITIVE', 'PRESENCE_ONLY_STATICALLY_PROVEN'}
PROFILE_FIELDS = {'classification','value_sensitive','presence_sensitive','boolean_polarity_sensitive',
                  'missing_vs_null_sensitive','null_tested','missing_tested','scope',
                  'expected_domain_verified','evidence_origin','reference_exposure'}


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def coded(value):
    return 'M' if value == {'$missing': True} else 'V'+runtime.canonical(value)


def package_signature(pkg):
    return runtime.digest({'model_id':pkg['model_id'],
        'reference_sha256':pkg['audit_only']['reference_model']['sha256'],
        'interface':[{k:i[k] for k in ('input_id','name','type_ref')}
                     for i in pkg['interface_source_metadata']['inputs']],
        'test_domains':pkg['audit_only']['input_test_domains'],
        'fixed_inputs':fixed_inputs.inventory(pkg['interface_source_metadata']['inputs'])})


def profile_from_grid(arr, axis, values, scope):
    """All paired contexts; distinguish untested (null flag) from proven false."""
    import numpy as np
    a=np.moveaxis(arr,axis,0)
    present=[i for i,v in enumerate(values) if v not in ('M','Vnull')]
    absent=[i for i,v in enumerate(values) if v in ('M','Vnull')]
    def sensitive(pairs):
        pairs=list(pairs)
        return any(bool(np.any(a[i]!=a[j])) for i,j in pairs) if pairs else None
    val=sensitive((i,j) for n,i in enumerate(present) for j in present[n+1:])
    presence=sensitive((i,j) for i in present for j in absent)
    boolean=sensitive([(values.index('Vfalse'),values.index('Vtrue'))]) if {'Vfalse','Vtrue'}<=set(values) else None
    mn=sensitive([(values.index('M'),values.index('Vnull'))]) if {'M','Vnull'}<=set(values) else None
    if len(values)==1: cls='FIXED_IN_EXPECTED_DOMAIN'
    elif val: cls='VALUE_SENSITIVE'
    elif presence and val is False and not mn: cls='PRESENCE_ONLY_IN_EXPECTED_DOMAIN'
    elif presence: cls='PRESENCE_SENSITIVE_VALUE_EFFECT_UNRESOLVED'
    elif mn: cls='MISSING_VS_NULL_SENSITIVE'
    else: cls='IRRELEVANT_IN_EXPECTED_DOMAIN'
    return {'classification':cls,'value_sensitive':val,'presence_sensitive':presence,
            'boolean_polarity_sensitive':boolean,'missing_vs_null_sensitive':mn,
            'null_tested':'Vnull' in values,'missing_tested':'M' in values,'scope':scope,
            'expected_domain_verified':True,'evidence_origin':'EXHAUSTIVE_REFERENCE_EXECUTION',
            'reference_exposure':'L2'}


def validate_profile(p):
    from static_presence import EVIDENCE, VALUE_SCOPE
    static_fields={'value_independence_evidence','value_independence_scope'}
    check(isinstance(p,dict) and set(p) in (PROFILE_FIELDS, PROFILE_FIELDS|static_fields),'Invalid operational profile fields')
    has_static=static_fields<=set(p)
    if has_static:
        check(p['value_independence_evidence']==EVIDENCE and p['value_independence_scope']==VALUE_SCOPE and p['value_sensitive'] is False and p['boolean_polarity_sensitive'] is not True,'Invalid static value-independence proof')
    check(p['classification']!='PRESENCE_ONLY_STATICALLY_PROVEN' or has_static,'Missing static proof provenance')
    check(p['classification'] in CLASSES and p['scope'] in (SCOPE,'FINAL_OUTPUT_ON_ORIGINAL_VERIFIED_FINITE_GRID')
          and p['expected_domain_verified'] is True and p['evidence_origin']=='EXHAUSTIVE_REFERENCE_EXECUTION'
          and p['reference_exposure']=='L2','Invalid operational profile provenance')
    check(all(p[k] is None or type(p[k]) is bool for k in ('value_sensitive','presence_sensitive','boolean_polarity_sensitive','missing_vs_null_sensitive'))
          and all(type(p[k]) is bool for k in ('null_tested','missing_tested')),'Invalid sensitivity flags')
    check(not (p['classification'] in ('PRESENCE_ONLY_IN_EXPECTED_DOMAIN','PRESENCE_ONLY_STATICALLY_PROVEN')) or
          (p['value_sensitive'] is False and p['presence_sensitive'] is True and p['boolean_polarity_sensitive'] is not True and p['missing_vs_null_sensitive'] is not True), 'Inconsistent presence-only profile')
    check(not (p['classification']=='VALUE_SENSITIVE') or p['value_sensitive'] is True,'Inconsistent value-sensitive profile')
    return p


def encoding_resolvable(p):
    """Only verified interchangeability, never a guess about untested values."""
    return bool(p and p.get('classification') in ('PRESENCE_ONLY_IN_EXPECTED_DOMAIN','PRESENCE_ONLY_STATICALLY_PROVEN')
                and p.get('value_sensitive') is False and p.get('expected_domain_verified') is True
                and p.get('scope')==SCOPE)


def evidence_id(name):
    return 'INPUT_BEHAVIOR_'+runtime.digest(name)[:16]


def compile_registry(archive, prepared):
    import numpy as np
    archive=Path(archive); prepared=Path(prepared)
    packages={p.stem:read(p) for p in sorted((prepared/'packages').glob('*.json'))}
    check(packages,'No prepared packages')
    with zipfile.ZipFile(archive) as z:
        manifest_path=next(n for n in z.namelist() if n.endswith('/grid/manifest.json'))
        prefix=manifest_path[:-len('grid/manifest.json')]
        manifest=json.loads(z.read(manifest_path))
        report_bytes=z.read(prefix+'input_influence_inventory.csv')
        intermediate_bytes=z.read(prefix+'intermediate_decision_inventory.csv')
        intermediate={}
        for row in csv.DictReader(io.StringIO(intermediate_bytes.decode('utf-8'))):
            mid=row['model_id'].removesuffix('.xml');bucket=intermediate.setdefault(mid,{})
            check(row['decision'] not in bucket,'Duplicate intermediate decision observation');bucket[row['decision']]=row
        report=list(csv.DictReader(io.StringIO(report_bytes.decode('utf-8'))))
        by_key={(r['model_id'],r['input_id']):r for r in report}
        check(len(by_key)==len(report),'Duplicate audit input row')
        check(not manifest['unknown_models'] and len(manifest['models'])==len(packages),'Unexpected model inventory')
        models={}; originals=collections.Counter(); projected=collections.Counter(); total=0; restricted_total=0; checked=0
        for m in manifest['models']:
            mid=m['model_id'].removesuffix('.xml');check(mid in packages and mid not in models,'Unexpected or duplicate grid model')
            p=packages[mid];meta={i['name']:i for i in p['interface_source_metadata']['inputs']}
            domains={d['name']:d['test_values'] for d in p['audit_only']['input_test_domains']}
            keys=m['keys'];values=m['values'];shape=m['shape']
            check(set(keys)==set(meta)==set(domains) and len(keys)==len(set(keys)),mid+': input inventory differs')
            check(len(keys)==len(values)==len(shape) and all(v==[coded(x) for x in domains[k]] and len(v)==n and len(set(v))==n for k,v,n in zip(keys,values,shape)),mid+': test domain differs')
            check(m['size']==math.prod(shape)==m['rows']==m['valid_rows'] and all(m[x]==0 for x in ('error_rows','out_of_domain_rows','duplicates','conflicts')),mid+': incomplete/conflicting grid')
            data=z.read(prefix+'grid/'+m['key']+'.i32');check(len(data)==4*m['size'],mid+': invalid grid byte length')
            arr=np.frombuffer(data,dtype='<i4').reshape(shape)
            check(bool(np.all((arr>=0)&(arr<len(m['outputs'])))),mid+': invalid grid codes')
            fixed={v['name']:v['value'] for v in fixed_inputs.inventory(list(meta.values())).values()}
            check(all(coded(v) in values[keys.index(k)] for k,v in fixed.items()),mid+': fixed value absent from grid')
            sl=tuple(v.index(coded(fixed[k])) if k in fixed else slice(None) for k,v in zip(keys,values))
            projected_arr=arr[sl]
            free=[k for k in keys if k not in fixed]
            records={}
            for i,(k,v) in enumerate(zip(keys,values)):
                original=profile_from_grid(arr,i,v,'FINAL_OUTPUT_ON_ORIGINAL_VERIFIED_FINITE_GRID')
                row=by_key.pop((m['model_id'],k))
                check(row['expected_domain_verified']=='True' and [coded(x) for x in json.loads(row['expected_values_json'])]==v and original['classification']==row['classification'],mid+': audit classification differs for '+k)
                for field,cols in [('value_sensitive',('present_value_comparisons','present_value_changes')),('presence_sensitive',('presence_comparisons','presence_changes')),('boolean_polarity_sensitive',('boolean_comparisons','boolean_polarity_changes'))]:
                    expected=bool(int(row[cols[1]])) if int(row[cols[0]]) else None
                    check(original[field] is expected,mid+': sensitivity differs for '+k)
                originals[original['classification']]+=1;checked+=1
                op=None if k in fixed else profile_from_grid(projected_arr,free.index(k),v,SCOPE)
                if op is not None:projected[op['classification']]+=1
                records[k]={'input_id':meta[k]['input_id'],'type_ref':meta[k]['type_ref'],'original_profile':validate_profile(original),'projected_profile':validate_profile(op) if op is not None else None}
            models[mid]={'package_signature':package_signature(p),'reference_sha256':p['audit_only']['reference_model']['sha256'],
                         'grid_sha256':sha(data),'original_cases':arr.size,'projected_cases':projected_arr.size,
                         'projected_constant_output':bool(np.unique(projected_arr).size==1),'fixed_inputs':fixed,'inputs':records,
                         'input_encoding':input_encoding.inventory(p),
                         'execution_semantics':execution_semantics.compile_model(p,intermediate.get(mid,{}),m['size'])}
            total+=arr.size;restricted_total+=projected_arr.size
        check(not by_key and total==manifest['total_rows'],'Unconsumed report rows or grid size mismatch')
        check(set(models)==set(packages),'Missing grid models')
    return {'policy':POLICY,'evidence_origin':'EXHAUSTIVE_REFERENCE_EXECUTION','archive_sha256':sha(archive.read_bytes()),
            'audit_inventory_sha256':sha(report_bytes),'intermediate_inventory_sha256':sha(intermediate_bytes),'original_cases':total,'projected_cases':restricted_total,
            'original_input_count':checked,'projected_input_count':sum(projected.values()),
            'original_classes':dict(originals),'projected_classes':dict(projected),'models':models}


def load(root):
    reg=read(Path(root)/FILE)
    check(reg.get('policy')==POLICY and isinstance(reg.get('models'),dict) and reg['models'],'Invalid behavior registry')
    return reg


def attach(original_pkg, projected_pkg, semantic_pkg, reg):
    """Exact identity binding; no name guessing, no gold values in active payloads."""
    mid=original_pkg['model_id'];m=reg['models'].get(mid)
    check(m is not None and m['package_signature']==package_signature(original_pkg),mid+': behavior registry/package identity mismatch')
    records=m['inputs'];original=original_pkg['interface_source_metadata']['inputs'];free=projected_pkg['interface_source_metadata']['inputs']
    check(set(records)=={i['name'] for i in original},mid+': incomplete behavior registry')
    for i in original:
        row=records[i['name']];check(row['input_id']==i['input_id'] and row['type_ref']==i['type_ref'],mid+': behavior input identity mismatch')
        validate_profile(row['original_profile'])
    check(m['fixed_inputs']=={v['name']:v['value'] for v in fixed_inputs.inventory(original).values()},mid+': fixed-input behavior domain changed')
    profiles={i['name']:copy.deepcopy(validate_profile(records[i['name']]['projected_profile'])) for i in free}
    check(set(profiles)=={k for k,v in records.items() if v['projected_profile'] is not None},mid+': projected behavior scope mismatch')
    check({i['name'] for i in semantic_pkg['interface_source_metadata']['inputs']}==set(profiles),mid+': semantic interface differs')
    check(all(p['scope']==SCOPE for p in profiles.values()),'Wrong operational profile scope')
    encoding=input_encoding.inventory(original_pkg)
    check(m.get('input_encoding')==encoding,'Input encoding inventory changed')
    free_encoding={i['name']:encoding[i['name']] for i in free}
    for pkg in (projected_pkg,semantic_pkg):
        pkg[ATTACHMENT]=copy.deepcopy(profiles)
        pkg[input_encoding.ATTACHMENT]=copy.deepcopy(free_encoding)
    private=execution_semantics.validate(original_pkg,m['execution_semantics'])
    projected_pkg[execution_semantics.ATTACHMENT]=execution_semantics.restrict(private,projected_pkg['audit_only']['reference_model']['index'])
    return {'policy':POLICY,'model_id':mid,'registry_sha256':runtime.digest(reg),'record':copy.deepcopy(m)}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('audit_archive',type=Path);p.add_argument('--prepared',type=Path,default=Path('prepared'));p.add_argument('--out',type=Path,default=Path(FILE));a=p.parse_args()
    reg=compile_registry(a.audit_archive,a.prepared);a.out.write_text(json.dumps(reg,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps({k:v for k,v in reg.items() if k!='models'},indent=2))

if __name__=='__main__':main()
