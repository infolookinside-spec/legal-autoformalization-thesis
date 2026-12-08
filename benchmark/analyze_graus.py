#!/usr/bin/env python3
"""Produce ONE FEEL/DMN construct inventory directly from the original Graus ZIP.

Requirements: Python 3.9+, lxml (`pip install lxml`), Node.js + npm (run `npm install`
in this script's folder). Node.js handles FEEL grammar; Python handles XML and totals.

Run: python analyze_graus.py legal-text-to-decision-model-main.zip constructs.csv

Output columns:
    construct    normalized FEEL/DMN construct name
    occurrences  number of occurrences (one expression may contribute several)
    models       distinct source XML models using that construct
    tables       distinct decision tables using that construct

The script deliberately does NOT produce intermediate manifests, ASTs or logs.
Syntactic inventory only: this is NOT FEEL semantic validation or DMN conformance.
"""
import argparse
from collections import Counter, defaultdict
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

from lxml import etree


def local(tag):
    """Strip an XML namespace prefix without relying on a specific DMN version."""
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def source_models(zip_path):
    """Yield original XML bytes from ZIP's source_models directory, in sorted order."""
    with zipfile.ZipFile(zip_path) as archive:
        names = sorted(n for n in archive.namelist()
                       if '/source_models/' in n and n.lower().endswith('.xml'))
        if not names:
            raise ValueError('ZIP contains no source_models/*.xml files')
        for name in names:
            yield Path(name).stem, archive.read(name)


def extract(zip_path):
    """Collect FEEL tests/outputs, declared symbol names and DMN hit policies.

    DMN inputExpression usually contains an input symbol name in this corpus.
    We validate exact model-local name matches before attempting grammar parsing;
    an identifier such as `Artikel 2.15f` is not arithmetic or a syntax error.
    """
    expressions, policies = [], []
    n_models = n_tables = 0
    for model, data in source_models(zip_path):
        n_models += 1
        # Some source files have nonstandard namespace placeholders. Recover XML
        # without fetching external entities; source content is never modified.
        parser = etree.XMLParser(recover=True, no_network=True,
                                 resolve_entities=False, huge_tree=True)
        root = etree.parse(io.BytesIO(data), parser).getroot()
        if root is None:
            raise ValueError(f'Cannot parse XML model {model}')
        symbols = {el.get('name') for el in root.iter()
                   if local(el.tag) in {'decision', 'inputData', 'variable'}
                   and el.get('name') is not None}
        model_tables = {}
        for decision in root:
            if local(decision.tag) != 'decision':
                continue
            for table in decision:
                if local(table.tag) != 'decisionTable':
                    continue
                tid = table.get('id', '')
                if not tid or tid in model_tables:
                    raise ValueError(f'Missing/duplicate decisionTable id in {model}: {tid!r}')
                model_tables[tid] = True
                n_tables += 1
                policies.append((model, tid, 'hit_policy.' + table.get('hitPolicy', 'UNIQUE').upper()))
                if table.get('aggregation'):
                    policies.append((model, tid, 'hit_policy.aggregation.' + table.get('aggregation').upper()))
        # Count EVERY <text> with the same XML iteration order used in earlier audits.
        for i, elem in enumerate((e for e in root.iter() if local(e.tag) == 'text'), 1):
            parent = elem.getparent()
            role = local(parent.tag) if parent is not None else ''
            text = ''.join(elem.itertext())
            table_ancestor = parent
            while table_ancestor is not None and local(table_ancestor.tag) != 'decisionTable':
                table_ancestor = table_ancestor.getparent()
            tid = table_ancestor.get('id', '') if table_ancestor is not None else ''
            eid = f'{model}:text:{i}'
            if role not in {'inputExpression', 'inputEntry', 'outputEntry'}:
                raise ValueError(f'Unexpected <text> role in {eid}: {role}')
            if tid not in model_tables:
                raise ValueError(f'Expression outside recognized table: {eid}')
            # Keep inputs as references if their complete text exactly matches
            # a declared symbol. This applies to ALL 4,045 inputExpression cells.
            if role == 'inputExpression':
                if text not in symbols:
                    raise ValueError(f'Input symbol not declared: {eid} {text!r}')
                grammar = 'Reference'
            else:
                grammar = 'UnaryTests' if role == 'inputEntry' else 'Expression'
            expressions.append({'id': eid, 'model': model, 'table': tid,
                                'role': role, 'grammar': grammar, 'text': text})
    return expressions, policies, n_models, n_tables


