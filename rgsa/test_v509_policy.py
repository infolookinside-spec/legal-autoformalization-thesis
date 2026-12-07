"""Offline fixtures for historical review context, 520 retry, and seed replay."""
import contextlib, copy, io, json, os, shutil, tempfile, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
import adaptation_replay as ar
import runtime, v50_runtime as v
import test_v50_runtime as fx
import test_runtime as tr

class ReviewHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx.Runtime.setUpClass();cls.f=fx.Runtime()
    def test_history_validation_resume_and_privacy(self):
        f=self.f;a=fx.args();cfg=f.config(a);seen=[];review_calls=0
        issues=[{'target_keys':[f.rule],'source_ids':[],'kind':'MISSING_PROVISION','description':'Fixture prior objection A.'},
                {'target_keys':[f.rule],'source_ids':[],'kind':'INCORRECT_PROVISION','description':'Fixture prior objection B.'}]
        def fixture(role,body):
            nonlocal review_calls
            st,dy=fx.unpack(body)
            if role=='v50_joint_solver':return fx.joint_reply(body)
            if role=='v50_joint_review':return fx.joint_review(candidates=[f.rule])
            if role=='v50_adaptation_solver':
                self.assertNotIn('previous_adaptation_reviews',dy)
                n=dy['adaptation_attempt']
                if n>1:self.assertEqual(dy['feedback'],[issues[n-2]])
                return fx.provision_reply(body,[{'type':'NORMATIVE_ADAPTATION','source_ids':[next(iter(st['source_records']))],'instruction':f'Apply the scoped substantive fixture requirement number {n}.'}])
            if role=='v50_adaptation_review':
                review_calls+=1;n=dy['adaptation_attempt'];h=dy['previous_adaptation_reviews']
                self.assertEqual([x['attempt'] for x in h],list(range(1,n)))
                self.assertEqual([x['issues'] for x in h],[[i] for i in issues[:n-1]])
                self.assertTrue(all(x['verdict']=='REVISE' and len(x['overlay_sha256'])==64 for x in h))
                self.assertEqual(set(dy['assigned_target_keys']),set(f.small.targets))
                self.assertEqual(body['reasoning']['effort'],'high' if n==1 else 'medium')
                seen.append(copy.deepcopy(h))
                if review_calls==2:return {'malformed':'invalid review'}
                r=fx.adaptation_review(issues=[issues[n-1]] if n<3 else [])
                if n==3:r['notes']=['Fixture reconciliation of the previous review requirements.']
                return r
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);status,project=v.execute(f.small,a,cfg,path,f.cat,transport=fixture)
            self.assertEqual(status['adaptation_attempts_used'],3)
            self.assertEqual([len(x) for x in seen],[0,1,1,2]);self.assertEqual(seen[1],seen[2])
            self.assertEqual(v.execute(f.small,a,cfg,path,f.cat,replay=True,transport=lambda *_:self.fail('No new calls')),(status,project))
            self.assertNotIn('previous_adaptation_reviews',runtime.canonical(project));self.assertNotIn('Fixture prior objection',runtime.canonical(project))
            self.assertEqual(len([p for p in (path/'events').glob('*.json') if v.read(p)['kind']=='ADAPTATION_REVIEW']),3)
    def test_prompt_policy(self):
        common=(v.ROOT/'prompts/v50_adaptation_common.txt').read_text();review=(v.ROOT/'prompts/v50_adaptation_review.txt').read_text()
        for phrase in ('not to improve or correct it','without asserting unsupported facts','not public formalization inputs','other retained local provisions'):
            self.assertIn(phrase,common)
        for phrase in ('fallible historical evidence','without explaining in notes','New material defects may still be reported'):
            self.assertIn(phrase,review)

