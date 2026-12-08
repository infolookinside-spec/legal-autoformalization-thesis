import copy, unittest, json
from pathlib import Path
import joint_grounding as j
import semantic_alignment as s
import runtime

class JointContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c=j.make_context(j.ROOT,'Outcome - BouwwerkVeranderen')
        cls.large=j.make_context(j.ROOT,'Outcome - Dakkapel')
        cls.small=j.make_context(j.ROOT,'SR Permit - BouwwerkSlopen')
        cls.io=next(k for k,t in cls.c.targets.items() if t['level']=='INPUT')
        cls.rule=next(k for k,t in cls.c.targets.items() if t['level']=='RULE')
        cls.law=next(k for k,v in cls.c.sources.items() if v['kind'] not in ('STTR','official_document'))
    def reply(self,c=None):
        c=c or self.c
        return {'model_id':c.plan['model_id'],'io_records':[{'target_key':k,'definition':'','semantic_constraints':[],'value_definitions':[],'evidence_refs':[],'unresolved_issues':[]} for k,t in c.targets.items() if t['level'] in j.IO_LEVELS],'mappings':[{'target_key':k,'assessment':'NON_NORMATIVE','rationale':'Synthetic structural test, not a legal judgment.','basis':[]} for k,t in c.targets.items() if t['level'] in j.MAPPING_LEVELS],'source_requests':[]}
    def state(self,c=None,reply=None):
        c=c or self.c;return j.apply_patch(c,j.blank_state(c),reply or self.reply(c))
    def review(self,**kwargs):
        return {'verdict':'PASS','issues':[],'adaptation_targets':[],'summary':'Synthetic validator fixture only.','notes':[],**kwargs}
    def test_request_all_targets(self):
        p=j.task_payload(self.c);self.assertEqual(len(p['targets']),47);self.assertEqual(len(p['assigned_target_keys']),47);self.assertEqual(len(p['model']['nodes']),8)
        self.assertEqual(len(p['model']['inputs']),15);self.assertNotIn('legal_corpus',p['interface_evidence']);self.assertNotIn('verification',p['model']);self.assertNotIn('rule_lineage',p['model'])
        self.assertEqual(j.request_body(self.c)['reasoning']['effort'],'medium');self.assertEqual(j.request_body(self.large)['reasoning']['effort'],'high')
    def test_all_phases_reasoning(self):
        st=self.state(self.large)
        self.assertEqual(j.request_body(self.large,state=st,assigned=[next(iter(self.large.targets))])['reasoning']['effort'],'medium')
        self.assertEqual(j.request_body(self.large,role='review',state=st)['reasoning']['effort'],'high')
        self.assertEqual(j.request_body(self.large,role='review',state=st,review_index=1)['reasoning']['effort'],'medium')
    def test_complete_fixture(self):
        st=self.state();self.assertTrue(j.validate_state(self.c,st));self.assertEqual(len(st['io_records']),16);self.assertEqual(len(st['mappings']),31)
    def test_missing_and_duplicate(self):
        for modify in (lambda r:r['io_records'].pop(),lambda r:r['mappings'].pop(),lambda r:r['mappings'].append(copy.deepcopy(r['mappings'][0]))):
            r=self.reply();modify(r)
            with self.assertRaises(ValueError):self.state(reply=r)
    def test_no_referrals_or_adaptation(self):
        for name,value in [('semantic_referrals',[]),('adaptations',[])]:
            r=self.reply();r['mappings'][0][name]=value
            with self.assertRaises(ValueError):self.state(reply=r)
    def test_legal_supported_needs_law(self):
        r=self.reply();r['mappings'][0]['assessment']='SUPPORTED'
        with self.assertRaises(ValueError):self.state(reply=r)
        r['mappings'][0]['basis']=[{'source_id':self.law,'reason':'Synthetic test basis'}]
        st=self.state(reply=r);self.assertEqual(j.selected_source_aliases(self.c,st)[self.law],[self.rule])
    def test_semantics_only_source_retained(self):
        r=self.reply();r['io_records'][0].update(definition='Supplied factual classification.',evidence_refs=[self.law]);st=self.state(reply=r)
        self.assertEqual(j.selected_source_aliases(self.c,st),{self.law:[self.io]})
        receipt=j.validate_review(self.c,st,self.review());f=j.freeze_selection(self.c,st,receipt)
        canon=next(k for k,v in self.c.source_aliases.items() if v==self.law)
        self.assertEqual(f['official_source_targets'],{canon:[self.io]});self.assertEqual(f['status'],'JOINT_SELECTION_NOT_EXPORT_APPROVED')
        self.assertNotIn(self.law,runtime.canonical(f['interface_contract']))
    def test_unknown_evidence(self):
        r=self.reply();r['io_records'][0].update(definition='Unverified definition.',evidence_refs=['UNKNOWN'])
        with self.assertRaises(ValueError):self.state(reply=r)
    def test_targeted_patch_atomic(self):
        st=self.state();old=copy.deepcopy(st);key=self.io;row=copy.deepcopy(st['io_records'][key]);row.update(definition='Supplied fact.',evidence_refs=[self.law]);r={'model_id':st['model_id'],'io_records':[row],'mappings':[],'source_requests':[]}
        new=j.apply_patch(self.c,st,r,[key]);self.assertEqual(st,old);self.assertEqual(new['io_records'][key]['definition'],'Supplied fact.');self.assertEqual(new['mappings'],old['mappings'])
        r['mappings']=[copy.deepcopy(st['mappings'][self.rule])]
        with self.assertRaises(ValueError):j.apply_patch(self.c,st,r,[key])
        self.assertEqual(st,old)
    def test_unresolved_io_can_pass_when_reviewer_accepts(self):
        r=self.reply();r['io_records'][0]['unresolved_issues']=[{'description':'Unresolved external meaning'}];st=self.state(reply=r)
        passed=j.validate_review(self.c,st,self.review(notes=['Accepted limitation.']));self.assertEqual(j.freeze_selection(self.c,st,passed)['unresolved_io_issues'][0]['target_key'],self.io)
        issue={'target_keys':[self.io],'source_ids':[],'kind':'SEMANTIC_MISMATCH','description':'Resolve meaning'}
        receipt=j.validate_review(self.c,st,self.review(verdict='REVISE',issues=[issue]))
        with self.assertRaises(ValueError):j.freeze_selection(self.c,st,receipt)
    def test_non_normative_cannot_adapt(self):
        st=self.state()
        for key in (self.rule,self.io):
            with self.assertRaises(ValueError):j.validate_review(self.c,st,self.review(adaptation_targets=[key]))
    def test_stale_review(self):
        st=self.state();receipt=j.validate_review(self.c,st,self.review());st['mappings'][self.rule]['rationale']='Changed after review.'
        with self.assertRaises(ValueError):j.freeze_selection(self.c,st,receipt)
    def test_source_lookup_io(self):
        r=self.reply();r['source_requests']=[{'request_type':'KEYWORD_SEARCH','target_keys':[self.io],'source_ids':[],'document':'Bbl','query':'definitie bouwwerk','reason':'Resolve supplied term'}]
        st=self.state(reply=r);self.assertEqual(len(st['source_requests']),1)
        with self.assertRaises(ValueError):j.validate_review(self.c,st,self.review())
        with self.assertRaises(ValueError):j.apply_patch(self.c,j.blank_state(self.c),r,source_rounds_remaining=0)
        r['source_requests'][0]['target_keys']=[self.rule]
        with self.assertRaises(ValueError):self.state(reply=r)
    def test_direct_and_directional_lookup(self):
        r=self.reply();r['source_requests']=[{'request_type':'DIRECT_LOOKUP','target_keys':[self.io],'source_ids':[],'document':'Bbl','article':'2.27','paragraph':None,'reason':'Ground term'}]
        self.assertEqual(len(self.state(reply=r)['source_requests']),1)
        r['source_requests'][0]={'request_type':'REFERENCE_LOOKUP','target_keys':[self.io],'source_ids':['NOT_A_ROOT'],'direction':'OUTGOING','reason':'Ground term'}
        with self.assertRaises(ValueError):self.state(reply=r)
    def test_global_review_full(self):
        st=self.state()
        with self.assertRaises(ValueError):j.task_payload(self.c,st,[self.io],role='review')
    def test_bouwwerk_slopen(self):
        g=self.small.graph;self.assertEqual(len(g['nodes']),1);self.assertEqual(len(g['nodes'][0]['rules']),2);self.assertEqual(len(self.small.targets),6)
        self.assertEqual(j.request_body(self.small)['reasoning']['effort'],'medium')
    def test_historical_annotations_preserved(self):
        g=self.c.graph;self.assertTrue(any(n.get('inlined_origin_context') or any(r.get('inlined_origin_context') for r in n['rules']) for n in g['nodes']))
    def test_no_io_leak(self):
        r=self.reply();r['io_records'][0].update(definition='R001 denotes a supplied fact.',evidence_refs=[self.law])
        with self.assertRaises(ValueError):self.state(reply=r)

if __name__=='__main__':unittest.main()
