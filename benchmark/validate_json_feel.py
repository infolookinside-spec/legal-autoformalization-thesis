#!/usr/bin/env python3
"""Validate Graus-style JSON + FEEL models against a declared executor subset.

Stages: JSON Schema -> FEEL syntax (Lezer) -> executor AST capability profile
        -> model consistency (references, dependency graph, interface).

This is a STATIC compatibility check, NOT proof of FEEL/DMN semantics.

Install: pip install jsonschema; npm install
Use:     python validate_json_feel.py model.json
         python validate_json_feel.py models_folder/ --report report.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent

# JSON Schema is kept here to avoid maintaining another external file.
# Only the core Graus JSON+FEEL execution contract is mandatory; converter
# metadata such as input_columns, output_columns and conversion_warnings is optional.
CELL = {"type": "object", "required": ["kind", "feel"],
        "properties": {"kind": {"enum": ["unary_tests", "feel_expression"]},
                       "feel": {"type": "string", "minLength": 1}},
        "additionalProperties": False}
OUTPUT = {"type": "object", "required": ["kind", "feel"],
          "properties": {"kind": {"const": "feel_expression"},
                         "feel": {"type": "string", "minLength": 1}},
          "additionalProperties": False}
RULE = {"type": "object", "required": ["when", "then"],
        "properties": {"when": {"type": "object", "additionalProperties": {
                         "type": "object", "required": ["kind", "feel"],
                         "properties": {"kind": {"const": "unary_tests"},
                                        "feel": {"type": "string", "minLength": 1}},
                         "additionalProperties": False}},
                       "then": {"type": "object", "required": ["value"],
                                "properties": {"value": OUTPUT}, "additionalProperties": True},
                       "rule_id": {"type": ["string", "null"]}},
        "additionalProperties": True}
NODE = {"type": "object", "required": ["id", "inputs", "hit_policy", "logic"],
        "properties": {
          "id": {"type": "string", "minLength": 1},
          "inputs": {"type": "array", "items": {"type": "string", "minLength": 1}, "uniqueItems": True},
          "hit_policy": {"type": "string"},
          "aggregation": {"type": ["string", "null"]},
          "logic": {"type": "array", "items": RULE},
          "input_columns": {"type": "array", "items": {"type": "object"}},
          "output_columns": {"type": "array", "items": {"type": "object"}}},
        "additionalProperties": True}
MODEL_SCHEMA = {
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object", "required": ["nodes", "edges", "top_node", "external_variables"],
  "properties": {
    "nodes": {"type": "array", "items": NODE, "minItems": 1},
    "edges": {"type": "array", "items": {"type": "array", "prefixItems": [
                {"type": "string"}, {"type": "string"}], "minItems": 2, "maxItems": 2,
                "items": False}},
    "top_node": {"type": "string", "minLength": 1},
    "external_variables": {"type": "array", "items": {
       "type": "object", "required": ["id"], "properties": {
           "id": {"type": "string", "minLength": 1}, "type": {"type": "string"},
           "domain": {"type": "array"}}, "additionalProperties": True}}
  }, "additionalProperties": True
}


def diag(code, location, message, severity="error"):
    return {"severity": severity, "code": code, "location": location, "message": message}


def check_structure(model, profile):
    """Check graph, declared interface, rules, hit policies, and cell mappings."""
    notes = []
    nodes = model["nodes"]
    ids = [n["id"] for n in nodes]
    externals = [x["id"] for x in model["external_variables"]]
    if len(ids) != len(set(ids)):
        notes.append(diag("DUPLICATE_NODE", "nodes", "Duplicate decision node id"))
    if len(externals) != len(set(externals)):
        notes.append(diag("DUPLICATE_EXTERNAL", "external_variables", "Duplicate external variable id"))
    if set(ids) & set(externals):
        notes.append(diag("NODE_EXTERNAL_COLLISION", "nodes", "A name is declared as both node and external variable"))
    all_names = set(ids) | set(externals)
    if model["top_node"] not in ids:
        notes.append(diag("INVALID_TOP_NODE", "top_node", "top_node must name a decision node"))
    edge_pairs = {tuple(e) for e in model["edges"]}
    for index, pair in enumerate(model["edges"]):
        a, b = pair
        if a not in all_names or b not in ids:
            notes.append(diag("INVALID_EDGE", f"edges[{index}]", f"Unknown edge endpoint: {a!r} -> {b!r}"))
    if len(edge_pairs) != len(model["edges"]):
        notes.append(diag("DUPLICATE_EDGE", "edges", "Repeated graph edge", "warning"))
    deps = {name: set() for name in ids}
    hit_policies = profile["dmn"]["hit_policies"]
    max_outputs = profile["dmn"]["maximum_output_columns"]
    for i, node in enumerate(nodes):
        ident = node["id"]
        base = f"nodes[{i}]"
        inputs = node["inputs"]
        for name in inputs:
            if name not in all_names:
                notes.append(diag("UNRESOLVED_INPUT", base + ".inputs", f"Unknown input or decision {name!r}"))
            if name in deps:
                deps[ident].add(name)
        declared = {(source, ident) for source in inputs}
        actual = {e for e in edge_pairs if e[1] == ident}
        if declared != actual:
            notes.append(diag("INCONSISTENT_EDGES", base + ".inputs",
                              f"Node inputs and graph edges disagree: missing={sorted(declared-actual)}, extra={sorted(actual-declared)}"))
        if node["hit_policy"] not in hit_policies:
            notes.append(diag("UNSUPPORTED_HIT_POLICY", base + ".hit_policy", str(node["hit_policy"])))
        if node.get("aggregation") not in (None, ""):
            notes.append(diag("UNSUPPORTED_AGGREGATION", base + ".aggregation", "COLLECT aggregators are not implemented"))
        output_cols = node.get("output_columns")
        if output_cols is not None and len(output_cols) != max_outputs:
            notes.append(diag("OUTPUT_COLUMN_COUNT", base + ".output_columns",
                              f"Expected {max_outputs} output column(s); got {len(output_cols)}"))
        columns = node.get("input_columns")
        if columns is not None and [x.get("expression") for x in columns] != inputs:
            notes.append(diag("INPUT_COLUMN_MISMATCH", base + ".input_columns",
                              "input_columns expressions differ from node.inputs"))
        for j, rule in enumerate(node["logic"]):
            keys = set(rule["when"])
            # Unlisted conditions default to unconstrained in the executor,
            # but reject unknown keys to avoid silent typos.
            if keys - set(inputs):
                notes.append(diag("UNKNOWN_RULE_INPUT", f"{base}.logic[{j}].when",
                                  f"Rule uses undeclared input(s): {sorted(keys-set(inputs))}"))
    # Cycle detection: graph must be acyclic for recursive execution.
    state = {}
    def walk(name):
        if state.get(name) == 1:
            notes.append(diag("DECISION_CYCLE", "edges", f"Dependency cycle involves {name!r}"))
            return
        if state.get(name) == 2: return
        state[name] = 1
        for child in deps[name]: walk(child)
        state[name] = 2
    for node_id in ids: walk(node_id)
    return notes


def collect_expressions(model):
    """Return (path, FEEL text, Lezer entry point, permitted symbol names)."""
    expressions = []
    external = {x["id"] for x in model["external_variables"]}
    for i, node in enumerate(model["nodes"]):
        allowed = external | set(node["inputs"])
        for j, rule in enumerate(node["logic"]):
            base = f"nodes[{i}].logic[{j}]"
            for name, condition in rule["when"].items():
                expressions.append((f"{base}.when[{json.dumps(name, ensure_ascii=False)}].feel",
                                    condition["feel"], "UnaryTests", allowed))
            expressions.append((f"{base}.then.value.feel", rule["then"]["value"]["feel"],
                                "Expression", allowed))
    return expressions


def lezer_batch(expressions, node_script, node_command):
    """One process for all expressions: avoids npm parsing overhead per cell."""
    payload = ''.join(json.dumps({"id": i, "text": e[1], "grammar": e[2]}, ensure_ascii=False) + '\n'
                      for i, e in enumerate(expressions))
    p = subprocess.run([node_command, str(node_script)], input=payload, capture_output=True,
                       text=True, encoding='utf-8')
    if p.returncode:
        raise RuntimeError(f"Lezer invocation failed (exit {p.returncode}):\n{p.stderr.strip()}")
    results = [json.loads(line) for line in p.stdout.splitlines() if line.strip()]
    if len(results) != len(expressions) or [x.get('id') for x in results] != list(range(len(expressions))):
        raise RuntimeError('Lezer returned missing, duplicate, or out-of-order results')
    return results



def count_feel_arguments(source: str) -> int:
    """Count top-level FEEL call arguments without relying on Lezer comma nodes.

    Lezer's PositionalParameters AST contains the complete argument substring,
    but commas may be omitted from its named syntax nodes. Track quoted strings
    and nested delimiters so commas inside them are not treated as separators.
    This checks arity only; Lezer checks the syntax separately.
    """
    if not source.strip():
        return 0
    depth = []
    quoted = False
    count = 1
    i = 0
    while i < len(source):
        ch = source[i]
        if quoted:
            if ch == '\\' and i + 1 < len(source):
                i += 2
                continue
            if ch == '"':
                # FEEL escapes a quote inside a string as a doubled quote.
                if i + 1 < len(source) and source[i + 1] == '"':
                    i += 2
                    continue
                quoted = False
        elif ch == '"':
            quoted = True
        elif ch in '([{':
            depth.append(ch)
        elif ch in ')]}':
            if depth:
                depth.pop()
        elif ch == ',' and not depth:
            count += 1
        i += 1
    return count

def check_ast(parsed, path, grammar, symbols, profile):
    """Allowlist Lezer AST node types and concrete functions/operators.

    A syntactically valid but unsupported expression is NOT called compatible.
    VariableName in a FunctionInvocation is a function, not a model reference.
    """
    notes = []
    if not parsed["ok"]:
        return [diag("FEEL_SYNTAX_ERROR", path, str(parsed["errors"])[:500])]
    nodes = parsed["nodes"]
    allowed_nodes = set(profile["feel"]["allowed_lezer_nodes"])
    allowed_arith = set(profile["feel"]["arithmetic_operators"])
    allowed_comp = set(profile["feel"]["comparison_operators"])
    allowed_funcs = set(profile["feel"]["functions"])
    # For finding wildcard tokens, match offsets rather than text alone.
    wildcards = {(n['from'], n['to']) for n in nodes if n['type'] == 'Wildcard'}
    fn_indices = set()
    for n in nodes:
        if n['type'] == 'FunctionInvocation':
            candidates = [(i, v) for i, v in enumerate(nodes)
                          if v['type'] == 'VariableName' and n['from'] <= v['from'] and v['to'] <= n['to']]
            candidates.sort(key=lambda p: (p[1]['from'], p[1]['to']))
            if not candidates:
                notes.append(diag("UNKNOWN_FUNCTION", path, "Unrecognized function name"))
            else:
                i, func = candidates[0]
                fn_indices.add(i)
                fname = func['fragment'].strip().lower()
                if fname not in allowed_funcs:
                    notes.append(diag("UNSUPPORTED_FUNCTION", path, f"Function {func['fragment']!r} not supported"))
                # Count only commas directly under the positional-parameters node,
                # not commas in nested calls. Graus executor supports fixed arities.
                call_index = nodes.index(n)
                params = [(j, x) for j, x in enumerate(nodes)
                          if x['type'] == 'PositionalParameters' and x.get('parent') == call_index]
                if params and fname in ('contains', 'not'):
                    param_index, param = params[0]
                    argc = count_feel_arguments(param['fragment'])
                    expected = {'contains': 2, 'not': 1}[fname]
                    if argc != expected:
                        notes.append(diag("UNSUPPORTED_FUNCTION_ARITY", path,
                                          f"Function {fname} expects {expected} argument(s), received {argc}"))
    for i, n in enumerate(nodes):
        t, frag = n['type'], n['fragment'].strip()
        if t not in allowed_nodes:
            notes.append(diag("UNSUPPORTED_AST_NODE", path, f"Unsupported FEEL syntax node: {t!r}"))
        if t == 'ArithOp' and (n['from'], n['to']) not in wildcards and frag not in allowed_arith:
            notes.append(diag("UNSUPPORTED_ARITHMETIC", path, f"Arithmetic operator {frag!r} is unsupported"))
        if t == 'CompareOp' and frag not in allowed_comp:
            notes.append(diag("UNSUPPORTED_COMPARISON", path, f"Comparison operator {frag!r} is unsupported"))
        if t == '?' and grammar == 'Expression':
            notes.append(diag('PLACEHOLDER_OUTSIDE_UNARY', path, 'The ? placeholder is only valid in unary tests'))
        if t == 'VariableName' and i not in fn_indices:
            if frag not in symbols:
                notes.append(diag("UNRESOLVED_SYMBOL", path, f"Unknown FEEL symbol {frag!r}"))
    # 'not()' unary syntax is handled by a separate code path in the executor;
    # the AST allowlist alone cannot establish semantic validity of its arguments.
    return notes


def validate(model, profile, node_script=ROOT / 'feel_ast_check.mjs', node_command='node',
             feel_checks=True):
    issues = []
    errors = sorted(Draft202012Validator(MODEL_SCHEMA).iter_errors(model), key=lambda x: str(x.path))
    if errors:
        for error in errors:
            location = '.'.join(str(p) for p in error.path) or '$'
            issues.append(diag('JSON_SCHEMA_ERROR', location, error.message))
        return issues, 0
    issues.extend(check_structure(model, profile))
    expressions = collect_expressions(model)
    if feel_checks and expressions:
        parsed = lezer_batch(expressions, node_script, node_command)
        for (path, _, grammar, symbols), result in zip(expressions, parsed):
            issues.extend(check_ast(result, path, grammar, symbols, profile))
    return issues, len(expressions)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('models', help='JSON model file or folder of JSON models')
    p.add_argument('--profile', type=Path, default=ROOT / 'executor_capabilities.json')
    p.add_argument('--node-script', type=Path, default=ROOT / 'feel_ast_check.mjs')
    p.add_argument('--node', default='node', help='Node.js executable')
    p.add_argument('--report', type=Path, help='Optional detailed JSON report')
    args = p.parse_args()
    profile = json.loads(args.profile.read_text(encoding='utf-8'))
    path = Path(args.models)
    files = sorted(path.rglob('*.json')) if path.is_dir() else [path]
    if not files: p.error('No .json models found')
    results = []
    for file in files:
        try:
            model = json.loads(file.read_text(encoding='utf-8'))
            if not isinstance(model, dict): raise ValueError('Root must be JSON object')
            issues, n_expr = validate(model, profile, args.node_script, args.node)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            issues, n_expr = [diag('INVALID_JSON', '$', str(exc))], 0
        except (RuntimeError, FileNotFoundError) as exc:
            print(f'FATAL: {exc}', file=sys.stderr)
            return 2
        errors = sum(x['severity'] == 'error' for x in issues)
        result = {'model': str(file), 'status': 'INVALID' if errors else ('VALID_WITH_WARNINGS' if issues else 'VALID'),
                  'expressions_checked': n_expr, 'diagnostics': issues}
        results.append(result)
        print(f"{result['status']:7s} {file}  expressions={n_expr} errors={errors} "
              f"warnings={len(issues)-errors}")
        for issue in issues[:5]:
            print(f"  {issue['severity']} {issue['code']} {issue['location']}: {issue['message']}")
        if len(issues) > 5: print(f'  ... {len(issues)-5} additional messages')
    report = {'profile': profile['profile_id'],
              'models': len(results),
              'valid_models': sum(x['status'] == 'VALID' for x in results),
              'invalid_models': sum(x['status'] == 'INVALID' for x in results),
              'results': results}
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    return 1 if report['invalid_models'] else 0


if __name__ == '__main__':
    sys.exit(main())