class Retry520(unittest.TestCase):
    def setUp(self):
        self.f=tr.RuntimeTests();self.f.setUp();self.f.a.retries=2;self.f.a.limiter.wait=lambda s:None
    def error(self,body=b'upstream server error'):
        return urllib.error.HTTPError(self.f.a.endpoint,520,'temporary',{'Retry-After':'0'},io.BytesIO(body))
    def test_retry_520_then_success(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'OPENAI_API_KEY':'offline-fixture'}),patch('urllib.request.urlopen',side_effect=[self.error(),tr.FakeResponse(self.f.reply)]) as http,patch('runtime.emit') as emit:
            self.assertEqual(self.f.invoke(Path(d)/'audit'/'fixture'/'auditor_0'),{'ok':True});self.assertEqual(http.call_count,2)
            self.assertEqual([c.kwargs['http_status'] for c in emit.call_args_list if c.args[0]=='API_RETRY'],[520])
    def test_retry_budget_and_quota_stop(self):
        for replies,count in [([self.error(),self.error(),self.error()],3),([self.error(b'insufficient_quota')],1)]:
            with self.subTest(count=count),tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'OPENAI_API_KEY':'offline-fixture'}),patch('urllib.request.urlopen',side_effect=replies) as http,patch('runtime.emit'):
                with self.assertRaisesRegex(RuntimeError,'HTTP 520'):self.f.invoke(Path(d)/'audit'/'fixture'/'auditor_0')
                self.assertEqual(http.call_count,count)

class AdaptationReplay(unittest.TestCase):
    def test_real_seed_mocked_new_adaptation_and_verify(self):
        seen=[];review_count=0
        class Response(io.BytesIO):headers={}
        def http(req,timeout):
            nonlocal review_count
            body=json.loads(req.data);st,dy=fx.unpack(body);seen.append(dy)
            # Both kinds of new calls must use the exact restored frozen evidence.
            self.assertNotIn('additional_source_records',dy);self.assertEqual(st['model_id'],'SR Notification - LozenMakenBetonmortel')
            if 'previous_adaptation_reviews' in dy:
                review_count+=1;self.assertEqual(len(dy['previous_adaptation_reviews']),review_count-1)
                reply=fx.adaptation_review(issues=[{'target_keys':['R001'],'source_ids':[],'kind':'MISSING_PROVISION','description':'Offline test fixture only.'}] if review_count==1 else [])
            else:
                self.assertNotIn('previous_adaptation_reviews',dy)
                if dy['adaptation_attempt']==1:self.assertEqual(dy['local_provisions'],{})
                reply=fx.provision_reply(body,[] if dy['adaptation_attempt']==1 else [{'type':'NORMATIVE_ADAPTATION','source_ids':[next(iter(st['source_records']))],'instruction':'Apply the scoped substantive fixture requirement.'}])
            return Response(json.dumps({'status':'completed','model':body['model'],'service_tier':'default','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':json.dumps(reply)}]}],'usage':{'input_tokens':1000,'output_tokens':100,'input_tokens_details':{'cached_tokens':0},'output_tokens_details':{'reasoning_tokens':20}}}).encode())
        with tempfile.TemporaryDirectory() as d,contextlib.redirect_stdout(io.StringIO()),patch.dict(os.environ,{'OPENAI_API_KEY':'offline-fixture'}),patch('runtime.urllib.request.urlopen',side_effect=http):
            out=Path(d)/'replay';r=ar.run(v.ROOT/'replay_seeds/v508_lozen',out)
            self.assertEqual(r['result']['adaptation_attempts_used'],2);self.assertEqual(r['result']['adaptation_api_calls'],4)
            self.assertEqual(r['adaptation_replay']['source_joint_llm_calls_reused'],4);self.assertEqual(len(seen),4)
            with patch('runtime.urllib.request.urlopen',side_effect=AssertionError('No HTTP during verify')):
                self.assertEqual(ar.run(v.ROOT/'replay_seeds/v508_lozen',out,verify_only=True),r)
                # The standard export path must reject experimental configuration.
                with self.assertRaises(ValueError):v.verify_candidate(v.ROOT,v.ROOT/'verification_v50_preflight',out/'audit'/r['model_id'],r['model_id'])
    def test_tampered_seed_rejected_offline(self):
        with tempfile.TemporaryDirectory() as d,patch('runtime.urllib.request.urlopen',side_effect=AssertionError('No HTTP during seed verification')):
            p=Path(d)/'seed';shutil.copytree(v.ROOT/'replay_seeds/v508_lozen',p)
            f=p/'joint_freeze.private.json';f.write_bytes(f.read_bytes()+b'\n')
            with self.assertRaisesRegex(ValueError,'Seed artifact changed'):ar.restore(p,v.ROOT/'verification_v50_preflight')

if __name__=='__main__':unittest.main(verbosity=2)
