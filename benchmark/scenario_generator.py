#!/usr/bin/env python3
"""Reconstruct finite test domains and stream Cartesian grids without materializing them.

Domain extraction is shared through domain_extraction.py; case IDs retain
the original canonical JSON hashing convention.
A projected vector excludes fixed STTR inputs and is for the final interface,
not the original Drools XML. Use original vectors for Drools reproduction.
"""
from __future__ import annotations
import argparse, hashlib, itertools, json, math, zipfile
from pathlib import Path
from convert_dmn import convert
from domain_extraction import inventory, model_fixed, dump

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / 'sources/graus'
EVIDENCE = ROOT / 'dataset/private/benchmark'
REGISTRY = ROOT / 'rgsa/reference_input_behavior_registry.private.json'

def read(p): return json.loads(p.read_text(encoding='utf-8'))

def require(ok, message):
    if not ok: raise ValueError(message)

def verified_domains():
    selection = read(EVIDENCE/'model_selection.json')['selected_models']
    baseline = read(EVIDENCE/'reference_expected_domains.json')
    require(len(selection)==len(baseline)==81 and set(selection)==set(baseline),'Selection/domain coverage mismatch')
    for name in sorted(selection):
        raw = (SOURCES/'reference_models'/name).read_bytes()
        cat = inventory(name,raw,convert(raw,name)); fixed = model_fixed(cat['inputs'])
        domains = {v['name']: [fixed[v['name']]] if v['name'] in fixed else v['test_values'] for v in cat['inputs']}
        require(list(domains)==list(baseline[name]) and dump(domains)==dump(baseline[name]),'Domain or axis order changed: '+name)
    return baseline

def project_domains(domains, fixed):
    for k,v in fixed.items():
        require(k in domains and any(dump(x)==dump(v) for x in domains[k]),'Fixed value outside original domain: '+k)
    return {k:v for k,v in domains.items() if k not in fixed}

def grid_rows(model, source_sha256, domains, projected=False):
    """Stream one model's finite grid in its recorded input-axis order."""
    kind = 'PROJECTED_FINITE_GRID' if projected else 'EXHAUSTIVE_TEST_GRID'
    for values in itertools.product(*domains.values()):
        inputs = dict(zip(domains, values))
        case_id = hashlib.sha256(dump({'model': model, 'inputs': inputs}).encode()).hexdigest()[:20]
        yield {'model': model, 'case_id': case_id, 'kind': kind,
               'inputs': inputs, 'sha256': source_sha256}

def vector_rows(domains, projected=False, models=()):
    registry=read(REGISTRY)['models']; names=sorted(models or domains)
    require(set(names)<=set(domains),'Unknown model selection')
    for name in names:
        raw=(SOURCES/'reference_models'/name).read_bytes(); sha=hashlib.sha256(raw).hexdigest()
        rec=registry[Path(name).stem]; d=domains[name]
        if projected: d=project_domains(d,rec['fixed_inputs'])
        expected=rec['projected_cases' if projected else 'original_cases']
        require(math.prod(map(len,d.values()))==expected,'Grid size mismatch: '+name)
        yield from grid_rows(name, sha, d, projected)

def source_archive(out):
    """Materialize the input ZIP expected by original CLIs, from canonical files only."""
    manifest=read(SOURCES/'benchmark_sources.json'); prefix=manifest['source_archive_prefix']; out.parent.mkdir(parents=True,exist_ok=True)
    files=[(f'{prefix}/source_models/{r["file"]}',SOURCES/'reference_models'/r['file'],r['sha256']) for r in manifest['models']]
    files += [(f'{prefix}/raw_legal_data/consolidaties.xml',SOURCES/'legal_sources/consolidaties.xml',manifest['legal_source_sha256'])]
    files += [(f'{prefix}/legal_text/{p.name}',p,None) for p in (SOURCES/'legal_text').glob('*.json')]
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,path,sha in sorted(files):
            b=path.read_bytes();require(sha is None or hashlib.sha256(b).hexdigest()==sha,'Source checksum mismatch: '+name)
            item=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));item.compress_type=zipfile.ZIP_DEFLATED;z.writestr(item,b)
    print(f'Created source input archive {out} (new container; original XML bytes unchanged)')

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    a=sub.add_parser('verify-domains');a=sub.add_parser('source-archive');a.add_argument('--out',required=True,type=Path)
    a=sub.add_parser('vectors');a.add_argument('--out',required=True,type=Path);a.add_argument('--projected',action='store_true');a.add_argument('--model',action='append',default=[],help='Exact XML name or stem');a.add_argument('--limit',type=int,default=0,help='Limit total rows for a pilot; zero is exhaustive')
    args=p.parse_args()
    if args.command=='source-archive':source_archive(args.out);return
    d=verified_domains()
    if args.command=='verify-domains':
        reg=read(REGISTRY)['models'];n=sum(math.prod(map(len,dd.values())) for dd in d.values());q=sum(math.prod(map(len,project_domains(dd,reg[Path(m).stem]['fixed_inputs']).values())) for m,dd in d.items());print(json.dumps({'models':len(d),'original_scenarios':n,'projected_scenarios':q},indent=2));return
    require(args.limit>=0,'Negative limit'); names=[m if m.endswith('.xml') else m+'.xml' for m in args.model];args.out.parent.mkdir(parents=True,exist_ok=True)
    rows=vector_rows(d,args.projected,names);rows=itertools.islice(rows,args.limit) if args.limit else rows;n=0
    with args.out.open('w',encoding='utf-8') as f:
        for row in rows:f.write(dump(row)+'\n');n+=1
    print(f'Generated {n:,} {"projected" if args.projected else "original"} scenarios at {args.out}')

if __name__=='__main__':main()
