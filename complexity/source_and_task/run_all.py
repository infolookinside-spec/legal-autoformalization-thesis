#!/usr/bin/env python3
"""Recalculate all source complexity metrics from the bundled frozen corpus."""
import argparse, csv, json, subprocess, sys, hashlib
from pathlib import Path
import legal_complexity as lc
import ndc

ROOT = Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,default=ROOT/'results')
    p.add_argument('--verify',action='store_true',help='Compare regenerated metrics and dependency files with bundled baseline')
    a=p.parse_args(); out=a.out.resolve(); out.mkdir(parents=True,exist_ok=True)
    corpus=ROOT/'inputs/rgsa_formalization_inputs_v5122_human_approved.zip'
    meta=ROOT/'inputs/metadata.json'
    with (ROOT/'inputs/model_split.csv').open(encoding='utf-8-sig',newline='') as f:
        split={r['model_id']:r for r in csv.DictReader(f)}
    cs=ndc.readzip(corpus)
    assert len(cs)==len(split)==81 and {c['model_id'] for c in cs}==set(split)
    rows=[]; occurrences=[]
    for c in cs:
        mid=c['model_id']; r,occ=lc.measure_model(mid,c['provisions'],{},'EXPORTED_LEGAL_CORPUS_OPERATOR_SUPPLIED')
        r.update({k:split[mid][k] for k in ('subset','split')});r['adaptation_count']=int(split[mid]['adaptation_count'])
        rows.append(r);occurrences.extend(occ)
    ndc.csvout(out/'complexity_metrics.csv',rows)
    ndc.csvout(out/'complexity_occurrences.csv',occurrences)
    subprocess.run([sys.executable,str(ROOT/'ndc.py'),'--corpus',str(corpus),'--complexity',str(out/'complexity_metrics.csv'),'--metadata',str(meta),'--out',str(out)],check=True)
    # Compare values (including the order of occurrence records) independently of CSV newline conventions.
    if a.verify:
        files=['complexity_metrics.csv','complexity_occurrences.csv','model_metrics.csv','dependency_edges.csv','reference_occurrences.csv','node_degrees.csv','definitions.csv','summary.json']
        def read(p):
            if p.suffix=='.json':return json.loads(p.read_text(encoding='utf-8'))
            with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
        for name in files:
            if read(out/name)!=read(ROOT/'baseline'/name):raise RuntimeError('Baseline mismatch: '+name)
            print('PASS',name)
    print('Completed all metrics:',out)
if __name__=='__main__':main()
