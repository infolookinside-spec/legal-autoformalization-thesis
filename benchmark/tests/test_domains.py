import unittest
from domain_extraction import analyze_input, model_fixed, explicitly_tests_null
from scenario_generator import grid_rows, project_domains
import hashlib
import json

class PipelineTests(unittest.TestCase):
    def test_bool(self):
        r=analyze_input('x','feel:boolean',[],[],True)
        self.assertEqual(r['test_values'],[False,True])
    def test_strings(self):
        cond=[{'test':'if ?=null then false else contains(?,"Anders")','decision':'d'}]
        vals=analyze_input('x','feel:string',cond,[],True)['test_values']
        self.assertIn('Anders',vals);self.assertIsNone(vals[-1]);self.assertTrue(any('OTHER' in x for x in vals if isinstance(x,str)))
    def test_number_boundary(self):
        r=analyze_input('x','feel:number',[{'test':'> 10'}],[],True)
        self.assertEqual(r['test_values'],[9,10,11])
    def test_no_fake_date_boundaries(self):
        r=analyze_input('d','feel:date',[{'test':'not(null)'}],[],True)
        self.assertIn('NO_DATE_BOUNDARY: representative dates only',r['warnings'])
    def test_null_forms(self):
        for condition in ('null', 'not(null)', 'not(null,"Ja")',
                          'if ? = null then false else true', '? != null'):
            self.assertTrue(explicitly_tests_null(condition), condition)
        for condition in ('"null"', '-', '"not(null)"', 'not("null")'):
            self.assertFalse(explicitly_tests_null(condition), condition)
    def test_null_policy(self):
        conditions=[{'test':'not(null,"A")','decision':'d'}]
        self.assertEqual(analyze_input('x','string',conditions,[],True)['test_values'][-1],None)
        self.assertNotIn(None,analyze_input('x','string',[{'test':'"A"'}],[],True)['test_values'])
        self.assertEqual(analyze_input('x','boolean',[],[],True,'all')['test_values'],[False,True,None])
    def test_indirect_null(self):
        c=[{'input_expression':'x + 1','test':'if ? = null then false else true'}]
        r=analyze_input('x','number',[],c,True)
        self.assertTrue(r['null_included'])
        self.assertIn('INDIRECT_NULL_REFERENCE_REVIEW: null may refer to a different subexpression',r['warnings'])
    def test_fixed(self):
        self.assertEqual(model_fixed([{'name':'vaste waarde TRUE'},{'name':'z'}]),{'vaste waarde TRUE':True})
    def test_case_ids_stable(self):
        domains={'x':[False,True]}
        a=list(grid_rows('m.xml','test',domains));b=list(grid_rows('m.xml','test',domains))
        self.assertEqual(a,b);self.assertEqual(len(a),2)
        for row,value in zip(a,domains['x']):
            canonical=json.dumps({'model':'m.xml','inputs':{'x':value}},ensure_ascii=False,sort_keys=True,separators=(',',':'))
            self.assertEqual(row['case_id'],hashlib.sha256(canonical.encode()).hexdigest()[:20])
    def test_projected_grid_and_axis_order(self):
        domains={'x':[False,True],'fixed':[False,True],'y':['a','b']}
        projected=project_domains(domains,{'fixed':True})
        self.assertEqual(list(projected),['x','y'])
        rows=list(grid_rows('m.xml','test',projected,True))
        self.assertEqual([r['inputs'] for r in rows], [{'x':False,'y':'a'},{'x':False,'y':'b'},{'x':True,'y':'a'},{'x':True,'y':'b'}])
        self.assertTrue(all(r['kind']=='PROJECTED_FINITE_GRID' for r in rows))
        with self.assertRaises(ValueError):
            project_domains(domains,{'fixed':'true'})
if __name__=='__main__':unittest.main()
