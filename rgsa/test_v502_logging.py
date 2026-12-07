import contextlib, io, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import runtime, v50_runtime as v
import test_v50_runtime as fixture_module
from test_v50_runtime import args, unpack, joint_reply, joint_review, adaptation_review

class Logging(unittest.TestCase):
    def test_live_diagnostics_with_mock_http(self):
        fixture_module.Runtime.setUpClass(); ctx=fixture_module.Runtime.small; a=args(run_id='logging-test',source_rounds=1); fixture=fixture_module.Runtime(); cfg=fixture.config(a); bodies=[]
        class Response(io.BytesIO):headers={}
        def http(req,timeout):
            b=json.loads(req.data);bodies.append(b);i=len(bodies);st,dy=unpack(b)
            if i==1:text='{' 
            elif i==2:text=json.dumps(joint_reply(b,requests=[fixture.definition()]))
            elif i==3:text=json.dumps(joint_reply(b,definition=(fixture.io,'Supplied descriptive meaning.',next(iter(dy['additional_source_records'])))))
            elif i==4:text=json.dumps(joint_review())
            else:self.fail('Unexpected call')
            return Response(json.dumps({'status':'completed','model':a.model,'service_tier':'default','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':text}]}],'usage':{'input_tokens':2000,'output_tokens':100,'input_tokens_details':{'cached_tokens':1000},'output_tokens_details':{'reasoning_tokens':20}}}).encode())
        with tempfile.TemporaryDirectory() as d,contextlib.redirect_stdout(io.StringIO()) as console,patch.dict(os.environ,{'OPENAI_API_KEY':'fixture'}),patch('runtime.urllib.request.urlopen',side_effect=http):
            p=Path(d);prices=v.read(v.ROOT/'prices_2026-11-25.json')
            with runtime.capture_events(a.run_id,p/'events.jsonl',prices=prices):
                status,_=v.execute(ctx,a,cfg,p/'model',fixture_module.Runtime.cat)
            rows=[json.loads(line) for line in (p/'events.jsonl').read_text().splitlines()]; calls=[r for r in rows if r['event']=='API_REQUEST'];resp=[r for r in rows if r['event']=='API_RESPONSE']
            self.assertEqual(len(calls),4); self.assertEqual([r['target_count'] for r in calls],[6,6,1,6]);self.assertEqual([r['call_reason'] for r in calls],['INITIAL','VALIDATION_REPAIR','SOURCE_REASSESSMENT','FIRST_REVIEW']);self.assertEqual(calls[3]['phase'],'JOINT_REVIEW');self.assertEqual(calls[3]['reasoning_effort'],'high');self.assertEqual(len(resp),4);self.assertAlmostEqual(resp[-1]['run_usd'],.0062);self.assertAlmostEqual(resp[0]['estimated_usd'],.00155)
            self.assertIn('targets=1/6',console.getvalue());self.assertIn('VALIDATION_OK',console.getvalue());self.assertIn('SOURCE_RETRIEVAL',console.getvalue());self.assertIn('validation repair',console.getvalue());self.assertIn('reasoning_tokens=20',console.getvalue());self.assertIn('verdict=PASS',console.getvalue());self.assertNotIn('targets=-',console.getvalue())
            self.assertEqual(len([r for r in rows if r['event']=='VALIDATION_ERROR']),1)
            self.assertEqual(len([r for r in rows if r['event']=='SOURCE_RETRIEVAL']),1)
    def test_unknown_cost_not_reported_as_zero(self):
        with tempfile.TemporaryDirectory() as d,contextlib.redirect_stdout(io.StringIO()):
            p=Path(d)/'events.jsonl'
            with runtime.capture_events('x',p,prices={}):runtime.emit('API_RESPONSE',run_id='x',model_id='m',v50_diagnostics=True,model='unknown',input=5,output=5)
            r=json.loads(p.read_text());self.assertIsNone(r['estimated_usd']);self.assertIsNone(r['run_usd'])
if __name__=='__main__':unittest.main()
