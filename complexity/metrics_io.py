"""Shared paths and I/O helpers for deterministic complexity measurement."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / 'dataset/private/rgsa_formalization_inputs_v5122_human_approved.zip'
INPUTS = ROOT / 'complexity/inputs'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows):
    with Path(path).open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read_model(archive, model, artifact):
    return json.loads(archive.read(f'models/{model}/{artifact}.json'))


def groups(rows):
    yield 'all', rows
    for split in ('development', 'held-out'):
        yield split, [row for row in rows if row['split'] == split]
