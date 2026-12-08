#!/usr/bin/env python3
"""FEEL-preserving decision-table XML -> Graus-style JSON converter.

Preserves FEEL expressions for the executor rather than trying to interpret them.
Produces Graus-style graph JSON but introduces explicit tagged cell values:
  input condition: {"kind": "unary_tests", "feel": <source FEEL>}
  output expression: {"kind": "feel_expression", "feel": <source FEEL>}
The wildcard input-entry `-` is preserved as a tagged FEEL unary test.

IMPORTANT: the original Graus executor does not understand these tags. Update
its FEEL evaluation before using these JSON models for behavioral evaluation.
This converter supports decisionTable-based models (not arbitrary DMN boxed expressions).
"""
from __future__ import annotations

import argparse
import json
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from collections import Counter
from structural_checks import check_structure, verify_integrity


def local(tag: str) -> str:
    """Get a local XML name, independent of DMN namespace version."""
    return tag.rsplit('}', 1)[-1]


def children(element, name):
    return [el for el in element if local(el.tag) == name]


def first(element, name):
    return next(iter(children(element, name)), None) if element is not None else None


def text_of(element):
    """Preserve FEEL text (strip only surrounding layout whitespace)."""
    return ''.join(element.itertext()).strip() if element is not None else ''


def feel_in(entry):
    txt = text_of(first(entry, 'text'))
    # Preserve wildcard and even empty entries verbatim. Do not silently
    # equate an empty inputEntry with FEEL null or unrestricted input.
    return {'kind': 'unary_tests', 'feel': txt}


def feel_out(entry):
    txt = text_of(first(entry, 'text'))
    # Empty output is not the same thing as FEEL null.
    if txt == '':
        return {'kind': 'empty_output'}
    return {'kind': 'feel_expression', 'feel': txt}