def classify(expressions, policies, node_script):
    """Call Lezer in-process through a streaming JSONL protocol; no temp files."""
    totals = Counter()
    model_sets = defaultdict(set)
    table_sets = defaultdict(set)

    def add(kind, model, table, amount=1):
        totals[kind] += amount
        model_sets[kind].add(model)
        table_sets[kind].add((model, table))

    # DMN hit policies are XML attributes, not FEEL AST nodes.
    for model, table, kind in policies:
        add(kind, model, table)

    # Symbol references are not parsed as arithmetic or function calls.
    to_parse = []
    for expr in expressions:
        if expr['grammar'] == 'Reference':
            add('reference.input_symbol', expr['model'], expr['table'])
        else:
            to_parse.append(expr)

    cmd = ['node', str(node_script)]
    try:
        # The entire set is sent in one invocation: substantially faster than
        # launching a separate Node process for each expression.
        proc = subprocess.run(cmd, input=''.join(json.dumps(r, ensure_ascii=False)+'\n'
                                              for r in to_parse), text=True,
                              encoding='utf-8', capture_output=True, check=False)
    except FileNotFoundError as exc:
        raise RuntimeError('Node.js was not found. Install Node.js 20+ first.') from exc
    if proc.returncode:
        raise RuntimeError('FEEL parser failed:\n' + proc.stderr[-3500:])
    lines = proc.stdout.splitlines()
    if len(lines) != len(to_parse):
        raise RuntimeError(f'FEEL response count mismatch: {len(lines)} vs {len(to_parse)}')
    failures = []
    for source, line in zip(to_parse, lines):
        result = json.loads(line)
        if result.get('id') != source['id']:
            raise RuntimeError('FEEL parser returned results in unexpected order')
        if result.get('error'):
            failures.append((source['id'], result['error'], source['text']))
            continue
        for kind, amount in result.get('constructs', {}).items():
            add(kind, source['model'], source['table'], int(amount))
    if failures:
        examples = '\n'.join(f'{eid}: {why}: {text[:110]!r}'
                             for eid, why, text in failures[:8])
        raise RuntimeError(f'{len(failures)} FEEL parsing errors; CSV not written.\n{examples}')
    return totals, model_sets, table_sets


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('source_zip', type=Path, help='Original Graus repository ZIP')
    ap.add_argument('output_csv', nargs='?', type=Path, default=Path('constructs.csv'))
    args = ap.parse_args()
    js = Path(__file__).with_name('feel_constructs.mjs')
    if not js.is_file():
        ap.error(f'Missing helper next to Python script: {js.name}')
    expressions, policies, models, tables = extract(args.source_zip)
    totals, msets, tsets = classify(expressions, policies, js)
    # Expected counts are reproducibility checks for THIS Graus archive only.
    if (models, tables, len(expressions)) != (98, 2759, 24749):
        print(f'Note: source differs from studied corpus: {models} models, '
              f'{tables} tables, {len(expressions)} expressions.', file=sys.stderr)
    args.output_csv.parent.mkdir(parents=True, exist_ok=True)
    with args.output_csv.open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow(['construct', 'occurrences', 'models', 'tables'])
        for kind in sorted(totals):
            writer.writerow([kind, totals[kind], len(msets[kind]), len(tsets[kind])])
    print(f'{models} models, {tables} tables, {len(expressions)} XML text expressions')
    print(f'{len(totals)} categories, {sum(totals.values())} occurrences')
    print(f'Saved: {args.output_csv}')


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as err:
        sys.exit(f'ERROR: {err}')
