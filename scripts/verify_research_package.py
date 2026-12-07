#!/usr/bin/env python3
"""Offline reproducibility checks. No external API or network calls."""
from __future__ import annotations
import argparse, hashlib, json, os, pathlib, subprocess, sys, tempfile
R=pathlib.Path(__file__).resolve().parents[1]

def check(ok,msg):
    if not ok: raise RuntimeError(msg)

def hashes(manifest, base):
    count=0
    for line in manifest.read_text(encoding='utf-8').splitlines():
        expected,rel=line.split('  ',1);p=base/rel
        check(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==expected,'SHA-256 mismatch: '+str(p));count+=1
    print(f'PASS {manifest.relative_to(R)} ({count} entries)',flush=True)

def run(*args,cwd=R,env=None):
    subprocess.run([sys.executable,*map(str,args)],cwd=cwd,env=env,check=True)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--full-compression',action='store_true');p.add_argument('--workers',type=int,default=3);a=p.parse_args();check(a.workers>0,'workers must be positive')
    hashes(R/'dataset/SHA256SUMS',R/'dataset');hashes(R/'rgsa/SHA256SUMS',R/'rgsa');hashes(R/'provenance/benchmark_sources.sha256',R);hashes(R/'provenance/complexity.sha256',R)
    alias=json.loads((R/'provenance/source_deduplication.json').read_text());
    for rec in alias['aliases']:
        x,y=R/rec['alias'],R/rec['canonical'];check(x.is_symlink() and x.resolve()==y.resolve() and hashlib.sha256(x.read_bytes()).hexdigest()==rec['sha256'],'Source alias mismatch: '+rec['alias'])
    print(f"PASS {len(alias['aliases'])} canonical source aliases",flush=True)
    run(R/'benchmark/verify_benchmark.py');env=os.environ.copy();env['PYTHONPATH']=str(R/'benchmark')+os.pathsep+env.get('PYTHONPATH','');run('-m','unittest','discover','-s','benchmark/tests','-p','test*.py',env=env)
    run('-m','unittest','discover','-s','tests','-p','test*.py',cwd=R/'rgsa');run(R/'scripts/reproduce_metrics.py')
    with tempfile.TemporaryDirectory(prefix='thesis-verify-') as td:
        work=pathlib.Path(td);run(R/'rgsa/rgsa.py','audit','--dry-run','--out',work/'dry_run');hashes(R/'provenance/initial_joint_requests.sha256',work/'dry_run')
        if a.full_compression:
            out=work/'compression';run(R/'rgsa/compress_graph.py','--rgsa',R/'rgsa','--baseline-audit',R/'dataset/private/benchmark/reference_behavior_audit_v3.zip','--out',out,'--workers',a.workers)
            saved=R/'rgsa/compression_v5';n=0
            for name in ['graphs','private']:
                expected={p.name for p in (saved/name).glob('*.json')};actual={p.name for p in (out/name).glob('*.json')};check(expected==actual,'Compression model inventory differs: '+name)
                for f in sorted(expected):
                    check(json.loads((saved/name/f).read_text())==json.loads((out/name/f).read_text()),'Compression JSON mismatch: '+f);n+=1
            check(json.loads((saved/'summary.json').read_text())==json.loads((out/'summary.json').read_text()),'Compression summary differs')
            print(f'PASS {n} reconstructed graph/provenance artifacts and summary',flush=True)
    print('All requested offline research-package checks passed.',flush=True)
if __name__=='__main__':main()
