#!/usr/bin/env python3
"""Offline integrity checks for the 98-model source corpus and 81-model finite benchmark.

All compact array entries are checked against the stored codebooks, axis counts,
coverage and SHA-256 bindings. The original JSON/FEEL executor is also tested on
three deterministic positions per model and the saved paired Drools pilot.
This is not a new full intermediate-level Drools execution.
"""
from __future__ import annotations
import argparse, hashlib, json, math, zipfile
from collections import Counter
from pathlib import Path
import numpy as np
from convert_dmn import convert
from structural_checks import check_structure, verify_integrity
from compare_reference import compare_row, normalize_reference, values_equal
from dmn_executor import DMNExecutor
from scenario_generator import ROOT, SOURCES, EVIDENCE, REGISTRY, read, require, verified_domains, project_domains, vector_rows, dump

def sha(b):return hashlib.sha256(b).hexdigest()
def canon(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def dec(x):
    require(x.startswith('V'),'Unexpected missing/invalid value encoding in finite benchmark: '+str(x));return json.loads(x[1:])

def verify_scenario_regression(domains):
    """Check retained fingerprints from the original exhaustive generator."""
    baseline = read(EVIDENCE / 'scenario_regression.json')
    require(set(baseline['first_row_sha256']) == set(domains), 'Scenario fingerprint coverage mismatch')
    for name, expected in baseline['first_row_sha256'].items():
        row = next(vector_rows(domains, models=[name]))
        require(sha((dump(row)+'\n').encode()) == expected, 'Original case ID or first row changed: '+name)
    total = 0
    for item in baseline['exhaustive_models']:
        h = hashlib.sha256()
        count = 0
        for row in vector_rows(domains, models=[item['model']]):
            h.update((dump(row)+'\n').encode())
            count += 1
        require(count == item['cases'] and h.hexdigest() == item['sha256'],
                'Original scenario sequence changed: '+item['model'])
        total += count
    require(total == baseline['exhaustive_cases'], 'Scenario regression count mismatch')
    return len(domains), len(baseline['exhaustive_models']), total


def verify():
    source=read(SOURCES/'benchmark_sources.json'); models={}
    require(len(source['models'])==98,'Expected 98 source models')
    require({x['file'] for x in source['models']}=={p.name for p in (SOURCES/'reference_models').glob('*.xml')},'Unexpected source model inventory')
    require(sha((SOURCES/'legal_sources/consolidaties.xml').read_bytes())==source['legal_source_sha256'],'Legal snapshot mismatch')
    for row in source['models']:
        n=row['file'];raw=(SOURCES/'reference_models'/n).read_bytes();require(sha(raw)==row['sha256'],'Source checksum: '+n)
        g=convert(raw,n);require(check_structure(raw,n)['status']=='ELIGIBLE','Source structure: '+n);require(verify_integrity(raw,g,n)['status']=='PASS','Conversion integrity: '+n)
        require(g==read(EVIDENCE/'converted_models'/Path(n).with_suffix('.json').name),'Stored converted model mismatch: '+n);models[n]=g
    domains=verified_domains(); first_rows,grid_models,grid_cases=verify_scenario_regression(domains);reg=read(REGISTRY);fixed_total=restricted=original_inputs=projected_inputs=cases=projected_cases=sample_matches=0; fixed_models=0; dist=Counter()
    ar=EVIDENCE/'reference_behavior_audit_v3.zip';require(sha(ar.read_bytes())==reg['archive_sha256'],'Compact audit checksum mismatch')
    with zipfile.ZipFile(ar) as z:
        manifest_path=next(n for n in z.namelist() if n.endswith('/grid/manifest.json'));prefix=manifest_path[:-len('manifest.json')];m=json.loads(z.read(manifest_path)); require(not m['unknown_models'] and len(m['models'])==81,'Unexpected compact-grid inventory')
        require(m['signature']['domains']==sha((EVIDENCE/'reference_expected_domains.json').read_bytes()),'Domain file hash mismatch')
        require(m['signature']['outputs']==sha((EVIDENCE/'reference_output_map.json').read_bytes()),'Output pointer map hash mismatch')
        require({x['model_id'] for x in m['models']}==set(domains),'Grid model set mismatch')
        for x in m['models']:
            name=x['model_id']; rr=reg['models'][Path(name).stem];d=domains[name];g=models[name];keys=list(d); shape=[len(v) for v in d.values()]; total=math.prod(shape)
            require(keys==x['keys'] and shape==x['shape'],'Axis order/dimension mismatch: '+name)
            require([['V'+canon(v) for v in vs] for vs in d.values()]==x['values'],'Domain value encoding mismatch: '+name)
            require(x['size']==x['rows']==x['valid_rows']==rr['original_cases']==total,'Incomplete raw grid: '+name)
            require(not any(x[k] for k in ('error_rows','out_of_domain_rows','duplicates','conflicts')),'Invalid historical grid: '+name)
            raw=z.read(prefix+x['key']+'.i32');require(len(raw)==4*total and sha(raw)==rr['grid_sha256'],'Array checksum/size mismatch: '+name)
            a=np.frombuffer(raw,dtype='<i4');require(len(x['outputs'])>0 and np.all((a>=0)&(a<len(x['outputs']))),'Invalid output codes: '+name)
            observed={code:int(n) for code,n in zip(x['outputs'],np.bincount(a,minlength=len(x['outputs']))) if n}
            require(observed==x['distribution'],'Output distribution mismatch: '+name)
            fixed=rr['fixed_inputs'];pd=project_domains(d,fixed);fixed_total+=len(fixed);restricted+=sum(len(d[k])>1 for k in fixed);fixed_models+=bool(fixed)
            index=tuple(next(i for i,v in enumerate(d[k]) if canon(v)==canon(fixed[k])) if k in fixed else slice(None) for k in keys)
            projected=a.reshape(shape)[index];n=math.prod(map(len,pd.values()));require(projected.size==n==rr['projected_cases'],'Projected size mismatch: '+name)
            cases+=a.size;projected_cases+=n;original_inputs+=len(d);projected_inputs+=len(pd)
            # Every model has representative independent executor checks on the stored raw grid.
            top=g['top_node'];node=next(v for v in g['nodes'] if v['id']==top);exe=DMNExecutor(g)
            for i in sorted({0,total//2,total-1}):
                coords=np.unravel_index(i,shape);inp={k:d[k][j] for k,j in zip(keys,coords)}
                actual=exe.evaluate(inp,output_node=top);expected=normalize_reference(dec(x['outputs'][int(a[i])]),node)
                require(values_equal(expected,actual,node),f'Executor/compact-grid sample mismatch: {name} rank {i}');sample_matches+=1
    require((cases,projected_cases,original_inputs,projected_inputs,fixed_total,fixed_models)==(11378864,8802601,644,607,37,22),'Aggregate size mismatch')
    paired=paired_decisions=0
    for line in (EVIDENCE/'paired_validation_sample.jsonl').read_text(encoding='utf-8').splitlines():
        row=json.loads(line); name=row['model'];actual=compare_row(row,models[name],sha((SOURCES/'reference_models'/name).read_bytes()));require(actual['status']=='MATCH','Paired validation sample mismatch: '+name);paired+=1;paired_decisions+=actual['decision_counts']['MATCH']
    summary=read(ROOT/'rgsa/compression_v5/summary.json');require(len(summary)==81 and sum(x['cases'] for x in summary)==projected_cases and sum(x['mismatches'] for x in summary)==0,'Stored compression receipt mismatch')
    orig_nodes=sum(x['original_nodes'] for x in summary);orig_rules=sum(x['original_rules'] for x in summary);comp_nodes=sum(x['compressed_nodes'] for x in summary);comp_rules=sum(x['compressed_rules'] for x in summary)
    require((orig_nodes,orig_rules,comp_nodes,comp_rules)==(1870,4255,487,1240),'Compression inventory mismatch')
    hist=read(EVIDENCE/'exhaustive_comparison_summary.json');require(hist['cases']==cases and hist['cases_status']=={'MATCH':cases} and hist['decisions_status']=={'MATCH':501821478},'Historical differential validation summary mismatch')
    return {'status':'PASS','original_xml_models':len(models),'converted_json_models_verified':len(models),'domain_models':len(domains),'scenario_first_rows_verified':first_rows,'scenario_regression_full_grids':grid_models,'scenario_regression_cases':grid_cases,'original_scenarios':cases,'projected_scenarios':projected_cases,'original_inputs':original_inputs,'projected_inputs':projected_inputs,'fixed_inputs':fixed_total,'fixed_inputs_with_original_variation':restricted,'models_with_fixed_inputs':fixed_models,'compact_grid_array_integrity':'PASS','final_output_samples_replayed':sample_matches,'paired_drools_pilot_scenarios_replayed':paired,'paired_drools_pilot_decisions_matched':paired_decisions,'original_decision_nodes':orig_nodes,'original_decision_rules':orig_rules,'compressed_decision_nodes':comp_nodes,'compressed_decision_rules':comp_rules,'historical_paired_decision_evaluations':501821478,'historical_paired_validation_scope':'stored original report, not rerun here'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path);a=p.parse_args();result=verify();text=json.dumps(result,indent=2)+'\n';print(text,end='');
    if a.out:a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(text,encoding='utf-8')
if __name__=='__main__':main()
