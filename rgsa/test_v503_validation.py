"""Regressions for structural-only v5 validation and target-local recovery."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import v50_runtime as v
import v50_joint as j
import v50_retrieval as ret
import v50_adaptation as adapt
import v50_validation as validation
import semantic_alignment as sem
import reference_input_semantics as inp
import runtime
import test_v50_runtime as fixtures
from test_v50_runtime import args,unpack,joint_reply,joint_review,adaptation_review,provision_reply

class CleanValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.Runtime.setUpClass();cls.fx=fixtures.Runtime();cls.c=cls.fx.small;cls.large=cls.fx.large
        cls.io=cls.fx.io;cls.rule=cls.fx.rule;cls.law=cls.fx.law
    def reply(self,c=None):return joint_reply(j.request_body(c or self.c))
    def run_fixture(self,fn,**kw):
        a=args(**kw);cfg=self.fx.config(a)
        with tempfile.TemporaryDirectory() as d:
            status,p=v.execute(self.c,a,cfg,Path(d),self.fx.cat,transport=fn)
            events=[v.read(x) for x in sorted((Path(d)/'events').glob('*.json'))]
            replay=v.execute(self.c,a,cfg,Path(d),self.fx.cat,replay=True,transport=lambda *_:self.fail('replayed call'))
            self.assertEqual(replay,(status,p));return status,p,events
    def test_partial_definition_and_null_with_local_evidence(self):
        c=self.large; row=next(x for x in c.evidence['inputs'] if x.get(inp.ID_FIELD) and any(g['category'] is True for g in x['groups']))
        key=row['target_key'];rid=row[inp.ID_FIELD];reply=self.reply(c);rec=next(x for x in reply['io_records'] if x['target_key']==key)
        rec.update(definition='If information is absent, then the supplied fact is not established.',evidence_refs=[rid],value_definitions=[{'category':True,'definition':'An affirmative supplied fact.','evidence_refs':[rid]}],unresolved_issues=[{'category':True,'description':'The precise legal scope remains uncertain.'}])
        with patch('reference_input_semantics.reported_fact_candidate',side_effect=AssertionError('legacy heuristic called')):
            state=j.apply_patch(c,j.blank_state(c),reply)
            self.assertTrue(j.validate_state(c,state));review=j.validate_review(c,state,joint_review());f=j.freeze_selection(c,state,review)
        self.assertEqual(f['unresolved_io_issues'][0]['category'],True)
        self.assertIn('If information is absent',runtime.canonical(f['interface_contract']))
        # Category-specific null clarification is allowed only if null is an
        # independently established category. Do not enlarge an actual domain.
        synthetic=copy.deepcopy(row);synthetic['groups'].append({'category':None})
        missing=copy.deepcopy(rec);missing['value_definitions'][0]['category']=None;missing['unresolved_issues'][0]['category']=None
        self.assertEqual(validation.io_record(missing,synthetic,c),missing)
        with self.assertRaisesRegex(ValueError,'outside domain'):validation.io_record(missing,row,c)
    def test_unknown_category_and_unknown_evidence_still_rejected(self):
        r=self.reply();row=r['io_records'][0];key=row['target_key'];row['value_definitions']=[{'category':'NOT_IN_DOMAIN','definition':'Text.','evidence_refs':[self.law]}]
        state,pending,errors,_=j.collect_patch(self.c,j.blank_state(self.c),r)
        self.assertEqual(pending,[key]);self.assertEqual(len(state['mappings'])+len(state['io_records']),len(self.c.targets)-1);self.assertIn('outside domain',errors[0]['description'])
        row['value_definitions']=[];row.update(definition='Text.',evidence_refs=['NONEXISTENT'])
        _,pending,errors,_=j.collect_patch(self.c,j.blank_state(self.c),r);self.assertEqual(pending,[key]);self.assertIn('NONEXISTENT',errors[0]['description'])
    def test_partial_duplicate_readonly_and_invalid_replacement(self):
        r=self.reply();old=j.apply_patch(self.c,j.blank_state(self.c),r);key=self.io;other=self.rule
        rec=copy.deepcopy(old['io_records'][key]);rec.update(definition='Text.',evidence_refs=['BAD'])
        readonly=copy.deepcopy(old['mappings'][other]);readonly['basis'][0]['reason']='Attempted readonly edit'
        reply={'model_id':old['model_id'],'io_records':[rec,copy.deepcopy(rec)],'mappings':[readonly],'source_requests':[]}
        st,pending,errors,_=j.collect_patch(self.c,old,reply,[key]);self.assertEqual(st,old);self.assertEqual(pending,[key]);self.assertTrue(any('Duplicate' in e['description'] for e in errors));self.assertTrue(any(not e['target_keys'] for e in errors))
        reply['io_records']=[rec];st,pending,errors,_=j.collect_patch(self.c,old,reply,[key]);self.assertEqual(st,old);self.assertEqual(pending,[key]);self.assertIn('BAD',errors[0]['description'])
    def test_runtime_only_one_joint_target_retried(self):
        calls=[]
        def fixture(role,body):
            stable,dyn=unpack(body);calls.append((role,list(dyn['assigned_target_keys'])))
            if role=='v50_joint_solver':
                reply=joint_reply(body)
                if len(calls)==1:
                    row=next(r for r in reply['io_records'] if r['target_key']==self.io);row.update(definition='Text.',evidence_refs=['BAD'])
                else:
                    self.assertEqual(dyn['assigned_target_keys'],[self.io]);self.assertEqual(len(dyn['io_records'])+len(dyn['mappings']),len(self.c.targets)-1)
                    self.assertTrue(any('BAD' in e['description'] for e in dyn['feedback'] if e.get('kind')=='VALIDATION_ERROR'))
                return reply
            return joint_review() if role=='v50_joint_review' else adaptation_review()
        st,p,events=self.run_fixture(fixture);self.assertIsNotNone(p);self.assertEqual(calls[1][1],[self.io]);self.assertEqual(st['journal']['llm_calls'],3)
        ev=next(e['data'] for e in events if e['kind']=='VALIDATION_ERROR');self.assertEqual(len(ev['accepted_target_keys']),len(self.c.targets)-1)
    def test_invalid_source_request_ignored_not_retry(self):
        def fixture(role,body):
            if role=='v50_joint_solver':return joint_reply(body,requests=[{'request_type':'DIRECT_LOOKUP','target_keys':[self.io],'source_ids':['UNKNOWN'],'document':'Bbl','article':'2.27','paragraph':None,'reason':'test'}])
            if role=='v50_joint_review':
                _,dy=unpack(body);self.assertEqual(dy['feedback'][0]['kind'],'SOURCE_REQUESTS_REJECTED');self.assertEqual(dy['feedback'][0]['requests'][0]['article'],'2.27');return joint_review()
            return adaptation_review()
        st,p,events=self.run_fixture(fixture);self.assertIsNotNone(p);self.assertEqual(st['journal']['llm_calls'],2);self.assertTrue(any(e['kind']=='REQUEST_REJECTED' for e in events));self.assertFalse(any(e['kind']=='VALIDATION_ERROR' for e in events))
    def test_source_budget_exhausted_does_not_invalidate_mapping(self):
        def fixture(role,body):
            if role=='v50_joint_solver':return joint_reply(body,requests=[self.fx.definition()])
            return joint_review() if role=='v50_joint_review' else adaptation_review()
        st,p,events=self.run_fixture(fixture,source_rounds=0);self.assertIsNotNone(p);self.assertEqual(st['journal']['llm_calls'],2);self.assertTrue(any(e['kind']=='REQUEST_REJECTED' for e in events))
    def test_empty_search_skips_solver_and_feedback_reaches_review(self):
        q={'request_type':'DIRECT_LOOKUP','target_keys':[self.io],'source_ids':[],'document':'local_omgevingsplan','article':'9999.9999','paragraph':None,'reason':'test missing source'}
        def fixture(role,body):
            if role=='v50_joint_solver':return joint_reply(body,requests=[q])
            if role=='v50_joint_review':
                _,dy=unpack(body);self.assertEqual(dy['feedback'][0]['requests'][0]['status'],'NOT_FOUND');return joint_review()
            return adaptation_review()
        st,p,events=self.run_fixture(fixture);self.assertIsNotNone(p);self.assertEqual(st['journal']['llm_calls'],2);self.assertTrue(any(e['kind']=='SOURCE_REASSESSMENT_SKIPPED' for e in events))
    def test_repeat_and_same_round_grouping(self):
        q=self.fx.definition();other={**q,'target_keys':[self.rule],'reason':'Another affected target'}
        c,receipt=ret.resolve_round(self.c,[q,other],[],self.fx.cat,'INITIAL')
        self.assertEqual(len(receipt['requests']),1);r=next(iter(receipt['requests'].values()));self.assertEqual(set(r['target_keys']),{self.io,self.rule});self.assertEqual(len(r['target_questions']),2)
        new,repeated=ret.resolve_round(c,[q],[receipt],self.fx.cat,'INITIAL');self.assertEqual(new.binding_sha256,c.binding_sha256);self.assertFalse(repeated['requests']);self.assertFalse(repeated['reassessment_target_keys']);self.assertEqual(repeated['skipped_requests'][0]['status'],'ALREADY_SEARCHED')
    def test_adaptation_partial_and_natural_comparison(self):
        candidates=[k for k,t in self.c.targets.items() if t['level']=='RULE'];self.assertGreaterEqual(len(candidates),2);first,second=candidates[:2];calls=[]
        def fixture(role,body):
            st,dy=unpack(body)
            if role=='v50_joint_solver':return joint_reply(body)
            if role=='v50_joint_review':return joint_review(candidates=[first,second])
            if role=='v50_adaptation_solver':
                assigned=dy['assigned_target_keys'];calls.append(list(assigned));r=provision_reply(body,[{'type':'NORMATIVE_ADAPTATION','source_ids':[next(iter(st['source_records']))],'instruction':'Apply the exception where height < 2 m.\nOtherwise assess the stated threshold.'}])
                if len(calls)==1:
                    row=next(x for x in r['local_provisions'] if x['target_key']==second);row['adaptations']=[{'type':'NORMATIVE_ADAPTATION','source_ids':['BAD'],'instruction':'Invalid anchor.'}]
                else:
                    self.assertEqual(assigned,[second]);self.assertIn(first,dy['local_provisions'])
                return r
            return adaptation_review()
        st,p,events=self.run_fixture(fixture);self.assertIsNotNone(p);self.assertEqual(calls,[[first,second],[second]]);self.assertIn('height < 2 m',runtime.canonical(p['reference_adaptations.json']));self.assertEqual(st['journal']['llm_calls'],5)
    def test_partial_repair_exhaustion_cannot_freeze(self):
        def fixture(role,body):
            self.assertEqual(role,'v50_joint_solver');r=joint_reply(body);row=next(x for x in r['io_records'] if x['target_key']==self.io);row.update(definition='Invalid evidence.',evidence_refs=['BAD']);return r
        st,p,events=self.run_fixture(fixture,validation_rounds=1);self.assertIsNone(p);self.assertEqual(st['reason'],'JOINT_SOLVER_VALIDATION_BUDGET_EXHAUSTED');self.assertEqual(st['pending_targets'],[self.io]);self.assertFalse(any(e['kind']=='JOINT_REVIEW' for e in events))
    def test_private_artifact_checks_preserved(self):
        for bad in ('DMN rule', 'R001 denotes an operation', 'STTR_TEXT_1', '__GRAUS_OTHER__', '<decisionTable>'):
            with self.assertRaises(ValueError):validation.public_text(bad,self.c)
        for ok in ('If X, then Y.', 'The area is < 2 m.', 'A legal category can be Vergunningplicht.', 'The supplied text contains a term.'):
            self.assertTrue(validation.public_text(ok,self.c))

if __name__=='__main__':unittest.main()
