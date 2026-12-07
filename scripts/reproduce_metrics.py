#!/usr/bin/env python3
import pathlib, tempfile, shutil, subprocess, sys, json, csv
R=pathlib.Path(__file__).resolve().parents[1]
def run(*a): subprocess.run([sys.executable,*map(str,a)],check=True)
def compare(a,b):
    if a.suffix=='.json':
        assert json.loads(a.read_text())==json.loads(b.read_text()),a.name
    else:
        with a.open(newline='',encoding='utf-8-sig') as x,b.open(newline='',encoding='utf-8-sig') as y: assert list(csv.DictReader(x))==list(csv.DictReader(y)),a.name
    print('PASS',a.name)
with tempfile.TemporaryDirectory() as t:
    t=pathlib.Path(t); base=R/'complexity/source_and_task'; work=t/'source_and_task'; shutil.copytree(base,work)
    run(work/'run_all.py','--verify'); run(work/'full_task.py')
    for p in (base/'full_task_results').glob('*.csv'): compare(p,work/'full_task_results'/p.name)
    sic=R/'complexity/sic'; out=t/'sic'; run(sic/'sic.py','--metrics',work/'full_task_results/full_task_metrics.csv','--corpus',work/'inputs/rgsa_formalization_inputs_v5122_human_approved.zip','--out',out)
    for p in out.iterdir(): compare(p,sic/p.name)
print('All metric stages verified.')
