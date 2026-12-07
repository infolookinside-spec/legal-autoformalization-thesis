"""Offline end-to-end tests with real prepared graphs/sources, synthetic LLM replies.
Fixtures test contracts and runtime, never the correctness of legal assessments.
"""
import source_paths
import copy, json, os, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pipeline as v
import joint_grounding as j
import retrieval as ret
import adaptation as adapt
import runtime, legal_grounding, source_verification as sv
import compact_legal


def args(**kw):
    return SimpleNamespace(**({'threshold':50,'model':'gpt-6.1-terra','reviewer_model':None,'endpoint':'https://api.openai.com/v1/responses','rounds':5,'source_rounds':3,'reviewer_source_rounds':2,'validation_rounds':2,'adaptation_rounds':5,'cache_mode':'explicit','service_tier':'default','max_completion_tokens':None,'reasoning_state':False,'resume':True,'timeout':30,'retries':0,'max_retry_wait':0,'bytes_per_token':2.5,'limiter':runtime.Limiter(),'run_id':None}|kw))


def unpack(body):
    return tuple(json.loads(x['text'].split('(JSON):\n',1)[1]) for m in body['input'] for x in m['content'] if '(JSON):\n' in x['text'])


def joint_reply(body,*,law=None,assessment='SUPPORTED',rationale='',requests=(),definition=None):
    stable,dynamic=unpack(body);mid=stable['model_id'];sources={**stable['source_records'],**dynamic.get('additional_source_records',{})}
    law=law or next(k for k,r in sources.items() if r['kind'] not in ('STTR','official_document'))
    targets={t['target_key']:t for t in stable['targets']};io=[];maps=[]
    for key in dynamic['assigned_target_keys']:
        if targets[key]['level'] in j.IO_LEVELS:
            row={'target_key':key,'definition':'','semantic_constraints':[],'value_definitions':[],'evidence_refs':[],'unresolved_issues':[]}
            if definition and key==definition[0]:row.update(definition=definition[1],evidence_refs=[definition[2]])
            io.append(row)
        else:
            maps.append({'target_key':key,'assessment':assessment,'rationale':rationale,'basis':[] if assessment=='NON_NORMATIVE' else [{'source_id':law,'reason':'Synthetic contract test only.'}]})
    return {'model_id':mid,'io_records':io,'mappings':maps,'source_requests':list(requests)}


def joint_review(*,issues=(),candidates=()):return {'verdict':'REVISE' if issues else 'PASS','issues':list(issues),'adaptation_targets':list(candidates),'summary':'Synthetic global-review fixture.','notes':[]}
def adaptation_review(*,issues=()):return {'verdict':'REVISE' if issues else 'PASS','issues':list(issues),'summary':'Synthetic adaptation-review fixture.','notes':[]}
def provision_reply(body,items):
    stable,dynamic=unpack(body);return {'model_id':stable['model_id'],'local_provisions':[{'target_key':k,'adaptations':items} for k in dynamic['assigned_target_keys']]}

class Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=v.ROOT;cls.pp=cls.root/'verification_v50_preflight';cls.env=v.environment(cls.root,cls.pp);cls.cat=cls.env[-1];cls.small=v.context(cls.root,cls.pp,'SR Permit - BouwwerkSlopen',args(),cls.env);cls.large=v.context(cls.root,cls.pp,'Outcome - Dakkapel',args(),cls.env);cls.law=next(iter(cls.small.sources));cls.rule='R001';cls.io='I001'
    def config(self,a):return v.config_dict(a,self.root,self.env[-2],self.cat,self.pp)
    def definition(self):return {'request_type':'DEFINITION_LOOKUP','target_keys':[self.io],'source_ids':[],'document':'Bbl','term':'mantelzorg','reason':'Find the defined term.'}
    def simple(self,role,body):
        if role=='v50_joint_solver':return joint_reply(body)
        if role=='v50_joint_review':return joint_review()
        if role=='v50_adaptation_review':return adaptation_review()
        self.fail('Unexpected call '+role)
    def test_strict_replay_and_no_benchmark(self):
        a=args();cfg=self.config(a)
        with tempfile.TemporaryDirectory() as d,patch('compress_graph.compress',side_effect=AssertionError('runtime recompression')),patch('compress_graph.verify',side_effect=AssertionError('runtime benchmark')):
            c=v.context(self.root,self.pp,self.small.plan['model_id'],a,self.env)
            status,p=v.execute(c,a,cfg,Path(d),self.cat,transport=self.simple)
            self.assertEqual(status['status'],sv.READY);self.assertEqual(status['journal']['llm_calls'],2);self.assertEqual(set(p),{'legal_corpus.json','interface_contract.json'})
            no=lambda *_:self.fail('Unexpected new request on replay')
            again,q=v.execute(c,a,cfg,Path(d),self.cat,replay=True,transport=no);self.assertEqual((status,p),(again,q))
            # Strictly detect even a whitespace edit to public bytes.
            fp=Path(d)/'projection/interface_contract.json';fp.write_bytes(fp.read_bytes()+b'\n')
            with self.assertRaisesRegex(ValueError,'Public projection changed'):v.execute(c,a,cfg,Path(d),self.cat,replay=True,transport=no)
    def test_resume_after_interruption(self):
        a=args();cfg=self.config(a);calls=[]
        def stop(role,body):
            calls.append(role)
            if role=='v50_joint_review':raise RuntimeError('simulated interruption')
            return self.simple(role,body)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(RuntimeError,'interruption'):v.execute(self.small,a,cfg,Path(d),self.cat,transport=stop)
            seen=[]
            def resume(role,body):seen.append(role);return self.simple(role,body)
            status,_=v.execute(self.small,a,cfg,Path(d),self.cat,transport=resume)
            self.assertEqual(seen,['v50_joint_review']);self.assertEqual(status['journal']['llm_calls'],2)
    def test_retrieval_four_types_and_roundtrip(self):
        c=self.small
        direct={'request_type':'DIRECT_LOOKUP','target_keys':[self.io],'source_ids':[],'document':'local_omgevingsplan','article':'1.1','paragraph':None,'reason':'test outside scope'}
        ref={'request_type':'REFERENCE_LOOKUP','target_keys':[self.io],'source_ids':[c.reference_lookup_index[0]['source_id']],'direction':'BOTH','reason':'test explicit reference'}
        kw={'request_type':'KEYWORD_SEARCH','target_keys':[self.io],'source_ids':[],'document':'Bbl','query':'bouwwerk slopen','reason':'test lexical lookup'}
        req=[direct,ref,self.definition(),kw];new,event=ret.resolve_round(c,req,[],self.cat,'INITIAL')
        rows={r['request_type']:r for r in event['requests'].values()}
        self.assertEqual(rows['DIRECT_LOOKUP']['retrieval_status'],'OUTSIDE_SCOPE')
        for kind in ('REFERENCE_LOOKUP','DEFINITION_LOOKUP','KEYWORD_SEARCH'):self.assertEqual(rows[kind]['retrieval_status'],'RESOLVED')
        self.assertGreater(len(new.sources),len(c.sources));self.assertEqual(new.source_aliases[self.small.initial_source_ids and next(iter(c.canonical_sources))],self.law)
        again,other=ret.resolve_round(c,req,[],self.cat,'INITIAL');self.assertEqual(event,other);self.assertEqual(new.binding_sha256,again.binding_sha256)
        unchanged,duplicate=ret.resolve_round(new,[self.definition()],[event],self.cat,'INITIAL')
        self.assertEqual(unchanged.binding_sha256,new.binding_sha256);self.assertEqual(duplicate['requests'],{});self.assertEqual(duplicate['skipped_requests'][0]['status'],'ALREADY_SEARCHED');self.assertEqual(duplicate['reassessment_target_keys'],[])
        stable,dynamic=unpack(j.request_body(new));base_stable,_=unpack(j.request_body(c));self.assertEqual(stable,base_stable)
        merged={**stable['source_records'],**dynamic['additional_source_records']}
        for alias,record in new.sources.items():self.assertEqual(compact_legal.expand_literal(merged,alias),compact_legal.norm(record['text']))
    def test_io_only_unverified_source_and_budget(self):
        a=args(source_rounds=1);cfg=self.config(a);calls=[];returned=[]
        def fixture(role,body):
            calls.append((role,body['reasoning']['effort']));st,dy=unpack(body)
            if role=='v50_joint_solver':
                if len(calls)==1:return joint_reply(body,requests=[self.definition()])
                self.assertEqual(dy['assigned_target_keys'],[self.io]);self.assertEqual(dy['source_resolution_budget']['unified_rounds_remaining'],0)
                alias=next(iter(dy['additional_source_records']));returned.append(alias)
                return joint_reply(body,definition=(self.io,'Supplied descriptive meaning.',alias))
            if role=='v50_joint_review':return joint_review()
            if role=='v50_adaptation_review':
                self.assertIn(returned[0],st['source_records']);self.assertEqual(len(st['source_records']),2);return adaptation_review()
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            status,project=v.execute(self.small,a,cfg,Path(d),self.cat,transport=fixture)
            self.assertEqual(status['status'],sv.PENDING);self.assertEqual(status['pending_source_count'],1);self.assertEqual(status['frozen_legal_source_count'],2)
            q=v.read(Path(d)/sv.QUEUE);self.assertEqual(q['entries'][0]['mapping_targets'],[self.io]);self.assertEqual(status['journal']['llm_calls'],3)
            self.assertEqual(calls,[('v50_joint_solver','medium'),('v50_joint_solver','medium'),('v50_joint_review','high')])
            self.assertEqual(status['artifact_sha256'][sv.QUEUE],v.preflight.sha(Path(d)/sv.QUEUE));self.assertEqual(v.execute(self.small,a,cfg,Path(d),self.cat,replay=True,transport=lambda *_:self.fail('replayed call'))[0],status)
    def test_joint_review_reserve_and_targeted_repair(self):
        a=args(source_rounds=0,reviewer_source_rounds=1);cfg=self.config(a);calls=[];nreview=0;patches=0
        def fixture(role,body):
            nonlocal nreview,patches
            calls.append((role,body['reasoning']['effort']));st,dy=unpack(body)
            if role=='v50_joint_solver':
                patches+=1
                if patches==1:return joint_reply(body)
                self.assertEqual(dy['assigned_target_keys'],[self.io])
                if patches==2:return joint_reply(body,requests=[self.definition()])
                alias=next(iter(dy['additional_source_records']));return joint_reply(body,definition=(self.io,'Supplied descriptive meaning.',alias))
            if role=='v50_joint_review':
                nreview+=1
                return joint_review(issues=[{'target_keys':[self.io],'source_ids':[],'kind':'SOURCE_GAP','description':'Find exact definition.'}]) if nreview==1 else joint_review()
            if role=='v50_adaptation_review':return adaptation_review()
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            status,_=v.execute(self.small,a,cfg,Path(d),self.cat,transport=fixture);self.assertEqual(status['status'],sv.PENDING)
            reg=v.read(Path(d)/'registry.private.json');self.assertEqual([x['stage'] for x in reg['retrieval_rounds']],['REVIEWER']);self.assertEqual(status['journal']['llm_calls'],5)
            self.assertEqual([e for r,e in calls if r=='v50_joint_review'],['high','medium'])
    def test_high_large_and_adaptation_correction(self):
        a=args();cfg=self.config(a);calls=[];n=0;solves=0
        def fixture(role,body):
            nonlocal n,solves
            calls.append((role,body['reasoning']['effort']));st,dy=unpack(body)
            if role=='v50_joint_solver':return joint_reply(body,assessment='SOURCE_GAP',rationale='Fixture residual.')
            if role=='v50_joint_review':return joint_review(candidates=[self.rule])
            if role=='v50_adaptation_solver':
                solves+=1
                self.assertEqual(dy['assigned_target_keys'],[self.rule]);self.assertNotIn('additional_source_records',dy);self.assertNotIn('catalog_index',st)
                return provision_reply(body,[] if solves==1 else [{'type':'NORMATIVE_ADAPTATION','source_ids':[next(iter(st['source_records']))],'instruction':'Apply the scoped additional substantive requirement when relevant.'}])
            if role=='v50_adaptation_review':
                n+=1
                if n==1:return adaptation_review(issues=[{'target_keys':[self.rule],'source_ids':[],'kind':'MISSING_PROVISION','description':'Fixture defect.'}])
                return adaptation_review()
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            status,p=v.execute(self.large,a,cfg,Path(d),self.cat,transport=fixture)
            self.assertIn(status['status'],(sv.READY,sv.PENDING));self.assertEqual(status['model_class'],'ADAPTED');self.assertEqual(status['adaptation_count'],1);self.assertEqual(status['journal']['llm_calls'],6)
            self.assertEqual(calls,[('v50_joint_solver','high'),('v50_joint_review','high'),('v50_adaptation_solver','medium'),('v50_adaptation_review','high'),('v50_adaptation_solver','medium'),('v50_adaptation_review','medium')]);self.assertIn('reference_adaptations.json',p)
            self.assertNotIn('target_key',runtime.canonical(p['reference_adaptations.json']))
            self.assertEqual(v.execute(self.large,a,cfg,Path(d),self.cat,replay=True,transport=lambda *_:self.fail('replayed call'))[0],status)
    def test_validation_retry_and_no_change_exhaustion(self):
        a=args(rounds=2);cfg=self.config(a);calls=[]
        issue={'target_keys':[self.rule],'source_ids':[],'kind':'OTHER','description':'Fixture defect.'}
        def fixture(role,body):
            calls.append(role)
            if role=='v50_joint_solver':
                reply=joint_reply(body)
                if calls.count(role)==1:reply['io_records'].pop()
                return reply
            if role=='v50_joint_review':return joint_review(issues=[issue])
            if role=='v50_adaptation_solver':
                st,dy=unpack(body);self.assertEqual(st['outstanding_joint_issues'],[issue]);self.assertEqual(dy['assigned_target_keys'],[self.rule]);return provision_reply(body,[])
            if role=='v50_adaptation_review':return adaptation_review()
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            status,p=v.execute(self.small,a,cfg,Path(d),self.cat,transport=fixture)
            self.assertIsNotNone(p);self.assertEqual(status['joint_exit_reason'],'REPAIR_BUDGET_EXHAUSTED');self.assertEqual(status['joint_review_verdict'],'REVISE');self.assertEqual(status['outstanding_joint_issue_count'],1)
            self.assertEqual(calls.count('v50_joint_solver'),4);self.assertEqual(calls.count('v50_joint_review'),1)
            self.assertEqual(v.execute(self.small,a,cfg,Path(d),self.cat,replay=True,transport=lambda *_:self.fail('replayed call'))[0],status)
    def test_zero_joint_budget_and_adaptation_failure(self):
        a=args(rounds=0,adaptation_rounds=0);cfg=self.config(a)
        issue={'target_keys':[self.rule],'source_ids':[],'kind':'LEGAL_MISMATCH','description':'Fixture defect.'}
        def fixture(role,body):
            if role=='v50_joint_solver':return joint_reply(body)
            if role=='v50_joint_review':return joint_review(issues=[issue])
            if role=='v50_adaptation_solver':return provision_reply(body,[])
            if role=='v50_adaptation_review':return adaptation_review(issues=[{**issue,'kind':'MISSING_PROVISION'}])
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            status,p=v.execute(self.small,a,cfg,Path(d),self.cat,transport=fixture);self.assertIsNone(p);self.assertEqual(status['reason'],'ADAPTATION_REPAIR_BUDGET_EXHAUSTED')
            reg=v.read(Path(d)/'registry.private.json');self.assertEqual(reg['joint_freeze']['joint_exit_reason'],'REPAIR_BUDGET_EXHAUSTED');self.assertEqual(reg['joint_review']['review']['verdict'],'REVISE')
    def test_exhaustion_does_not_bypass_structural_gate(self):
        a=args(rounds=0);cfg=self.config(a)
        issue={'target_keys':[self.rule],'source_ids':[],'kind':'OTHER','description':'Fixture defect.'}
        def fixture(role,body):
            if role=='v50_joint_review':return joint_review(issues=[issue])
            return self.simple(role,body)
        with tempfile.TemporaryDirectory() as d,patch('pipeline.prepare_freeze',return_value=(None,[],[{'kind':'EXTERNAL_OUTPUT_CONTRACT_REQUIRED'}])):
            status,p=v.execute(self.small,a,cfg,Path(d),self.cat,transport=fixture);self.assertIsNone(p);self.assertEqual(status['reason'],'JOINT_FREEZE_SOURCE_OR_INTERFACE_GATE')
    def test_exhaustion_preserves_unresolved_io_and_non_normative(self):
        a=args(rounds=0);cfg=self.config(a)
        issue={'target_keys':[self.io,self.rule],'source_ids':[],'kind':'SEMANTIC_MISMATCH','description':'Fixture defect.'}
        def fixture(role,body):
            if role=='v50_joint_solver':
                reply=joint_reply(body);reply['mappings'][0].update(assessment='NON_NORMATIVE',rationale='Fixture technical classification.',basis=[]);reply['io_records'][0]['unresolved_issues']=[{'description':'Unresolved fixture meaning'}];return reply
            if role=='v50_joint_review':return joint_review(issues=[issue])
            if role=='v50_adaptation_review':
                st,_=unpack(body);self.assertEqual(st['initial_adaptation_candidates'],[]);self.assertEqual(len(st['unresolved_io_issues']),1);return adaptation_review(issues=[{**issue,'kind':'INTERFACE_DEFECT'}])
            if role=='v50_adaptation_solver':
                _,dy=unpack(body);self.assertNotIn(self.rule,dy['assigned_target_keys']);return provision_reply(body,[])
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            status,p=v.execute(self.small,a,cfg,Path(d),self.cat,transport=fixture);self.assertIsNone(p);self.assertEqual(status['reason'],'ADAPTATION_REPAIR_BUDGET_EXHAUSTED');self.assertEqual(status['adaptation_attempts_used'],5)
    def test_frozen_defect_uses_adaptation_budget(self):
        a=args();cfg=self.config(a)
        def fixture(role,body):
            if role=='v50_joint_solver':return joint_reply(body,assessment='UNRESOLVED',rationale='Fixture residual.')
            if role=='v50_adaptation_review':return adaptation_review(issues=[{'target_keys':[self.io],'source_ids':[],'kind':'INTERFACE_DEFECT','description':'Fixture immutable interface defect.'}])
            if role=='v50_adaptation_solver':return provision_reply(body,[])
            return self.simple(role,body)
        with tempfile.TemporaryDirectory() as d:
            status,p=v.execute(self.small,a,cfg,Path(d),self.cat,transport=fixture);self.assertIsNone(p);self.assertEqual(status['reason'],'ADAPTATION_REPAIR_BUDGET_EXHAUSTED');self.assertEqual(status['adaptation_attempts_used'],5)
    def test_fixture_cannot_export(self):
        a=args();cfg=self.config(a)
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);v.dump(d/'run_configuration.json',cfg);v.execute(self.small,a,cfg,d,self.cat,transport=self.simple)
            with self.assertRaises(ValueError):v.verify_candidate(self.root,self.pp,d,self.small.plan['model_id'],env=self.env)
    def test_http_transport_and_human_approval(self):
        import io, contextlib
        a=args(source_rounds=1);cfg=self.config(a);seen=[];mid=self.small.plan['model_id']
        class Response(io.BytesIO):
            headers={}
        def http(req,timeout):
            body=json.loads(req.data);seen.append(body);i=len(seen);st,dy=unpack(body)
            if i==1:text='{'  # completed but malformed output, must be journalled
            elif i==2:text=json.dumps(joint_reply(body,requests=[self.definition()]))
            elif i==3:text=json.dumps(joint_reply(body,definition=(self.io,'Supplied descriptive meaning.',next(iter(dy['additional_source_records'])))))
            elif i==4:text=json.dumps(joint_review())
            else:self.fail('Unexpected HTTP call')
            return Response(json.dumps({'status':'completed','model':a.model,'service_tier':'default','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':text}]}],'usage':{'input_tokens':2000,'output_tokens':100,'input_tokens_details':{'cached_tokens':1000},'output_tokens_details':{'reasoning_tokens':20}}}).encode())
        with tempfile.TemporaryDirectory() as d,contextlib.redirect_stdout(io.StringIO()),patch.dict(os.environ,{'OPENAI_API_KEY':'offline-fixture'}),patch('runtime.emit'):
            out=Path(d)/'run';folder=out/'audit'/mid;folder.mkdir(parents=True);v.dump(folder/'run_configuration.json',cfg)
            with patch('runtime.urllib.request.urlopen',side_effect=http):
                status,_=v.execute(self.small,a,cfg,folder,self.cat)
            self.assertEqual(len(seen),4);self.assertEqual(status['status'],sv.PENDING);self.assertEqual(status['journal']['llm_calls'],4)
            self.assertEqual(len(list((folder/'calls/checkpoints').glob('*/receipts/*/usage.json'))),4)
            with patch('runtime.urllib.request.urlopen',side_effect=AssertionError('No HTTP on replay or export')):
                self.assertEqual(v.verify_candidate(self.root,self.pp,folder,mid,env=self.env)[0],status)
                q=v.read(folder/sv.QUEUE);att=sv.attestation_template(q);attfile=Path(d)/'attestations.json';v.dump(attfile,att)
                f=SimpleNamespace(prepared=str(source_paths.prepared(self.root)),preflight=str(self.pp),audit=str(out),select=mid,provisional_sha=status['approval_sha256'],verification_file=str(attfile))
                with self.assertRaises(ValueError):v.finalize_sources(f)
                for item in att:item.update(text_verified=True,structure_verified=True,historical_alignment_verified=True,reviewer='OFFLINE TEST ONLY',evidence='Synthetic transport fixture')
                v.dump(attfile,att);v.finalize_sources(f);ready=v.read(folder/'status.json');self.assertEqual(ready['status'],sv.READY)
                self.assertNotEqual(ready['approval_sha256'],status['approval_sha256'])
                e=SimpleNamespace(prepared=f.prepared,preflight=f.preflight,audit=f.audit,select=mid,approve_sha='wrong',out=str(Path(d)/'export'))
                with self.assertRaises(ValueError):v.export(e)
                e.approve_sha=ready['approval_sha256'];v.export(e)
                self.assertEqual({p.name for p in (Path(e.out)/mid).iterdir()},{'legal_corpus.json','interface_contract.json'})

    def test_response_tamper(self):
        a=args();cfg=self.config(a)
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);v.execute(self.small,a,cfg,d,self.cat,transport=self.simple);p=next((d/'calls').glob('*v50_joint_review.response.json'));r=v.read(p);r['unrelated']='tampered';v.dump(p,r)
            with self.assertRaisesRegex(ValueError,'Journal replay mismatch'):v.execute(self.small,a,cfg,d,self.cat,replay=True,transport=lambda *_:self.fail('replayed call'))

if __name__=='__main__':unittest.main()
