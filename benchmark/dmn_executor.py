#!/usr/bin/env python3
"""Execute Graus-style JSON + FEEL models (restricted, explicit FEEL subset).

The converter preserves cells as {"kind":"unary_tests","feel":...} and
{"kind":"feel_expression","feel":...}. This module interprets those cells
without eval(), implements four DMN hit policies, and walks decision dependencies.

Unsupported FEEL, missing inputs, cyclic graphs and invalid hit-policy matches
raise explicit errors; they are never silently interpreted as plain strings.
Full DMN/FEEL conformance is NOT claimed: validate against selected DMN TCK.
"""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


class DMNExecutionError(ValueError):
    """Unsupported syntax, missing input, or violation of decision semantics."""


@dataclass(frozen=True)
class Token:
    kind: str
    value: Any
    position: int


# Only a bounded subset of FEEL is implemented. Names of Graus variables often
# contain spaces, dashes and legal article numbers, so they must be recognized
# from the decision model's symbol table BEFORE parsing mathematical operators.
def _tokens(source: str, symbols: Mapping[str, Any]) -> list[Token]:
    names = sorted((name for name in symbols if name and name != '?'), key=len, reverse=True)
    result: list[Token] = []
    pos = 0
    while pos < len(source):
        if source[pos].isspace():
            pos += 1
            continue
        if source[pos] == '"':
            start = pos
            pos += 1
            escaped = False
            while pos < len(source):
                ch = source[pos]
                if ch == '"' and not escaped:
                    pos += 1
                    break
                if ch == '\\' and not escaped:
                    escaped = True
                else:
                    escaped = False
                pos += 1
            else:
                raise DMNExecutionError(f'Unterminated FEEL string at {start}: {source!r}')
            raw = source[start:pos]
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise DMNExecutionError(f'Unsupported FEEL string escape: {raw!r}') from exc
            result.append(Token('literal', value, start))
            continue

        # FEEL keywords must be preserved as grammar tokens even if a declared
        # symbol happens to start with the same word. Exact symbol matches win
        # only for longer identifiers, including legal names with punctuation.
        found = None
        for name in names:
            if source.startswith(name, pos):
                end = pos + len(name)
                if ((not name[0].isalnum() or pos == 0 or not (source[pos-1].isalnum() or source[pos-1] == '_'))
                    and (not name[-1].isalnum() or end == len(source) or not (source[end].isalnum() or source[end] == '_'))):
                    found = name
                    break
        if found is not None:
            result.append(Token('symbol', found, pos))
            pos += len(found)
            continue

        number = re.match(r'\d+(?:\.\d+)?(?![\w.])', source[pos:])
        if number:
            text = number.group()
            result.append(Token('literal', float(text) if '.' in text else int(text), pos))
            pos += len(text)
            continue
        operator = next((op for op in ('<=', '>=', '!=', '**', '=', '<', '>', '+', '-', '*', '/', '(', ')', ',', '?')
                         if source.startswith(op, pos)), None)
        if operator:
            result.append(Token(operator, operator, pos))
            pos += len(operator)
            continue
        word = re.match(r'[A-Za-z_][A-Za-z_0-9]*', source[pos:])
        if word:
            value = word.group()
            result.append(Token('word', value.lower(), pos))
            pos += len(value)
            continue
        raise DMNExecutionError(f'Unknown FEEL syntax near position {pos}: {source[pos:pos+35]!r}')
    result.append(Token('EOF', None, pos))
    return result


