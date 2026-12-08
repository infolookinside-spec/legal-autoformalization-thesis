import unittest
from compare_reference import normalize_reference, values_equal

class ComparatorTests(unittest.TestCase):
    def test_collect_scalar(self):
        node = {'hit_policy': 'COLLECT'}
        self.assertEqual(normalize_reference('A', node), ['A'])
        self.assertTrue(values_equal(['A'], ['A'], node))

    def test_collect_multiset_duplicates(self):
        node = {'hit_policy': 'COLLECT'}
        self.assertTrue(values_equal(['A', 'B', 'A'], ['B', 'A', 'A'], node))
        self.assertFalse(values_equal(['A', 'A'], ['A'], node))

    def test_unique_unmodified(self):
        node = {'hit_policy': 'UNIQUE'}
        self.assertEqual(normalize_reference('A', node), 'A')
        self.assertFalse(values_equal('A', ['A'], node))

    def test_collect_aggregation_unmodified(self):
        node = {'hit_policy': 'COLLECT', 'aggregation': 'SUM'}
        self.assertEqual(normalize_reference(10, node), 10)

    def test_boolean_not_number(self):
        self.assertFalse(values_equal(True, 1, {'hit_policy': 'UNIQUE'}))

if __name__ == '__main__':
    unittest.main()
