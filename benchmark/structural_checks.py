"""Conservative XML structural gate for the restricted Graus JSON converter.

Only DMN-namespace XML is interpreted; proprietary payloads INSIDE
extensionElements are not interpreted and are outside execution semantics.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter

# DMN 1.1 and 1.3 as found in Graus; additional DMN TCK namespace variants
# require an explicit review before acceptance.
SUPPORTED_NAMESPACES = {
    'http://www.omg.org/spec/DMN/20151101/dmn.xsd',
    'http://www.omg.org/spec/DMN/20180521/MODEL/',
    'https://www.omg.org/spec/DMN/20191111/MODEL/',
    'https://www.omg.org/spec/DMN/20211108/MODEL/',
    'https://www.omg.org/spec/DMN/20230324/MODEL/',
}

CHILDREN = {
 'definitions': {'decision', 'inputData', 'extensionElements', 'description'},
 'decision': {'informationRequirement', 'variable', 'decisionTable', 'extensionElements'},
 'informationRequirement': {'requiredDecision', 'requiredInput'},
 'requiredDecision': set(), 'requiredInput': set(),
 'inputData': {'variable', 'extensionElements'}, 'variable': set(),
 'decisionTable': {'input', 'output', 'rule', 'extensionElements'},
 'input': {'inputExpression', 'extensionElements'},
 'inputExpression': {'text'},
 'output': {'extensionElements'},
 'rule': {'inputEntry', 'outputEntry', 'extensionElements'},
 'inputEntry': {'text', 'extensionElements'},
 'outputEntry': {'text', 'extensionElements'},
 'text': set(), 'description': set(),
 'extensionElements': set(),
}
# Reject unrecognized DMN attributes on interpreted structures rather than
# silently discard semantics. Generic attributes are identifiers/labels only.
GENERIC = {'id', 'name', 'label', 'description'}
# Metadata-only XSI schema location and DMN diagram layout do not affect decisions.
XSI_NS = 'http://www.w3.org/2001/XMLSchema-instance'
ATTRS = {
 'definitions': {'namespace', 'exporter', 'exporterVersion', 'expressionLanguage', 'typeLanguage', 'logoChoice'},
 'decision': set(), 'inputData': set(), 'variable': {'typeRef'},
 'informationRequirement': set(), 'requiredDecision': {'href'}, 'requiredInput': {'href'},
 'decisionTable': {'hitPolicy', 'aggregation', 'outputLabel', 'typeRef', 'preferredOrientation'},
 'input': {'label'}, 'inputExpression': {'typeRef', 'expressionLanguage'},
 'output': {'typeRef', 'label'}, 'rule': set(),
 'inputEntry': {'expressionLanguage'}, 'outputEntry': {'expressionLanguage'},
 'text': set(), 'description': set(), 'extensionElements': set(),
}
LANGUAGES = {'', 'http://www.omg.org/spec/FEEL/20140401', 'https://www.omg.org/spec/DMN/20191111/FEEL/'}


def parts(q):
    return (q[1:].split('}', 1) if q.startswith('{') else ['', q])


def local(q): return parts(q)[1]


def kids(e, name): return [x for x in e if local(x.tag) == name]


def check_structure(xml_bytes, filename='model.xml', profile=None):
    result = {'model': filename, 'status': 'ELIGIBLE', 'reasons': [], 'source_counts': {}, 'extension_elements': 0}
    def issue(code, location, message, status='OUT_OF_SCOPE'):
        result['reasons'].append({'code': code, 'location': location, 'message': message})
        if result['status'] == 'ELIGIBLE': result['status'] = status

    try:
        root = ET.fromstring(xml_bytes.decode('utf-8-sig').replace('${oin}', 'oin'))
    except (ET.ParseError, UnicodeError) as exc:
        issue('MALFORMED_XML', '/', str(exc), 'MALFORMED_XML'); return result
    root_ns, root_name = parts(root.tag)
    if root_name != 'definitions' or root_ns not in SUPPORTED_NAMESPACES:
        issue('UNSUPPORTED_DMN_NAMESPACE', '/', f'Root {root.tag!r} is not in supported DMN namespaces')
        return result
    counts = Counter()
    def walk(el, path):
        ns, tag = parts(el.tag)
        if ns != root_ns:
            issue('FOREIGN_ELEMENT', path, f'Unexpected foreign element {el.tag!r} outside extensionElements'); return
        counts[tag] += 1
        if tag not in CHILDREN:
            issue('UNSUPPORTED_DMN_ELEMENT', path, tag); return
        allowed_attr = ATTRS[tag] | GENERIC
        for a, v in el.attrib.items():
            a_ns, a_name = parts(a)
            if (a_ns == XSI_NS and a_name in {'schemaLocation', 'noNamespaceSchemaLocation'}):
                continue
            # Trisotech TCK examples use a vendor-namespaced logoChoice.
            # It only chooses branding in the diagram; no decision semantics.
            if tag == 'definitions' and a_name == 'logoChoice' and (
                a_ns == '' or a_ns.startswith('http://www.trisotech.com/')
                or a_ns.startswith('https://www.trisotech.com/')
            ):
                continue
            if a_ns not in ('', root_ns) or a_name not in allowed_attr:
                issue('UNSUPPORTED_DMN_ATTRIBUTE', path + '/@' + a_name, f'{tag}.{a_name}={v!r}')
        if tag in {'inputExpression', 'inputEntry', 'outputEntry'}:
            lang = el.get('expressionLanguage', '')
            if lang not in LANGUAGES: issue('UNSUPPORTED_EXPRESSION_LANGUAGE', path, lang)
        if tag == 'extensionElements':
            result['extension_elements'] += 1
            # Explicit scope: nonstandard metadata is not modelled, irrespective
            # of its contents; users must assess semantics of vendor extensions.
            return
        for index, child in enumerate(el, 1):
            child_tag = local(child.tag)
            location = path + '/' + child_tag + f'[{index}]'
            # DMNDI is diagram/layout metadata, outside execution semantics.
            if tag == 'definitions' and child_tag == 'DMNDI':
                continue
            if child_tag not in CHILDREN[tag]:
                issue('UNSUPPORTED_DMN_CHILD', location, f'{tag} cannot contain {child_tag}')
            else:
                walk(child, location)
    walk(root, '/definitions')
    result['source_counts'] = dict(counts)
    dmn = (profile or {}).get('dmn', {})
    allowed_hit = dmn.get('hit_policies', ['UNIQUE', 'ANY', 'FIRST', 'COLLECT'])
    max_out = dmn.get('maximum_output_columns', 1)
    for dec_i, dec in enumerate(kids(root, 'decision')):
        dp = f'/definitions/decision[{dec_i+1}]'
        tables = kids(dec, 'decisionTable')
        if len(tables) != 1: issue('UNSUPPORTED_DECISION_EXPRESSION', dp, f'Expected exactly one decisionTable, got {len(tables)}')
        if len(kids(dec, 'variable')) != 1: issue('UNSUPPORTED_DECISION_VARIABLE', dp, 'Expected one declared decision variable')
        for table in tables:
            tp = dp+'/decisionTable'
            hp = table.get('hitPolicy', 'UNIQUE')
            if hp not in allowed_hit: issue('UNSUPPORTED_HIT_POLICY', tp, hp)
            if table.get('aggregation'):
                issue('UNSUPPORTED_AGGREGATION', tp, table.get('aggregation'))
            inp = kids(table, 'input'); out = kids(table, 'output')
            if len(out) != 1 or len(out) > max_out:
                issue('UNSUPPORTED_OUTPUT_COLUMNS', tp, f'Found {len(out)} columns')
            if len(inp) == 0: issue('NO_INPUT_COLUMNS', tp, 'No input columns')
            for i, col in enumerate(inp, 1):
                if len(kids(col, 'inputExpression')) != 1: issue('UNSUPPORTED_INPUT_EXPRESSION', tp+f'/input[{i}]', 'Expected one inputExpression')
            for i, rule in enumerate(kids(table, 'rule'), 1):
                ri, ro = len(kids(rule, 'inputEntry')), len(kids(rule, 'outputEntry'))
                if (ri, ro) != (len(inp), len(out)):
                    issue('RULE_CELL_COUNT_MISMATCH', tp+f'/rule[{i}]', f'Input {ri}/{len(inp)}; output {ro}/{len(out)}', 'CONVERSION_FAILURE')
    for ir in root.iter():
        if parts(ir.tag) != [root_ns, 'informationRequirement']: continue
        if len(kids(ir, 'requiredInput')) + len(kids(ir, 'requiredDecision')) != 1:
            issue('INVALID_DEPENDENCY', '/definitions/decision/informationRequirement', 'Expected one dependency reference', 'CONVERSION_FAILURE')
    result['source_counts'] = dict(counts)
    return result


def verify_integrity(xml_bytes, model, filename='model.xml'):
    """Independent source-versus-converted inventory, incl. FEEL cell text."""
    root = ET.fromstring(xml_bytes.decode('utf-8-sig').replace('${oin}', 'oin'))
    report = {'model': filename, 'status': 'PASS', 'reasons': []}
    def error(where, message):
        report['status'] = 'FAIL'; report['reasons'].append({'code': 'CONVERSION_INTEGRITY_FAILURE', 'location': where, 'message': message})
    def text(el):
        return ''.join(el.itertext()).strip() if el is not None else ''
    def first(el, tag): return next(iter(kids(el, tag)), None) if el is not None else None
    decisions = kids(root, 'decision')
    if len(decisions) != len(model.get('nodes', [])):
        error('nodes', f'{len(decisions)} XML decisions != {len(model.get("nodes", []))} JSON nodes')
    if len(kids(root, 'inputData')) != len(model.get('external_variables', [])):
        error('external_variables', 'InputData count mismatch')
    req_count = sum(len(kids(d, 'informationRequirement')) for d in decisions)
    if req_count != len(model.get('edges', [])): error('edges', f'{req_count} XML requirements != {len(model.get("edges", []))} JSON edges')
    for i, (dec, node) in enumerate(zip(decisions, model.get('nodes', []))):
        table = first(dec, 'decisionTable'); p = f'nodes[{i}]'
        if table is None: continue
        inp, out, rules = kids(table, 'input'), kids(table, 'output'), kids(table, 'rule')
        if len(inp) != len(node.get('input_columns', [])): error(p+'.input_columns', 'Input column count differs')
        if len(out) != len(node.get('output_columns', [])): error(p+'.output_columns', 'Output column count differs')
        if len(rules) != len(node.get('logic', [])): error(p+'.logic', 'Rule count differs')
        if table.get('hitPolicy', 'UNIQUE') != node.get('hit_policy'): error(p+'.hit_policy', 'Policy differs')
        if table.get('aggregation') != node.get('aggregation'): error(p+'.aggregation', 'Aggregation differs')
        for j, (col, jcol) in enumerate(zip(inp, node.get('input_columns', []))):
            e = text(first(first(col, 'inputExpression'), 'text'))
            if e != jcol.get('expression'): error(f'{p}.input_columns[{j}]', 'Input FEEL text differs')
        for j, (rule, jrule) in enumerate(zip(rules, node.get('logic', []))):
            for k, (entry, col) in enumerate(zip(kids(rule, 'inputEntry'), node.get('inputs', []))):
                expected = text(first(entry, 'text'))
                received = jrule.get('when', {}).get(col, {}).get('feel')
                if received != expected: error(f'{p}.logic[{j}].when[{col!r}]', f'Input FEEL mismatch at column {k}')
            for k, entry in enumerate(kids(rule, 'outputEntry')):
                expected = text(first(entry, 'text'))
                got = jrule.get('then', {}).get('value')
                if isinstance(got, list): got = got[k] if len(got) > k else None
                actual = got.get('feel') if isinstance(got, dict) else None
                if expected != actual and not (expected == '' and isinstance(got, dict) and got.get('kind') == 'empty_output'):
                    error(f'{p}.logic[{j}].then', 'Output FEEL text differs')
    return report