def convert(xml_bytes: bytes, filename: str = 'model.xml'):
    # Some original Graus source models contain a literal namespace placeholder.
    data = xml_bytes.decode('utf-8-sig').replace('${oin}', 'oin')
    root = ET.fromstring(data)
    decisions = [e for e in root.iter() if local(e.tag) == 'decision']
    input_data = [e for e in root.iter() if local(e.tag) == 'inputData']
    decisions_by_xml_id = {d.get('id'): d.get('name') or d.get('id') for d in decisions}
    inputs_by_xml_id = {}
    external = []
    for i in input_data:
        variable = first(i, 'variable')
        name = ((variable.get('name') if variable is not None else None)
                or i.get('name') or i.get('id'))
        inputs_by_xml_id[i.get('id')] = name
        ref = variable.get('typeRef', 'string') if variable is not None else 'string'
        external.append({'id': name, 'type': ref, 'domain': []})

    nodes = []
    edges = []
    warnings = []
    for dec in decisions:
        name = dec.get('name') or dec.get('id')
        for ir in children(dec, 'informationRequirement'):
            for child_name, lookup in [('requiredDecision', decisions_by_xml_id),
                                       ('requiredInput', inputs_by_xml_id)]:
                dependency = first(ir, child_name)
                if dependency is not None:
                    src_ref = dependency.get('href', '').lstrip('#')
                    edges.append([lookup.get(src_ref, src_ref), name])

        table = first(dec, 'decisionTable')
        if table is None:
            raise ValueError(f'{filename}: decision {name!r} is not a decisionTable; ' +
                             'this converter does not support other DMN decision expressions')
        inputs = []
        input_columns = []
        for col in children(table, 'input'):
            expression = first(col, 'inputExpression')
            txt = text_of(first(expression, 'text'))
            if txt in inputs:
                raise ValueError(f'{filename}: decision {name!r}: duplicated input expression {txt!r}')
            inputs.append(txt)
            input_columns.append({'expression': txt, 'typeRef': expression.get('typeRef') if expression is not None else None, 'id': col.get('id')})
            if not txt:
                warnings.append(f'{name}: empty inputExpression')

        output_defs = []
        for output in children(table, 'output'):
            output_defs.append({'name': output.get('name'),
                                'typeRef': output.get('typeRef'),
                                'id': output.get('id')})

        logic = []
        for index, rule in enumerate(children(table, 'rule'), 1):
            entries = children(rule, 'inputEntry')
            outputs = children(rule, 'outputEntry')
            if len(entries) != len(inputs):
                raise ValueError(f'{filename}: {name}: rule {index}: '
                                 f'{len(entries)} input entries for {len(inputs)} columns')
            if output_defs and len(outputs) != len(output_defs):
                raise ValueError(f'{filename}: {name}: rule {index}: '
                                 f'{len(outputs)} outputs for {len(output_defs)} columns')
            when = {}
            for column, entry in zip(inputs, entries):
                when[column] = feel_in(entry)
            values = [feel_out(e) for e in outputs]
            value = values[0] if len(values) == 1 else values
            logic.append({'when': when, 'then': {'value': value}, 'rule_id': rule.get('id')})

        nodes.append({'id': name,
                      'inputs': inputs,
                      'input_columns': input_columns,
                      'hit_policy': table.get('hitPolicy', 'UNIQUE'),
                      'aggregation': table.get('aggregation'),
                      'output_columns': output_defs,
                      'logic': logic})

    names = {n['id'] for n in nodes}
    used_as_dependency = {source for source, target in edges if source in names}
    sinks = [n['id'] for n in nodes if n['id'] not in used_as_dependency]
    stem = Path(filename).stem
    prefix = stem.split(' - ', 1)[0]
    candidates = [name for name in sinks if prefix in name]
    top = (candidates[0] if len(candidates) == 1 else
           sinks[0] if len(sinks) == 1 else None)
    if top is None and len(sinks) > 1:
        warnings.append('multiple sink decisions; top_node not selected')

    return {'type': prefix.replace(' ', '_'), 'top_node': top,
            'external_variables': external, 'nodes': nodes, 'edges': edges,
            'conversion_warnings': warnings}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source', help='DMN XML file, directory, or repository ZIP')
    ap.add_argument('output', nargs='?', help='Output directory; optional when --check-only')
    ap.add_argument('--check-only', action='store_true', help='Report XML structural eligibility without producing JSON')
    ap.add_argument('--report', help='Write JSON report with per-model eligibility and integrity')
    ap.add_argument('--profile', help='Executor capability profile JSON')
    ap.add_argument('--strict', action='store_true', help='Also reject conversion warnings and missing top_node')
    args = ap.parse_args()
    if not args.check_only and not args.output: ap.error('output is required unless --check-only')
    profile = json.loads(Path(args.profile).read_text(encoding='utf-8')) if args.profile else {}
    source = Path(args.source)
    if source.suffix.lower() == '.zip':
        with zipfile.ZipFile(source) as archive:
            all_xml = [name for name in archive.namelist() if name.lower().endswith(('.xml', '.dmn'))]
            selected = [name for name in all_xml if '/source_models/' in '/' + name]
            selected = selected or all_xml
            items = [(name, archive.read(name)) for name in selected]
    elif source.is_file():
        items = [(source.name, source.read_bytes())]
    else:
        files = sorted(p for p in source.rglob('*') if p.suffix.lower() in ('.xml', '.dmn'))
        selected = [p for p in files if 'source_models' in p.parts]
        items = [(str(p.relative_to(source)), p.read_bytes()) for p in (selected or files)]
    if not items: raise SystemExit('No DMN XML files found')
    output = Path(args.output) if args.output else None
    if output and not args.check_only: output.mkdir(parents=True, exist_ok=True)
    records = []
    total_tables = total_rules = 0
    hits = Counter()
    for filename, body in items:
        record = check_structure(body, filename, profile)
        if record['status'] == 'ELIGIBLE' and not args.check_only:
            try:
                model = convert(body, filename)
                integrity = verify_integrity(body, model, filename)
                record['integrity'] = integrity
                if integrity['status'] != 'PASS':
                    record['status'] = 'CONVERSION_FAILURE'
                    record['reasons'].extend(integrity['reasons'])
                if args.strict and (model['conversion_warnings'] or model['top_node'] is None):
                    record['status'] = 'CONVERSION_FAILURE'
                    record['reasons'].append({'code': 'STRICT_CONVERSION_WARNING', 'location': '/',
                                               'message': str(model['conversion_warnings'] or 'Missing top_node')})
                if record['status'] == 'ELIGIBLE':
                    # Retain relative directory structure to avoid filename collisions.
                    dest = output / Path(filename).with_suffix('.json')
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if dest.exists(): raise FileExistsError(f'Output filename collision: {dest}')
                    dest.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding='utf-8')
                    total_tables += len(model['nodes'])
                    total_rules += sum(len(n['logic']) for n in model['nodes'])
                    hits.update(n['hit_policy'] for n in model['nodes'])
            except Exception as exc:
                record['status'] = 'CONVERSION_FAILURE'
                record['reasons'].append({'code': 'CONVERSION_EXCEPTION', 'location': '/', 'message': str(exc)})
        records.append(record)
    counts = Counter(r['status'] for r in records)
    summary = {'files': len(records), 'statuses': dict(counts), 'tables_written': total_tables,
               'rules_written': total_rules, 'hit_policies': dict(hits), 'results': records}
    if args.report:
        dest = Path(args.report); dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Models: {len(records)}; statuses: {dict(counts)}')
    if not args.check_only: print(f'Tables: {total_tables}; rules: {total_rules}; hit policies: {dict(hits)}')
    if args.report: print('Report:', args.report)
    if counts.get('CONVERSION_FAILURE') or counts.get('MALFORMED_XML'):
        raise SystemExit(2)
    if counts.get('OUT_OF_SCOPE') and len(records) == 1: raise SystemExit(3)


if __name__ == '__main__':
    main()
