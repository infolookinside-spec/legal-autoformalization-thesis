#!/usr/bin/env python3
"""Offline transport and caching tests; no API calls are made."""
import argparse, copy, io, json, os, tempfile, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
import legal_grounding, runtime

PROMPT_FIXTURE = Path(__file__).parent / "fixtures/transport"

class FakeResponse(io.BytesIO):
    def __init__(self,result):
        super().__init__(json.dumps(result).encode());self.headers={'x-ratelimit-limit-requests':'100','x-ratelimit-limit-tokens':'1000000','x-request-id':'fixture-id'}

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.a=argparse.Namespace(model='gpt-6.1-terra',reviewer_model=None,max_completion_tokens=1024,cache_mode='explicit',service_tier='default',endpoint='https://api.openai.com/v1/chat/completions',resume=True,limiter=runtime.Limiter(),timeout=1,retries=0,run_id='test',bytes_per_token=2.5)
        self.payload={'model':{'model_id':'fixture'},'source_records':{'a':{'text':'one'}},'_initial_source_ids':['a'],'catalog_index':[{'source_id':'a'}],'external_index':[],'previous_feedback':[]}
        self.reply={'id':'synthetic','model':'gpt-6.1-terra','service_tier':'default','choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}],'usage':{'prompt_tokens':2000,'completion_tokens':100,'prompt_tokens_details':{'cached_tokens':1000,'cache_write_tokens':500},'completion_tokens_details':{'reasoning_tokens':40}}}
    def test_exact_common_prefix(self):
        first=runtime.body_for('auditor',self.payload,self.a,PROMPT_FIXTURE)
        later=copy.deepcopy(self.payload);later['source_records']['b']={'text':'two'};later['candidate']={'result':'synthetic'}
        second=runtime.body_for('reviewer',later,self.a,PROMPT_FIXTURE)
        self.assertEqual(first['messages'][0]['content'][:3],second['messages'][0]['content'][:3]);self.assertNotEqual(first['messages'][0]['content'][3],second['messages'][0]['content'][3]);self.assertEqual(first['prompt_cache_options'],{'mode':'explicit','ttl':'30m'})
        self.assertEqual(json.loads(second['messages'][1]['content'].split('\n',1)[1])['additional_source_records'],{'b':{'text':'two'}})
        third=copy.deepcopy(self.payload);third['model']['model_id']='different'
        self.assertEqual(first['messages'][0]['content'][:2],runtime.body_for('auditor',third,self.a,PROMPT_FIXTURE)['messages'][0]['content'][:2])
    def test_auto_mode(self):
        self.a.cache_mode='auto';b=runtime.body_for('auditor',self.payload,self.a,PROMPT_FIXTURE);self.assertNotIn('prompt_cache_options',b);self.assertTrue(all('prompt_cache_breakpoint' not in x for x in b['messages'][0]['content']))
    def invoke(self,log):return runtime.call('auditor',self.payload,self.a,log,PROMPT_FIXTURE,legal_grounding.dump,legal_grounding.read,legal_grounding.require)
    def test_resume_and_changed_request(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic'}), patch('urllib.request.urlopen',side_effect=lambda *a,**k:FakeResponse(self.reply)) as http:
            log=Path(td)/'audit'/'fixture'/'auditor_0';self.assertEqual(self.invoke(log),{'ok':True});self.invoke(log);self.assertEqual(http.call_count,1)
            self.a.resume=False;self.invoke(log);self.assertEqual(http.call_count,2);self.a.resume=True
            self.payload['previous_feedback']=['different'];self.invoke(log);self.assertEqual(http.call_count,3)
            runtime.summarize(td,legal_grounding.dump,legal_grounding.read,legal_grounding.read(legal_grounding.ROOT/'prices_2026-11-25.json'),'test');r=legal_grounding.read(Path(td)/'usage_summary.json');self.assertEqual(r['totals']['requests'],3);self.assertEqual(r['totals']['cached'],3000);self.assertEqual(r['totals']['reasoning'],120);self.assertIn('fixture',r['by_model']);self.assertAlmostEqual(r['totals']['estimated_usd'],3*(500+50+625+500)/1e6)
    def test_truncation_not_replayed(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic'}):
            log=Path(td)/'audit'/'fixture'/'auditor_0';bad=copy.deepcopy(self.reply);bad['choices'][0]['finish_reason']='length'
            with patch('urllib.request.urlopen',side_effect=[FakeResponse(bad),FakeResponse(self.reply)]) as http:
                with self.assertRaises(ValueError):self.invoke(log)
                self.assertEqual(self.invoke(log),{'ok':True});self.assertEqual(http.call_count,2)
            runtime.summarize(td,legal_grounding.dump,legal_grounding.read);self.assertEqual(legal_grounding.read(Path(td)/'usage_summary.json')['totals']['requests'],2)
    def test_limit_observation(self):
        l=runtime.Limiter(50,0);l.observe({'x-ratelimit-limit-requests':'100','x-ratelimit-limit-tokens':'20000','x-ratelimit-limit-project-tokens':'15000'});self.assertEqual((l.rpm,l.tpm),(50,15000));
        with self.assertRaises(ValueError):l.acquire(16000)
        l.stop()
        with self.assertRaises(InterruptedError):l.acquire(1)
    def test_rate_limit_retry(self):
        self.a.retries=1;self.a.limiter.wait=lambda s:None;self.a.limiter.cooldown=lambda s:None
        error=urllib.error.HTTPError(self.a.endpoint,429,'temporary',{'Retry-After':'0'},io.BytesIO(b'{"error":{"code":"rate_limit_exceeded"}}'))
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic'}),patch('urllib.request.urlopen',side_effect=[error,FakeResponse(self.reply)]) as http:
            self.assertEqual(self.invoke(Path(td)/'audit'/'fixture'/'auditor_0'),{'ok':True});self.assertEqual(http.call_count,2)
    def test_long_context_rate(self):
        r=copy.deepcopy(self.reply);r['usage']['prompt_tokens']=300000
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic'}),patch('urllib.request.urlopen',return_value=FakeResponse(r)):
            self.invoke(Path(td)/'audit'/'fixture'/'auditor_0');runtime.summarize(td,legal_grounding.dump,legal_grounding.read,legal_grounding.read(legal_grounding.ROOT/'prices_2026-11-25.json'));s=legal_grounding.read(Path(td)/'usage_summary.json');self.assertAlmostEqual(s['totals']['estimated_usd'],((298500+50+625)*2+500*1.5)/1e6)
if __name__=='__main__':unittest.main(verbosity=2)
