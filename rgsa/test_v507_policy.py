"""Scoped grounding and bounded local completion; offline behavioural-policy fixtures.
These are not a legal re-assessment of the Graus models or a live LLM run.
"""
import copy, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import v50_runtime as v
import v50_joint as j
import v50_adaptation as ad
import v50_prompt_context as pc
import runtime
import test_v50_runtime as fx
from test_v50_runtime import args,unpack,joint_reply,joint_review,adaptation_review,provision_reply


def issue(key='R001',kind='LEGAL_MISMATCH',desc='A substantive fixture discrepancy.',ce=None):
    row={'target_keys':[key],'source_ids':[],'kind':kind,'description':desc}
    if ce:row['counterexample_id']=ce
    return row


class ScopedAdaptation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx.Runtime.setUpClass();cls.fx=fx.Runtime();cls.c=cls.fx.small;cls.large=cls.fx.large
    def run_fixture(self,fn,*,ctx=None,**kw):
        ctx=ctx or self.c;a=args(**kw);cfg=self.fx.config(a)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);status,p=v.execute(ctx,a,cfg,path,self.fx.cat,transport=fn)
            events=[v.read(x) for x in sorted((path/'events').glob('*.json'))]
            reg=v.read(path/'registry.private.json')
            self.assertEqual(v.execute(ctx,a,cfg,path,self.fx.cat,replay=True,transport=lambda *_:self.fail('Unexpected replay call')),(status,p))
            return status,p,events,reg
    def test_ce_limit_with_paraphrase_and_valid_revise_handoff(self):
        calls=[];review_calls=0
        def fixture(role,body):
            nonlocal review_calls
            st,dy=unpack(body)
            if role=='v50_joint_solver':
                calls.append(dy['assigned_target_keys']);return joint_reply(body,rationale=f'Scoped fixture revision {len(calls)}.')
            if role=='v50_joint_review':
                review_calls+=1
                if review_calls>1:
                    ledger=next(f for f in dy['feedback'] if f.get('kind')=='COUNTEREXAMPLE_LEDGER')
                    self.assertEqual(ledger['prior_objections'][0]['repairs_used'],review_calls-1)
                return joint_review(issues=[issue(desc=f'Paraphrased witness {review_calls}.',ce='CE001')])
            if role=='v50_adaptation_solver':
                self.assertEqual(st['joint_review_verdict'],'REVISE');self.assertEqual(st['joint_exit_reason'],'COUNTEREXAMPLE_LIMIT_REACHED')
                self.assertEqual(st['outstanding_joint_issues'][0]['counterexample_id'],'CE001');return provision_reply(body,[])
            if role=='v50_adaptation_review':return adaptation_review()
            self.fail(role)
        status,p,events,reg=self.run_fixture(fixture)
        self.assertIsNotNone(p);self.assertEqual(calls[1:],[['R001'],['R001']]);self.assertEqual(review_calls,3)
        self.assertEqual(status['joint_exit_reason'],'COUNTEREXAMPLE_LIMIT_REACHED');self.assertEqual(status['joint_review_verdict'],'REVISE')
        self.assertEqual(status['outstanding_joint_issue_count'],1)
        ev=next(e['data'] for e in events if e['kind']=='JOINT_EXIT');self.assertEqual(ev['objection_ledger']['CE001']['repairs_used'],2)
        self.assertTrue(any(e['kind']=='JOINT_COUNTEREXAMPLE_DEFERRED' for e in events))
    def test_distinct_objection_can_still_be_repaired(self):
        calls=[];reviews=0
        def fixture(role,body):
            nonlocal reviews
            st,dy=unpack(body)
            if role=='v50_joint_solver':
                calls.append(dy['assigned_target_keys']);return joint_reply(body,rationale=f'Fixture revision {len(calls)}.')
            if role=='v50_joint_review':
                reviews+=1;rows=[issue(desc=f'Changed witness {reviews}.',ce='CE001')]
                if reviews==3:rows.append(issue('R002',desc='Independent material objection.',ce='CE002'))
                return joint_review(issues=rows)
            if role=='v50_adaptation_solver':return provision_reply(body,[])
            return adaptation_review()
        status,p,events,_=self.run_fixture(fixture)
        self.assertIsNotNone(p);self.assertEqual(calls[1:],[['R001'],['R001'],['R002']]);self.assertEqual(reviews,4)
        ev=next(e['data'] for e in events if e['kind']=='JOINT_EXIT');self.assertEqual(ev['objection_ledger']['CE001']['repairs_used'],2);self.assertEqual(ev['objection_ledger']['CE002']['repairs_used'],1)
    def test_exact_duplicate_fallback_and_noop_reviewer(self):
        row=issue();nreview=0;patches=0
        def fixture(role,body):
            nonlocal nreview,patches
            if role=='v50_joint_solver':patches+=1;return joint_reply(body)
            if role=='v50_joint_review':nreview+=1;return joint_review(issues=[row])
            if role=='v50_adaptation_solver':return provision_reply(body,[])
            return adaptation_review()
        status,_,events,_=self.run_fixture(fixture)
        self.assertEqual(nreview,1);self.assertEqual(patches,3);self.assertEqual(status['joint_exit_reason'],'COUNTEREXAMPLE_LIMIT_REACHED')
        self.assertEqual(len([e for e in events if e['kind']=='JOINT_REPAIR_NO_CHANGE']),2)
        self.assertNotEqual(v.issue_key(row),v.issue_key({**row,'description':'Another material question.'}))
    def test_synthetic_permission_and_addressed_validation_retry(self):
        solves=[];review_rounds=[];syn={'type':'SYNTHETIC_NORM','source_ids':[],'instruction':'Apply the scoped additional requirement.'}
        def fixture(role,body):
            st,dy=unpack(body)
            if role=='v50_joint_solver':return joint_reply(body)
            if role=='v50_joint_review':return joint_review(candidates=['R001'])
            if role=='v50_adaptation_solver':
                n=dy['adaptation_attempt'];solves.append(n);self.assertEqual(dy['synthetic_allowed_targets'],['R001'] if n>=2 else [])
                self.assertEqual(dy['max_adaptation_attempts'],5)
                # Premature synthesis fails validation; retry is still attempt 1.
                return provision_reply(body,[syn] if len(solves)==1 or n>=2 else [])
            if role=='v50_adaptation_review':
                review_rounds.append(dy['adaptation_attempt'])
                return adaptation_review() if dy['local_provisions'] else adaptation_review(issues=[{**issue(kind='MISSING_PROVISION'),'synthetic_allowed':True,'repair_hint':'No adequate anchored alternative for this fixture effect.'}])
            self.fail(role)
        status,p,events,_=self.run_fixture(fixture)
        self.assertEqual(solves,[1,1,2]);self.assertEqual(review_rounds,[1,2]);self.assertEqual(status['adaptation_attempts_used'],2)
        self.assertEqual(p['reference_adaptations.json']['adaptations'][0]['type'],'SYNTHETIC_NORM')
        invalid=[e['data'] for e in events if e['kind']=='VALIDATION_ERROR'];self.assertEqual(len(invalid),1);self.assertIn('not authorized',invalid[0]['error'])
        attempts=[e['data'] for e in events if e['kind']=='ADAPTATION_ATTEMPT'];self.assertEqual([x['synthetic_allowed_targets'] for x in attempts],[[],['R001']])
    def test_five_attempts_for_irreparable_interface_and_mapping_defects(self):
        solves=[];reviews=[];frozen=[]
        def fixture(role,body):
            st,dy=unpack(body)
            if role=='v50_joint_solver':return joint_reply(body)
            if role=='v50_joint_review':return joint_review(candidates=['R001'])
            if role=='v50_adaptation_solver':
                n=dy['adaptation_attempt'];solves.append(n);frozen.append(runtime.digest([st['frozen_interface'],st['frozen_mapping'],st['source_records']]))
                return provision_reply(body,[{'type':'NORMATIVE_ADAPTATION','source_ids':[next(iter(st['source_records']))],'instruction':f'Apply scoped fixture modification number {n}.'}])
            if role=='v50_adaptation_review':
                reviews.append(dy['adaptation_attempt']);return adaptation_review(issues=[issue('I001','INTERFACE_DEFECT'),issue('R001','MAPPING_DEFECT')])
            self.fail(role)
        status,p,events,reg=self.run_fixture(fixture)
        self.assertIsNone(p);self.assertEqual(solves,[1,2,3,4,5]);self.assertEqual(reviews,solves);self.assertEqual(len(set(frozen)),1)
        self.assertEqual(status['reason'],'ADAPTATION_REPAIR_BUDGET_EXHAUSTED');self.assertEqual(status['adaptation_attempts_used'],5)
        self.assertEqual(reg['phase'],'ADAPTATION_EXHAUSTED');self.assertEqual(reg['adaptation_review']['review']['verdict'],'REVISE');self.assertEqual(reg['adaptation_attempts_used'],5)
    def test_no_normative_owner_does_not_invent_provisions(self):
        calls=[]
        def fixture(role,body):
            calls.append(role)
            if role=='v50_joint_solver':return joint_reply(body,assessment='NON_NORMATIVE',rationale='Fixture technical operation.')
            if role=='v50_joint_review':return joint_review(issues=[issue('OUTPUT','SEMANTIC_MISMATCH')])
            if role=='v50_adaptation_review':return adaptation_review(issues=[issue('OUTPUT','INTERFACE_DEFECT')])
            self.fail('Must not invent an eligible owner')
        status,p,events,_=self.run_fixture(fixture,rounds=0)
        self.assertIsNone(p);self.assertEqual(status['adaptation_attempts_used'],5);self.assertEqual(calls,['v50_joint_solver','v50_joint_review','v50_adaptation_review'])
        self.assertEqual(len([e for e in events if e['kind']=='ADAPTATION_NO_ELIGIBLE_OWNER']),4)
    def test_output_scope_evidence_and_dependency_routing(self):
        c=self.large;state=j.apply_patch(c,j.blank_state(c),joint_reply(j.request_body(c)))
        terminal=next(n for n in c.graph['nodes'] if n['id']==c.graph['terminal']);terminal_keys={r['target_key'] for r in terminal['rules']}
        for k in terminal_keys:state['mappings'][k].update(assessment='NON_NORMATIVE',rationale='Fixture technical result encoding.',basis=[])
        owners=ad.repair_targets(c,state,adaptation_review(issues=[issue('OUTPUT','INTERFACE_DEFECT')]))
        self.assertTrue(owners);self.assertTrue(set(owners)<=ad.eligible(state));self.assertFalse(set(owners)&terminal_keys)
        stable,_=unpack(j.request_body(c));row=stable['interface_evidence']['output'];old=c.evidence['output']['external_contract']
        self.assertEqual(row['external_contract']['allowed_labels'],old['allowed_labels']);self.assertNotIn('label_semantics',row['external_contract']);self.assertEqual(row['external_contract']['status'],'DECLARED_OUTPUT_VALUES')
        freeze,issues,gates=v.prepare_freeze(c,state,j.validate_review(c,state,joint_review()))
        self.assertEqual((issues,gates),([],[]));stable,dyn=unpack(ad.request_body(c,state,freeze,{},role='review',model='gpt-6.1-terra'))
        self.assertEqual(stable['sttr_evidence'],pc.adaptation_sttr(c.prompt_evidence));self.assertFalse(dyn['synthetic_allowed_targets']);self.assertNotIn('local_table_evidence',runtime.canonical(stable))
        self.assertEqual(freeze['interface_contract']['output']['external_contract']['status'],old['status'])
    def test_counterexample_cap_cannot_bypass_hard_gate(self):
        def fixture(role,body):
            if role=='v50_joint_solver':return joint_reply(body)
            if role=='v50_joint_review':return joint_review(issues=[issue(ce='CE001')])
            self.fail('Unexpected adaptation after hard gate')
        with patch('v50_runtime.prepare_freeze',return_value=(None,[],[{'kind':'EXTERNAL_OUTPUT_CONTRACT_REQUIRED'}])):
            status,p,events,_=self.run_fixture(fixture)
        self.assertIsNone(p);self.assertEqual(status['reason'],'JOINT_FREEZE_SOURCE_OR_INTERFACE_GATE');self.assertTrue(any(e['kind']=='JOINT_COUNTEREXAMPLE_DEFERRED' for e in events))

if __name__=='__main__':unittest.main()
