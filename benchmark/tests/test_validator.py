"""Focused regression checks for validator corrections (requires jsonschema)."""
import json
import unittest
from pathlib import Path
from validate_json_feel import check_ast, count_feel_arguments

P = json.loads((Path(__file__).resolve().parents[1] / 'executor_capabilities.json').read_text())


def function_nodes(name, arguments):
    text = f'{name}({arguments})'
    return [
        {'type': 'Expression', 'fragment': text, 'from': 0, 'to': len(text), 'parent': None},
        {'type': 'FunctionInvocation', 'fragment': text, 'from': 0, 'to': len(text), 'parent': 0},
        {'type': 'VariableName', 'fragment': name, 'from': 0, 'to': len(name), 'parent': 1},
        {'type': 'PositionalParameters', 'fragment': arguments,
         'from': len(name)+1, 'to': len(text)-1, 'parent': 1},
    ]


class ArityRegression(unittest.TestCase):
    def test_contains_two_args_not_reported_as_one(self):
        nodes = function_nodes('contains', '?, "construction"')
        codes = [d['code'] for d in check_ast({'ok': True, 'nodes': nodes}, 'x', 'UnaryTests', {'?'}, P)]
        self.assertNotIn('UNSUPPORTED_FUNCTION_ARITY', codes)

    def test_wrong_arity_still_rejected(self):
        nodes = function_nodes('contains', '"construction"')
        codes = [d['code'] for d in check_ast({'ok': True, 'nodes': nodes}, 'x', 'UnaryTests', set(), P)]
        self.assertIn('UNSUPPORTED_FUNCTION_ARITY', codes)

    def test_commas_in_strings_and_nested_calls(self):
        self.assertEqual(count_feel_arguments('?, "A, B"'), 2)
        self.assertEqual(count_feel_arguments('x, contains(y, "z")'), 2)
        self.assertEqual(count_feel_arguments(''), 0)
        self.assertEqual(count_feel_arguments('"x"'), 1)

    def test_lazy_if_no_outdated_warning(self):
        nodes = [{'type': 'IfExpression', 'fragment': 'if ...',
                  'from': 0, 'to': 6, 'parent': None}]
        codes = [d['code'] for d in check_ast({'ok': True, 'nodes': nodes}, 'x', 'Expression', set(), P)]
        self.assertNotIn('EAGER_IF_EVALUATION', codes)


if __name__ == '__main__':
    unittest.main()
