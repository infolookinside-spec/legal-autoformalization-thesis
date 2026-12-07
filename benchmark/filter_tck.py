#!/usr/bin/env python3
"""Pre-execution eligibility selection for official DMN TCK suites.

Pipeline: source XML structural gate -> conversion and independent integrity
-> JSON Schema/Lezer/capability validator -> TCK case/value/interface gate.
NEVER executes test cases or filters by expected-vs-actual outcomes.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path, PurePosixPath

from convert_dmn import convert
from structural_checks import check_structure, verify_integrity
from validate_json_feel import validate

XSI = 'http://www.w3.org/2001/XMLSchema-instance'
SUPPORTED_TYPES = {'string', 'boolean', 'number', 'integer', 'long', 'double', 'decimal'}


def local(q):
    return q.rsplit('}', 1)[-1]


def ch(el, tag):
    return [e for e in el if local(e.tag) == tag]


def reason(code, message, location=''):
    return {'code': code, 'location': location, 'message': message}


def load_source(path):
    """Read a checked-out TCK TestCases folder, or official repository zip.
    Retain only entries below TestCases/ (not TestExamples/TestResults).
    """
    path = Path(path)
    if path.is_file() and path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if not n.endswith('/')]
            result = {}
            for name in names:
                parts = PurePosixPath(name).parts
                if 'TestCases' not in parts or not name.lower().endswith(('.xml', '.dmn')):
                    continue
                at = parts.index('TestCases')
                rel = PurePosixPath(*parts[at+1:])
                if len(rel.parts) >= 3: result[str(rel)] = archive.read(name)
            return result
    root = path / 'TestCases' if (path / 'TestCases').is_dir() else path
    if not root.is_dir(): raise ValueError('Expected a TCK ZIP or TestCases directory')
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob('*') if p.is_file() and p.suffix.lower() in ('.xml', '.dmn')}


def parse_xml(data):
    return ET.fromstring(data.decode('utf-8-sig'))


def is_test_xml(root):
    return local(root.tag) == 'testCases'


def typed_name(el, declared=None):
    xsi_type = el.attrib.get(f'{{{XSI}}}type') or el.attrib.get('type')
    v = (xsi_type or declared or '').split(':')[-1].lower()
    return {'int': 'integer', 'float': 'double', 'bool': 'boolean'}.get(v, v)


def check_value(container, declared=None):
    """Fail closed for opaque/nested structures and missing types.
    Flat typed lists are permitted for input variables, provided all items
    have explicit or inferable primitive types. Do not interpret TCK values
    by attempting to execute any FEEL code.
    """
    if container is None: return 'MISSING_VALUE'
    if container.attrib.get(f'{{{XSI}}}nil') == 'true': return None
    known = {'value', 'list', 'component', 'extensionElements'}
    if any(local(c.tag) not in known for c in container): return 'UNKNOWN_VALUE_SHAPE'
    if ch(container, 'component') or ch(container, 'extensionElements'):
        return 'COMPLEX_VALUE_UNSUPPORTED'
    vals, lists = ch(container, 'value'), ch(container, 'list')
    if len(vals) + len(lists) != 1: return 'MISSING_OR_AMBIGUOUS_VALUE'
    if vals:
        v = vals[0]
        if len(v) or v.attrib.get(f'{{{XSI}}}nil') == 'true':
            return 'COMPLEX_VALUE_UNSUPPORTED' if len(v) else None
        dtype = typed_name(v, declared or typed_name(container))
        if dtype not in SUPPORTED_TYPES: return 'UNSUPPORTED_OR_UNTYPED_SCALAR'
        raw = (v.text or '').strip()
        if dtype == 'boolean' and raw not in ('true', 'false', '1', '0'):
            return 'INVALID_BOOLEAN'
        if dtype in {'number', 'integer', 'long', 'double', 'decimal'}:
            try:
                if not raw or not float(raw) == float(raw) or float(raw) in (float('inf'), -float('inf')):
                    return 'NONFINITE_OR_INVALID_NUMBER'
            except ValueError: return 'NONFINITE_OR_INVALID_NUMBER'
        return None
    seq = lists[0]
    if seq.attrib.get(f'{{{XSI}}}nil') == 'true': return None
    if any(local(e.tag) != 'item' for e in seq): return 'UNKNOWN_LIST_SHAPE'
    if any(ch(e, 'list') or ch(e, 'component') for e in seq): return 'NESTED_COLLECTION_UNSUPPORTED'
    for i, item in enumerate(ch(seq, 'item')):
        err = check_value(item)
        if err: return f'LIST_ITEM_{i}_{err}'
    return None


def xml_type_from_node(model, name, is_output=False):
    if not is_output:
        for inp in model.get('external_variables', []):
            if inp['id'] == name: return inp.get('type')
    else:
        for node in model['nodes']:
            if node['id'] == name:
                cols = node.get('output_columns', [])
                return cols[0].get('typeRef') if len(cols) == 1 else None
    return None


def check_case(case, model):
    issues = []
    cid = case.get('id') or case.get('name') or 'unnamed'
    if case.get('type', 'decision') != 'decision' or case.get('invocableName'):
        issues.append(reason('UNSUPPORTED_TEST_CASE_KIND', 'Only decision test cases supported'))
    if case.get('namespace'):
        issues.append(reason('CROSS_NAMESPACE_TEST', 'Qualified test case namespace unsupported'))
    externals = {v['id'] for v in model['external_variables']}
    decisions = {n['id'] for n in model['nodes']}
    nodes = ch(case, 'inputNode')
    outputs = ch(case, 'resultNode')
    if not outputs: issues.append(reason('NO_RESULT_NODE', 'No expected decision result'))
    seen_inputs, seen_outputs = set(), set()
    for node in nodes:
        name = node.get('name', '')
        if name in seen_inputs: issues.append(reason('DUPLICATE_INPUT', name))
        seen_inputs.add(name)
        if name not in externals: issues.append(reason('UNKNOWN_INPUT', name))
        if node.get('namespace'): issues.append(reason('QUALIFIED_INPUT', name))
        err = check_value(node, xml_type_from_node(model, name))
        if err: issues.append(reason('UNSUPPORTED_INPUT_VALUE', f'{name}: {err}'))
    # Missing inputs are not assumed to be null: coverage and defaults are
    # model-specific; exclude until explicit input binding behavior is verified.
    for missing in sorted(externals - seen_inputs):
        issues.append(reason('MISSING_INPUT', missing))
    for node in outputs:
        name = node.get('name', '')
        if name in seen_outputs: issues.append(reason('DUPLICATE_RESULT', name))
        seen_outputs.add(name)
        if name not in decisions: issues.append(reason('UNKNOWN_RESULT_DECISION', name))
        if node.get('namespace'): issues.append(reason('QUALIFIED_RESULT', name))
        if node.get('errorResult', 'false').lower() in ('true', '1'):
            issues.append(reason('EXPECTED_ERROR_RESULT', name))
        expected = ch(node, 'expected')
        if len(expected) != 1:
            issues.append(reason('MISSING_EXPECTED_VALUE', name))
        else:
            err = check_value(expected[0], xml_type_from_node(model, name, True))
            if err: issues.append(reason('UNSUPPORTED_EXPECTED_VALUE', f'{name}: {err}'))
    if any(local(x.tag) not in {'description', 'inputNode', 'resultNode', 'extensionElements'} for x in case):
        issues.append(reason('UNSUPPORTED_CASE_FIELD', cid))
    if ch(case, 'extensionElements'): issues.append(reason('TEST_CASE_EXTENSIONS', cid))
    return issues


def build_report(source, profile, validator_script, node_command='node'):
    entries = load_source(source)
    bydir = {}
    for name, content in entries.items():
        bydir.setdefault(str(PurePosixPath(name).parent), []).append((name, content))
    report = {'source': str(source), 'profile': profile.get('profile_id'),
              'selection_rule': 'static capabilities only; no test execution',
              'suites': [], 'summary': {}}
    for directory, items in sorted(bydir.items()):
        # Exclude standalone schema XML and other non-suites.
        tests, models, broken = [], [], []
        for name, body in items:
            try: root = parse_xml(body)
            except Exception as exc:
                broken.append((name, str(exc))); continue
            if is_test_xml(root): tests.append((name, body, root))
            elif local(root.tag) == 'definitions': models.append((name, body, root))
        if not tests: continue
        for filename, data, tree in tests:
            suite = {'suite': directory, 'tests_file': filename, 'model_file': None,
                     'model_status': 'OUT_OF_SCOPE', 'model_reasons': [],
                     'cases': [], 'expression_count': 0}
            # The official convention uses a modelName element; accept only
            # unambiguous direct mappings within the suite directory.
            names = [(x.text or '').strip() for x in ch(tree, 'modelName')]
            matching = models
            if names and names[0] and len(models) > 1:
                stem = Path(names[0]).stem
                matching = [m for m in models if Path(m[0]).stem == stem]
            if len(matching) != 1:
                suite['model_reasons'].append(reason('AMBIGUOUS_MODEL_PAIR',
                    f'Matched {len(matching)} DMN model files for modelName={names!r}'))
            else:
                model_file, xml, _ = matching[0]
                suite['model_file'] = model_file
                structural = check_structure(xml, model_file, profile)
                suite['model_status'] = structural['status']
                suite['model_reasons'] += structural['reasons']
                if structural.get('extension_elements', 0) and suite['model_status'] == 'ELIGIBLE':
                    # Vendor-specific extensions may influence semantics; no a
                    # priori proof that they are merely presentation metadata.
                    suite['model_status'] = 'OUT_OF_SCOPE'
                    suite['model_reasons'].append(reason('UNVERIFIED_VENDOR_EXTENSIONS',
                        f"{structural['extension_elements']} extensionElements blocks"))
                if suite['model_status'] == 'ELIGIBLE':
                    try:
                        model = convert(xml, model_file)
                        integrity = verify_integrity(xml, model, model_file)
                        if integrity['status'] != 'PASS':
                            suite['model_status'] = 'CONVERSION_FAILURE'
                            suite['model_reasons'] += integrity['reasons']
                        elif model.get('conversion_warnings') or model.get('top_node') is None:
                            suite['model_status'] = 'CONVERSION_FAILURE'
                            suite['model_reasons'].append(reason('AMBIGUOUS_CONVERSION',
                                str(model.get('conversion_warnings'))))
                        else:
                            diagnostics, n_expr = validate(model, profile, node_script=validator_script,
                                                           node_command=node_command)
                            suite['expression_count'] = n_expr
                            if any(d['severity'] == 'error' for d in diagnostics):
                                suite['model_status'] = 'VALIDATION_FAILURE'
                                suite['model_reasons'] += diagnostics
                            else:
                                if diagnostics:
                                    suite['model_status'] = 'VALIDATION_FAILURE'
                                    suite['model_reasons'] += diagnostics
                                else:
                                    suite['model_status'] = 'ELIGIBLE'
                    except Exception as exc:
                        # Unexpected failure is never an OUT_OF_SCOPE exclusion.
                        suite['model_status'] = 'INFRASTRUCTURE_FAILURE'
                        suite['model_reasons'].append(reason('PROCESSING_EXCEPTION', repr(exc)))
            unexpected_suite_fields = [local(x.tag) for x in tree if local(x.tag) not in
                {'testCasesName', 'modelName', 'labels', 'testCase'}]
            if unexpected_suite_fields:
                suite['model_status'] = 'OUT_OF_SCOPE'
                suite['model_reasons'].append(reason('UNSUPPORTED_TEST_SUITE_FIELD',
                                                    str(unexpected_suite_fields)))
            for i, case in enumerate(ch(tree, 'testCase'), 1):
                cid = case.get('id') or case.get('name') or f'case-{i:03d}'
                issues = check_case(case, model) if suite['model_status'] == 'ELIGIBLE' else []
                suite['cases'].append({'id': cid, 'index': i, 'status': 'ELIGIBLE' if not issues and suite['model_status'] == 'ELIGIBLE'
                                       else 'OUT_OF_SCOPE' if issues else 'BLOCKED_BY_MODEL',
                                       'reasons': issues})
            report['suites'].append(suite)
    if not report['suites']:
        raise ValueError('No TCK testCases XML suites discovered in supplied path or ZIP')
    totals = Counter(c['status'] for s in report['suites'] for c in s['cases'])
    models = Counter(s['model_status'] for s in report['suites'])
    reasons = Counter(r['code'] for s in report['suites'] for r in s['model_reasons'])
    reasons.update(r['code'] for s in report['suites'] for c in s['cases'] for r in c['reasons'])
    report['summary'] = {'suite_files': len(report['suites']), 'model_statuses': dict(models),
                         'case_statuses': dict(totals), 'reason_counts': dict(reasons),
                         'total_test_cases': sum(totals.values()),
                         'eligible_test_cases': totals['ELIGIBLE']}
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('tck', help='TCK repository ZIP, repository root, or TestCases folder')
    ap.add_argument('--profile', type=Path, default=Path(__file__).with_name('executor_capabilities.json'))
    ap.add_argument('--node-script', type=Path, default=Path(__file__).with_name('feel_ast_check.mjs'))
    ap.add_argument('--node', default='node')
    ap.add_argument('--report', type=Path, default=Path('tck_eligibility_report.json'))
    ap.add_argument('--manifest', type=Path, default=Path('eligible_tck_cases.json'))
    ap.add_argument('--csv', type=Path, default=Path('tck_eligibility.csv'))
    args = ap.parse_args()
    try:
        profile = json.loads(args.profile.read_text(encoding='utf-8'))
        report = build_report(args.tck, profile, args.node_script, args.node)
    except Exception as exc:
        print(f'FATAL: {exc}', file=sys.stderr); return 2
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    cases = [{'suite': s['suite'], 'tests_file': s['tests_file'], 'model_file': s['model_file'],
              'id': c['id'], 'index': c['index']} for s in report['suites'] for c in s['cases'] if c['status'] == 'ELIGIBLE']
    args.manifest.write_text(json.dumps({'profile': profile['profile_id'], 'cases': cases},
                                        ensure_ascii=False, indent=2), encoding='utf-8')
    with args.csv.open('w', newline='', encoding='utf-8') as file:
        writer = csv.DictWriter(file, fieldnames=['suite', 'model_file', 'test_case_id', 'test_case_index',
                                                   'model_status', 'case_status', 'reason_codes'])
        writer.writeheader()
        for suite in report['suites']:
            for case in suite['cases']:
                writer.writerow({'suite': suite['suite'], 'model_file': suite['model_file'],
                                 'test_case_id': case['id'], 'test_case_index': case['index'],
                                 'model_status': suite['model_status'], 'case_status': case['status'],
                                 'reason_codes': ';'.join(sorted(set(r['code'] for r in
                                     suite['model_reasons'] + case['reasons'])))})
    print(json.dumps(report['summary'], ensure_ascii=False, indent=2))
    print(f'Report: {args.report}\nEligible manifest: {args.manifest}')
    return 1 if any(s['model_status'] == 'INFRASTRUCTURE_FAILURE' for s in report['suites']) else 0

if __name__ == '__main__': raise SystemExit(main())
