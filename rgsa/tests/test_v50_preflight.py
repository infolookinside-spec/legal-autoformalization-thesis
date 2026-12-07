import source_paths
import copy, json, unittest
from pathlib import Path
import preflight as v
import reference_input_behavior as b

class CompressionPreflight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=v.ROOT; cls.mid='Outcome - BouwwerkVeranderen'
        cls.pkg=v.read(source_paths.prepared(root)/'packages'/f'{cls.mid}.json')
        cls.g=v.read(root/'compression_v5/graphs'/f'{cls.mid}.json')
        cls.p=v.read(root/'compression_v5/private'/f'{cls.mid}.json')
        cls.ev=b.load(root)['models'][cls.mid]
    def inv(self,g=None,p=None,pkg=None):
        return v.inventory(g if g is not None else self.g,p if p is not None else self.p,pkg if pkg is not None else self.pkg,self.ev)
    def test_target_count(self):
        p=self.inv();self.assertEqual(p['target_counts'],{'INPUT':15,'OUTPUT':1,'RULE':31,'NODE':0});self.assertEqual(p['total_targets'],47)
    def test_reasoning(self):
        self.assertEqual(v.reasoning(50),'medium');self.assertEqual(v.reasoning(51),'high');self.assertEqual(v.reasoning(76,80),'medium')
        for n in (False,0,-1,50.0):
            with self.assertRaises(ValueError):v.reasoning(n)
    def test_wrong_input(self):
        g=copy.deepcopy(self.g);g['inputs'][0]['type']='feel:string'
        with self.assertRaises(ValueError):self.inv(g=g)
    def test_forward_dependency(self):
        g=copy.deepcopy(self.g);g['nodes'][0]['rules'][0]['condition']=['test',g['terminal'],'boolean',['eq',['boolean',True]]]
        with self.assertRaises(ValueError):self.inv(g=g)
    def test_foreign_rule(self):
        g=copy.deepcopy(self.g);g['nodes'][0]['rules'][0]['id']='unknown'
        with self.assertRaises(ValueError):self.inv(g=g)
    def test_provenance(self):
        p=copy.deepcopy(self.p);p['original_legal_corpus']=[]
        with self.assertRaises(ValueError):self.inv(p=p)
    def test_failed_behavior(self):
        p=copy.deepcopy(self.p);p['verification']['mismatches']=1
        with self.assertRaises(ValueError):self.inv(p=p)
    def test_policy_target(self):
        g=copy.deepcopy(self.g);g['nodes'][0]['node_mapping_target']=True
        with self.assertRaises(ValueError):self.inv(g=g)
    def test_all_inventory(self):
        s=v.read(v.ROOT/'verification_v50_preflight/summary.json')
        self.assertEqual(s['verification_mode'],'RECOMPUTED');self.assertEqual(s['models'],81);self.assertEqual(s['reasoning'],{'medium':74,'high':7});self.assertEqual(s['targets']['total_targets'],1928);self.assertEqual(s['verified_cases'],8802601);self.assertEqual(s['mismatches'],0)
        for mid,digest in s['model_receipts'].items():
            p=v.read(v.ROOT/'verification_v50_preflight/private'/f'{mid}.json');self.assertEqual(p.pop('receipt_sha256'),digest);self.assertEqual(v.runtime.digest(p),digest)
            self.assertEqual(p['graph_sha256'],v.sha(v.ROOT/'compression_v5/graphs'/f'{mid}.json'))
            self.assertEqual(p['provenance_sha256'],v.sha(v.ROOT/'compression_v5/private'/f'{mid}.json'))
    def test_presence_example(self):
        mid='SR Permit - BouwwerkSlopen';p=v.read(v.ROOT/'verification_v50_preflight/private'/f'{mid}.json');g=v.read(v.ROOT/'compression_v5/graphs'/f'{mid}.json')
        self.assertEqual(len(g['nodes']),1);self.assertEqual(p['target_counts'],{'INPUT':3,'OUTPUT':1,'RULE':2,'NODE':0})

if __name__=='__main__':unittest.main()
