#!/usr/bin/env python3
"""Run exactly one predeclared held-out batch; no automatic continuation."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent

def load(path):
    return json.loads(path.read_text(encoding='utf-8'))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', type=int, choices=range(1,9))
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--list', action='store_true', help='Print selected models without running RGSA')
    args = parser.parse_args()
    plan = load(ROOT/'heldout_batches_v3818.json')
    selected = plan['batches'][args.batch-1]['models']
    models = [r['model_id'] for r in selected]
    print(f'Batch {args.batch:02}: {len(models)} models, {sum(r["mapping_targets"] for r in selected)} projected targets', flush=True)
    for r in selected:
        print(f'  {r["mapping_targets"]:4}  {r["model_id"]}  ({r["subset"]})', flush=True)
    if args.list:
        return 0
    manifest = {r['model_id'] for r in load(ROOT/'prepared/manifest.json')}
    dev = {r['model_id'] for r in load(ROOT/'rgsa_development_set_v1.json')['development_models']}
    all_held = [r['model_id'] for b in plan['batches'] for r in b['models']]
    if (len(manifest)!=81 or len(dev)!=10 or dev!=set(plan['development_models'])
        or len(all_held)!=71 or len(set(all_held))!=71 or set(all_held)!=manifest-dev):
        raise SystemExit('Dataset/development split differs from frozen plan; refusing to run.')
    out = f'runs/v511_heldout{"_dry" if args.dry_run else ""}/batch_{args.batch:02}'
    cmd = [sys.executable,'rgsa.py','audit','--prepared','prepared','--out',out,
           '--model','gpt-6.1-terra','--reviewer-model','gpt-6.1-terra',
           '--workers','10','--rounds','5','--source-rounds','3',
           '--reviewer-source-rounds','2','--adaptation-rounds','5',
           '--cache-mode','explicit','--service-tier','default','--resume']
    for model in models:
        cmd.extend(['--select',model])
    if args.dry_run:
        cmd.append('--dry-run')
    print('Output:',out,flush=True)
    return subprocess.call(cmd,cwd=ROOT)

if __name__=='__main__':
    raise SystemExit(main())
