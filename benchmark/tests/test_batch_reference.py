import hashlib
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'batch_reference.py'

class TestBatch(unittest.TestCase):
    def test_preserves_order_and_source_hash(self):
        with tempfile.TemporaryDirectory() as td:
            td=Path(td); model='Outcome - Test.xml'
            xml=b'<definitions xmlns="http://www.omg.org/spec/DMN/20151101/dmn.xsd" name="Sample"/>'
            corpus=td/'corpus.zip'
            with zipfile.ZipFile(corpus,'w') as z:z.writestr('legal-text-to-decision-model-main/source_models/'+model,xml)
            vec=td/'vectors.jsonl'
            with vec.open('w') as out:
                for i in range(5):
                    row={'model':model,'case_id':str(i),'kind':'TEST','inputs':{'x':i},'sha256':hashlib.sha256(xml).hexdigest()}
                    out.write(json.dumps(row)+'\n')
            fake=td/'fake_java.py'
            fake.write_text('''#!/usr/bin/env python3
import json,sys
input_path=sys.argv[-2]
output_path=sys.argv[-1]
with open(input_path) as f,open(output_path,'w') as out:
    for line in f:
        r=json.loads(line)
        out.write(json.dumps({'case_id':r['case_id'],'reference':{'status':'OK','has_errors':False,'decisions':{'result':{'id':'d','status':'SUCCEEDED','value':r['inputs']['x']}}}})+'\\n')
''')
            fake.chmod(0o755)
            jar=td/'dummy.jar';jar.write_bytes(b'dummy')
            gold=td/'gold.jsonl'
            p=subprocess.run([sys.executable,str(SCRIPT),'--corpus-zip',str(corpus),'--vectors',str(vec),'--jar',str(jar),'--out',str(gold),'--java',str(fake),'--workers','16'],capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stdout+'\n'+p.stderr)
            rows=[json.loads(x) for x in gold.read_text().splitlines()]
            self.assertEqual([r['case_id'] for r in rows],[str(i) for i in range(5)])
            self.assertEqual([r['reference']['decisions']['result']['value'] for r in rows],list(range(5)))
            self.assertEqual([r['sha256'] for r in rows],[hashlib.sha256(xml).hexdigest()]*5)

    def test_gzip_output_and_equivalence(self):
        with tempfile.TemporaryDirectory() as td:
            td=Path(td); model='Outcome - Test.xml'
            xml=b'<definitions xmlns="http://www.omg.org/spec/DMN/20151101/dmn.xsd" name="Sample"/>'
            corpus=td/'corpus.zip'
            with zipfile.ZipFile(corpus,'w') as z:z.writestr('data/source_models/'+model,xml)
            vec=td/'vectors.jsonl'
            with vec.open('w') as out:
                for i in range(8):
                    out.write(json.dumps({'model':model,'case_id':str(i),'inputs':{'x':i},'sha256':hashlib.sha256(xml).hexdigest()})+'\n')
            fake=td/'fake_java.py'
            fake.write_text('''#!/usr/bin/env python3
import json,sys
with open(sys.argv[-2]) as f, open(sys.argv[-1],'w') as out:
    for line in f:
        r=json.loads(line)
        out.write(json.dumps({'case_id':r['case_id'],'reference':{'status':'OK','decisions':{'result':{'id':'d','status':'SUCCEEDED','value':r['inputs']['x']}}}})+'\\n')
''')
            fake.chmod(0o755)
            jar=td/'dummy.jar';jar.write_bytes(b'dummy')
            outputs=[]
            for fn in ('gold.jsonl','gold.jsonl.gz'):
                target=td/fn
                p=subprocess.run([sys.executable,str(SCRIPT),'--corpus-zip',str(corpus),'--vectors',str(vec),'--jar',str(jar),'--out',str(target),'--java',str(fake),'--workers','2'],capture_output=True,text=True)
                self.assertEqual(p.returncode,0,p.stderr)
                outputs.append(target)
            self.assertEqual(outputs[1].read_bytes()[:2],b'\x1f\x8b')
            with gzip.open(outputs[1],'rt',encoding='utf-8') as f:
                decompressed=f.read()
            self.assertEqual(decompressed,outputs[0].read_text())
            self.assertEqual(len(decompressed.splitlines()),8)

    def test_source_hash_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            td=Path(td);model='Outcome - Test.xml'
            with zipfile.ZipFile(td/'corpus.zip','w') as z:z.writestr('data/source_models/'+model,b'abc')
            (td/'vectors.jsonl').write_text(json.dumps({'model':model,'case_id':'1','inputs':{},'sha256':'bad'})+'\n')
            (td/'dummy.jar').write_text('jar')
            p=subprocess.run([sys.executable,str(SCRIPT),'--corpus-zip',str(td/'corpus.zip'),'--vectors',str(td/'vectors.jsonl'),'--jar',str(td/'dummy.jar'),'--out',str(td/'gold.jsonl'),'--workers','1'],capture_output=True,text=True)
            self.assertNotEqual(p.returncode,0)
            self.assertIn('Source hash mismatch',p.stderr)

if __name__=='__main__':unittest.main()