class FEELParser:
    """Minimal Pratt parser producing an AST, evaluated separately and lazily."""
    PRECEDENCE = {'or': 1, 'and': 2, '=': 3, '!=': 3, '<': 3,
                  '<=': 3, '>': 3, '>=': 3, '+': 4, '-': 4, '*': 5, '/': 5}

    def __init__(self, source: str, env: Mapping[str, Any]):
        self.source = source
        self.env = env
        self.items = _tokens(source, env)
        self.i = 0

    def peek(self) -> Token:
        return self.items[self.i]

    def take(self, expected: str | None = None) -> Token:
        item = self.peek()
        if expected and item.kind != expected and not (item.kind == 'word' and item.value == expected):
            raise DMNExecutionError(f'Expected {expected!r}, found {item.value!r} in {self.source!r}')
        self.i += 1
        return item

    def parse(self) -> Any:
        """Parse the complete expression, then evaluate its AST.

        Building the syntax tree first prevents non-selected branches of an
        if-expression from producing errors during parsing.
        """
        ast = self.expression()
        if self.peek().kind != 'EOF':
            raise DMNExecutionError(f'Trailing FEEL tokens at {self.peek().position}: {self.source!r}')
        return self.evaluate(ast)

    def expression(self, minimum: int = 0) -> tuple:
        """Construct a small AST without executing any subexpressions."""
        tok = self.take()
        if tok.kind == 'literal':
            left = ('literal', tok.value)
        elif tok.kind == 'symbol':
            left = ('symbol', tok.value)
        elif tok.kind == '?':
            left = ('symbol', '?')
        elif tok.kind in ('-', '+'):
            left = ('unary', tok.kind, self.expression(6))
        elif tok.kind == '(':
            left = self.expression()
            self.take(')')
        elif tok.kind == 'word' and tok.value in ('true', 'false', 'null'):
            left = ('literal', {'true': True, 'false': False, 'null': None}[tok.value])
        elif tok.kind == 'word' and tok.value == 'if':
            condition = self.expression()
            self.take('then')
            yes = self.expression()
            self.take('else')
            no = self.expression()
            left = ('if', condition, yes, no)
        elif tok.kind == 'word' and tok.value == 'not':
            self.take('(')
            value = self.expression()
            self.take(')')
            left = ('not', value)
        elif tok.kind == 'word' and tok.value == 'contains':
            self.take('(')
            value = self.expression()
            self.take(',')
            needle = self.expression()
            self.take(')')
            left = ('contains', value, needle)
        else:
            raise DMNExecutionError(f'Unsupported FEEL expression near {tok.value!r}: {self.source!r}')

        while True:
            next_token = self.peek()
            op = next_token.value if next_token.kind == 'word' else next_token.kind
            precedence = self.PRECEDENCE.get(op, -1)
            if precedence < minimum:
                break
            self.take()
            right = self.expression(precedence + 1)
            left = ('binary', op, left, right)
        return left

    def evaluate(self, ast: tuple) -> Any:
        """Evaluate AST; branches and Boolean operands are demand-driven."""
        kind = ast[0]
        if kind == 'literal':
            return ast[1]
        if kind == 'symbol':
            name = ast[1]
            if name not in self.env:
                raise DMNExecutionError(f'Unresolved FEEL symbol {name!r}: {self.source!r}')
            return self.env[name]
        if kind == 'unary':
            value = self._number(self.evaluate(ast[2]))
            return -value if ast[1] == '-' else +value
        if kind == 'if':
            condition = self.evaluate(ast[1])
            if condition is True:
                return self.evaluate(ast[2])
            if condition is False:
                return self.evaluate(ast[3])
            if condition is None:
                return None
            raise DMNExecutionError(f'If condition is not Boolean: {condition!r}')
        if kind == 'not':
            value = self.evaluate(ast[1])
            return None if value is None else not self._bool(value)
        if kind == 'contains':
            value = self.evaluate(ast[1])
            needle = self.evaluate(ast[2])
            return None if value is None or needle is None else str(needle) in str(value)
        if kind == 'binary':
            op = ast[1]
            left = self.evaluate(ast[2])
            # Three-valued Boolean operators can stop once their result is
            # determined. If left is null, the right operand still matters.
            if op == 'and' and left is False:
                return False
            if op == 'or' and left is True:
                return True
            right = self.evaluate(ast[3])
            return self._binary(op, left, right)
        raise DMNExecutionError(f'Unknown internal FEEL AST node: {kind!r}')

    @staticmethod
    def _number(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise DMNExecutionError(f'Expected number, got {value!r}')
        return value

    @staticmethod
    def _bool(value):
        if not isinstance(value, bool):
            raise DMNExecutionError(f'Expected Boolean, got {value!r}')
        return value

    def _binary(self, op, a, b):
        if op in ('and', 'or'):
            # FEEL three-valued Boolean truth tables for operands evaluated
            # only when the AST evaluator could not short-circuit.
            if a is not None: self._bool(a)
            if b is not None: self._bool(b)
            if op == 'and':
                return False if a is False or b is False else None if a is None or b is None else True
            return True if a is True or b is True else None if a is None or b is None else False
        if op in ('=', '!='):
            result = a == b
            return result if op == '=' else not result
        if a is None or b is None:
            return None
        if op in ('<', '<=', '>', '>='):
            try:
                return {'<': lambda: a < b, '<=': lambda: a <= b,
                        '>': lambda: a > b, '>=': lambda: a >= b}[op]()
            except TypeError as exc:
                raise DMNExecutionError(f'Invalid comparison {a!r} {op} {b!r}') from exc
        a = self._number(a); b = self._number(b)
        if op == '+': return a + b
        if op == '-': return a - b
        if op == '*': return a * b
        if op == '/':
            if b == 0: raise DMNExecutionError('Division by zero')
            return a / b
        raise DMNExecutionError(f'Unsupported operator: {op}')


def eval_feel(source: str, env: Mapping[str, Any] | None = None) -> Any:
    """Interpret a supported FEEL expression, not arbitrary Python code."""
    return FEELParser(source, env or {}).parse()


def _top_level_split(text: str) -> list[str]:
    """Split unary alternatives at commas outside strings and nested brackets."""
    parts = []
    depth = 0
    quote = False
    escaped = False
    last = 0
    for i, ch in enumerate(text):
        if quote:
            if ch == '"' and not escaped: quote = False
            if ch == '\\' and not escaped: escaped = True
            else: escaped = False
            continue
        if ch == '"': quote = True
        elif ch == '(': depth += 1
        elif ch == ')': depth -= 1
        elif ch == ',' and depth == 0:
            parts.append(text[last:i].strip()); last = i + 1
        if depth < 0: raise DMNExecutionError(f'Unbalanced unary tests: {text!r}')
    if quote or depth != 0: raise DMNExecutionError(f'Unbalanced unary tests: {text!r}')
    parts.append(text[last:].strip())
    if any(not part for part in parts):
        raise DMNExecutionError(f'Empty unary-test alternative: {text!r}')
    return parts


def _negation_inner(text: str) -> str | None:
    """Recognize FEEL negated unary-test lists, not ordinary function calls."""
    m = re.match(r'^not\s*\(', text, re.IGNORECASE)
    if not m or not text.endswith(')'):
        return None
    inner = text[m.end():-1]
    try:
        _top_level_split(inner)
    except DMNExecutionError:
        return None
    return inner


def eval_unary_tests(source: str, actual: Any, env: Mapping[str, Any] | None = None) -> bool:
    """Evaluate FEEL unary tests on one given input value.

    Supports wildcard, quoted/Boolean/null alternatives, comparison tests,
    not(value1, value2), and general Boolean expressions using '?' placeholder.
    A null-valued Boolean test does not count as a matching rule.
    """
    source = source.strip()
    if source == '-': return True
    if not source: raise DMNExecutionError('Empty unary test is not supported')
    env = dict(env or {})
    env['?'] = actual
    negated = _negation_inner(source)
    if negated is not None:
        # not(contains(...)) must remain an ordinary Boolean expression;
        # not(null, "A") is the negation of a list of positive unary tests.
        parts = _top_level_split(negated)
        if all(_is_simple_unary_part(p) for p in parts):
            return not any(_match_simple_part(p, actual, env) for p in parts)
    return any(_match_simple_part(part, actual, env) for part in _top_level_split(source))


def _is_simple_unary_part(text: str) -> bool:
    # For not(null, "A") etc., distinguish negation of enumerated unary tests
    # from function-level not(contains(...)) / not(a = b).
    s = text.strip()
    return bool(re.fullmatch(r'null|true|false|"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?', s, re.I))


def _match_simple_part(text: str, actual: Any, env: Mapping[str, Any]) -> bool:
    s = text.strip()
    if s == '-': return True
    # Unary comparison syntax has implicit left side.
    m = re.match(r'^(<=|>=|!=|=|<|>)\s*(.*)$', s, re.S)
    if m:
        op, rhs = m.groups()
        if not rhs.strip(): raise DMNExecutionError(f'Missing comparison right side: {text!r}')
        return eval_feel(f'? {op} ({rhs})', env) is True
    if _is_simple_unary_part(s):
        return actual == eval_feel(s, env)
    result = eval_feel(s, env)
    if isinstance(result, bool) or result is None:
        return result is True
    # A FEEL expression that computes a value can act as an equality test.
    return actual == result


def eval_condition(expected: Any, actual: Any, env: Mapping[str, Any] | None = None) -> bool:
    """Evaluate tagged FEEL condition; also supports legacy primitive cells."""
    if isinstance(expected, dict):
        if expected.get('kind') == 'unary_tests':
            return eval_unary_tests(expected['feel'], actual, env)
        if len(expected) == 1:
            op, value = next(iter(expected.items()))
            if op in ('=', '!=', '<', '<=', '>', '>='):
                return eval_feel(f'? {op} {json.dumps(value)}', {'?': actual}) is True
        raise DMNExecutionError(f'Unsupported condition object: {expected!r}')
    if expected is None: return actual is None  # legacy Graus only
    if isinstance(expected, (bool, int, float)): return actual == expected
    if isinstance(expected, str):
        return eval_unary_tests(expected, actual, env)
    raise DMNExecutionError(f'Unsupported condition: {expected!r}')


def _output_value(tagged: Any, env: Mapping[str, Any]) -> Any:
    if isinstance(tagged, dict):
        if tagged.get('kind') == 'feel_expression':
            return eval_feel(tagged['feel'], env)
        if tagged.get('kind') == 'empty_output':
            raise DMNExecutionError('Empty DMN outputEntry is not supported')
        raise DMNExecutionError(f'Unsupported output object: {tagged!r}')
    if isinstance(tagged, list):
        return [_output_value(value, env) for value in tagged]
    return tagged


def match_rule(when: Mapping[str, Any], context: Mapping[str, Any]) -> bool:
    for key, test in when.items():
        if key not in context:
            raise DMNExecutionError(f'Missing rule input {key!r}')
        if not eval_condition(test, context[key], context):
            return False
    return True


def eval_table(node: Mapping[str, Any], env: Mapping[str, Any]) -> Any:
    """Apply DMN hit policy, evaluating expressions for matched rules."""
    hit = node.get('hit_policy', 'UNIQUE').upper()
    matched = []
    for rule in node.get('logic', []):
        if match_rule(rule.get('when', {}), env):
            out = _output_value(rule.get('then', {}).get('value'), env)
            matched.append(out)
            if hit == 'FIRST': return out
    if hit == 'COLLECT':
        aggregation = node.get('aggregation')
        if aggregation:
            raise DMNExecutionError(f'COLLECT aggregation {aggregation!r} not implemented')
        return matched
    if hit == 'UNIQUE':
        if len(matched) > 1:
            raise DMNExecutionError(f'UNIQUE violated for {node.get("id")!r}: {len(matched)} rules match')
        return matched[0] if matched else None
    if hit == 'ANY':
        if matched and any(value != matched[0] for value in matched[1:]):
            raise DMNExecutionError(f'ANY violated for {node.get("id")!r}: unequal outputs')
        return matched[0] if matched else None
    if hit == 'FIRST': return None
    raise DMNExecutionError(f'Unsupported hit policy {hit!r}')


class DMNExecutor:
    """Evaluate a Graus graph in dependency order, with cycle detection."""
    def __init__(self, dmn: Mapping[str, Any]):
        self.dmn = dmn
        self.node_by_id = {node['id']: node for node in dmn.get('nodes', [])}
        if len(self.node_by_id) != len(dmn.get('nodes', [])):
            raise DMNExecutionError('Duplicate decision node IDs')

    def evaluate(self, inputs: Mapping[str, Any] | None = None, output_node: str | None = None) -> Any:
        inputs = dict(inputs or {})
        self._cache = {}
        self._visiting = set()
        self._inputs = inputs
        target = output_node or self.dmn.get('top_node')
        if not target:
            raise DMNExecutionError('No output decision selected (top_node missing)')
        return self._eval_node(target)

    def _eval_node(self, node_id: str) -> Any:
        if node_id in self._cache: return self._cache[node_id]
        if node_id in self._visiting:
            raise DMNExecutionError(f'Cyclic decision dependency at {node_id!r}')
        if node_id in self._inputs and node_id not in self.node_by_id:
            return self._inputs[node_id]
        node = self.node_by_id.get(node_id)
        if node is None:
            if node_id in self._inputs: return self._inputs[node_id]
            raise DMNExecutionError(f'Missing external input or decision {node_id!r}')
        self._visiting.add(node_id)
        try:
            env = dict(self._inputs)
            for name in node.get('inputs', []):
                env[name] = self._eval_node(name)
            result = eval_table(node, env)
            self._cache[node_id] = result
            return result
        finally:
            self._visiting.remove(node_id)


def main() -> None:
    parser = argparse.ArgumentParser(description='Execute Graus-style JSON+FEEL decision graph')
    parser.add_argument('model', help='JSON model produced by convert_dmn.py')
    parser.add_argument('inputs', help='JSON object (string) or filename with input values')
    parser.add_argument('--decision', help='Override top_node to evaluate a specific decision')
    args = parser.parse_args()
    model = json.loads(Path(args.model).read_text(encoding='utf-8'))
    path = Path(args.inputs)
    inp = json.loads(path.read_text(encoding='utf-8') if path.is_file() else args.inputs)
    output = DMNExecutor(model).evaluate(inp, output_node=args.decision)
    print(json.dumps(output, ensure_ascii=False))


if __name__ == '__main__':
    main()
