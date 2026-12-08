#!/usr/bin/env python3
"""Regenerate all complexity measures without modifying the frozen reference results."""
import argparse
import csv
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / 'complexity'
EXPECTED = CODE / 'results'
CORPUS = ROOT / 'dataset/private/rgsa_formalization_inputs_v5122_human_approved.zip'


def run(script, *args):
    subprocess.run([sys.executable, str(CODE / script), *map(str, args)], check=True)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def records(path):
    if path.suffix == '.json':
        return json.loads(path.read_text(encoding='utf-8'))
    with path.open(newline='', encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))


def compare(expected, actual):
    require(actual.is_file(), f'Missing regenerated artifact: {actual}')
    identical = expected.read_bytes() == actual.read_bytes()
    require(identical or records(expected) == records(actual), f'Baseline mismatch: {expected}')
    print(f'PASS {expected.relative_to(CODE)} ({"byte-identical" if identical else "identical records"})', flush=True)
    return identical


def verify_corpus():
    public = ROOT / 'dataset/formalization_inputs'
    expected = {p.relative_to(public).as_posix() for p in (public / 'models').glob('*/*.json')}
    with zipfile.ZipFile(CORPUS) as archive:
        names = [name for name in archive.namelist() if name.startswith('models/') and name.endswith('.json')]
        require(len(names) == len(expected) == 243 and set(names) == expected,
                'Frozen ZIP and exposed model artifacts differ in coverage')
        for name in sorted(names):
            require(archive.read(name) == (public / name).read_bytes(), f'Frozen ZIP mismatch: {name}')
    print('PASS 243 frozen model JSON files match original archive', flush=True)


def reproduce(out):
    verify_corpus()
    out = out.resolve()
    require(not out.exists() or not any(out.iterdir()), f'Use an empty output directory: {out}')
    out.mkdir(parents=True, exist_ok=True)
    run('source_metrics.py', '--out', out / 'source')
    run('full_task.py', '--source-metrics', out / 'source/model_metrics.csv', '--out', out / 'task')
    run('sic.py', '--metrics', out / 'task/full_task_metrics.csv', '--out', out / 'sic')
    compare(CODE / 'inputs/metadata.json', out / 'source/metadata.json')
    checked = 0
    identical = 0
    for stage in ('source', 'task', 'sic'):
        files = {p.name for p in (EXPECTED / stage).iterdir() if p.is_file()}
        outputs = {p.name for p in (out / stage).iterdir() if p.is_file()}
        if stage == 'source':
            outputs.discard('metadata.json')
        require(files == outputs, f'Result inventory differs: {stage}')
        for name in sorted(files):
            identical += compare(EXPECTED / stage / name, out / stage / name)
            checked += 1
    require(checked == 18, 'Incomplete result verification')
    print(f'All {checked} metric outputs verified ({identical} byte-identical); metadata reconstructed.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='Retain regenerated files in a new, empty directory')
    args = parser.parse_args()
    if args.out:
        reproduce(args.out)
    else:
        with tempfile.TemporaryDirectory(prefix='thesis-metrics-') as tmp:
            reproduce(Path(tmp))


if __name__ == '__main__':
    main()
