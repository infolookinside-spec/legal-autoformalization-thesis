#!/usr/bin/env python3
"""Shared per-row Drools vs. Graus JSON/FEEL comparison semantics.

Only a scalar returned by the reference for a COLLECT table without aggregation is
wrapped as a singleton list. The raw result is always included in the report.
COLLECT lists compare as multisets (duplicate-preserving, order-independent).
"""
from collections import Counter
import hashlib
from pathlib import Path
import zipfile

from convert_dmn import convert
from dmn_executor import DMNExecutor


def normalize_reference(value, node):
    if node.get('hit_policy', 'UNIQUE').upper() == 'COLLECT' and not node.get('aggregation'):
        return value if isinstance(value, list) else [value]
    return value


def canonical(value):
    # JSON values are compared strictly by type (bool != 1), with stable object key order.
    if value is None:
        return ('null',)
    if isinstance(value, bool):
        return ('bool', value)
    if isinstance(value, (int, float)):
        return ('number', value)
    if isinstance(value, str):
        return ('string', value)
    if isinstance(value, list):
        return ('list', tuple(canonical(v) for v in value))
    if isinstance(value, dict):
        return ('object', tuple(sorted((str(k), canonical(v)) for k, v in value.items())))
    raise TypeError('Unsupported JSON value: ' + type(value).__name__)


def values_equal(expected, actual, node):
    if node.get('hit_policy', 'UNIQUE').upper() == 'COLLECT' and not node.get('aggregation'):
        if not isinstance(expected, list) or not isinstance(actual, list):
            return False
        return Counter(canonical(x) for x in expected) == Counter(canonical(x) for x in actual)
    return canonical(expected) == canonical(actual)


def read_corpus(zip_path, requested):
    result = {}
    with zipfile.ZipFile(zip_path) as z:
        paths = {}
        for name in z.namelist():
            if '/source_models/' in name and name.lower().endswith(('.xml', '.dmn')):
                base = Path(name).name
                if base in paths:
                    raise ValueError(f'Duplicate XML basename: {base}')
                paths[base] = name
        for name in requested:
            if name not in paths:
                raise ValueError(f'Model not found in corpus: {name}')
            xml = z.read(paths[name])
            result[name] = (convert(xml, name), hashlib.sha256(xml).hexdigest())
    return result


def compare_row(row, model, sha):
    output = {'model': row['model'], 'case_id': row.get('case_id'),
              'kind': row.get('kind'), 'inputs': row.get('inputs')}
    if row.get('sha256') != sha:
        output.update(status='SOURCE_HASH_MISMATCH', expected_sha256=sha, reported_sha256=row.get('sha256'))
        return output
    ref = row.get('reference', {})
    if ref.get('status') != 'OK' or ref.get('has_errors'):
        output.update(status='INVALID_REFERENCE', reference_status=ref.get('status'),
                      reference_has_errors=ref.get('has_errors'),
                      evaluation_messages=ref.get('evaluation_messages', []))
        return output
    expected_decisions = ref.get('decisions')
    if not isinstance(expected_decisions, dict):
        output.update(status='INVALID_REFERENCE', reason='Missing decisions object')
        return output
    nodes = {node['id']: node for node in model['nodes']}
    exe = DMNExecutor(model)
    comparisons = []
    for name, node in nodes.items():
        expected = expected_decisions.get(name)
        if expected is None:
            comparisons.append({'decision': name, 'status': 'REFERENCE_MISSING_DECISION'})
            continue
        if expected.get('status') != 'SUCCEEDED':
            comparisons.append({'decision': name, 'status': 'REFERENCE_DECISION_NOT_SUCCEEDED',
                                'reference_decision_status': expected.get('status')})
            continue
        raw = expected.get('value')
        norm = normalize_reference(raw, node)
        record = {'decision': name, 'hit_policy': node.get('hit_policy', 'UNIQUE'),
                  'aggregation': node.get('aggregation'), 'raw_reference': raw,
                  'normalized_reference': norm,
                  'normalization_applied': canonical(raw) != canonical(norm)}
        try:
            actual = exe.evaluate(row['inputs'], output_node=name)
            record['json_result'] = actual
            record['status'] = 'MATCH' if values_equal(norm, actual, node) else 'MISMATCH'
        except Exception as exc:
            record['status'] = 'EXECUTOR_ERROR'
            record['error_type'] = type(exc).__name__
            record['error'] = str(exc)
        comparisons.append(record)
    extra = sorted(set(expected_decisions) - set(nodes))
    for name in extra:
        comparisons.append({'decision': name, 'status': 'EXTRA_REFERENCE_DECISION',
                            'raw_reference': expected_decisions[name].get('value')})
    counts = Counter(r['status'] for r in comparisons)
    output['status'] = 'MATCH' if counts.get('MATCH') == len(nodes) and not extra else 'DIFFERENCE'
    output['decision_counts'] = dict(counts)
    output['top_node'] = model.get('top_node')
    output['top_comparison'] = next((r for r in comparisons if r['decision'] == model.get('top_node')), None)
    output['decisions'] = comparisons
    return output
