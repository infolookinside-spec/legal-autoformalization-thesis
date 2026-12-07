"""Offline v5.0.11 regression: structural proof, grants/revocation, privacy."""
import copy, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import static_presence as sp
import reference_input_behavior as behavior
import v50_runtime as v
import v50_joint as j
import v50_adaptation as ad
import runtime
import test_v50_runtime as fx


def graph():
    return {'model_id':'fixture','inputs':[{'id':'I001','name':'x','type':'feel:string'}],
            'terminal':'N002','nodes':[
                {'id':'N001','policy':'ANY','type':'feel:boolean','node_mapping_target':False,'rules':[
                    {'id':'r1','condition':['test','I001','string',['not_in',[['null']]]],'output':['bool',True]}]},
                {'id':'N002','policy':'ANY','type':'feel:boolean','node_mapping_target':False,'rules':[
                    {'id':'r2','condition':['test','N001','boolean',['eq',['bool',True]]],'output':['bool',True]}]}]}


def profile(**kwargs):
    return {'classification':'PRESENCE_SENSITIVE_VALUE_EFFECT_UNRESOLVED','value_sensitive':None,'presence_sensitive':True,
            'boolean_polarity_sensitive':None,'missing_vs_null_sensitive':None,'null_tested':True,'missing_tested':False,
            'scope':behavior.SCOPE,'expected_domain_verified':True,'evidence_origin':'EXHAUSTIVE_REFERENCE_EXECUTION',
            'reference_exposure':'L2',**kwargs}

class StaticPresence(unittest.TestCase):
    def test_downstream_inductive_proof(self):
        combined,receipt=sp.combine(graph(),{'x':profile()});p=combined['x']
        self.assertTrue(p['presence_sensitive']);self.assertIs(p['value_sensitive'],False)
        self.assertEqual(p['classification'],'PRESENCE_ONLY_STATICALLY_PROVEN');self.assertEqual(p['value_independence_scope'],sp.VALUE_SCOPE)
        self.assertTrue(receipt['inputs']['x']['value_independence_proven']);self.assertFalse(p['missing_tested']);self.assertIsNone(p['missing_vs_null_sensitive']);behavior.validate_profile(p)
    def test_secondary_value_use_prevents_proof(self):
        g=graph();g['nodes'][-1]['rules'].append({'id':'r3','condition':['test','I001','string',['guarded_contains',['contains','specific']]],'output':['bool',False]})
        p,r=sp.combine(g,{'x':profile()});self.assertIsNone(p['x']['value_sensitive']);self.assertFalse(r['inputs']['x']['value_independence_proven'])
    def test_unknown_output_or_predicate_fails_closed(self):
        for field,val in [('output',['ref','I001']),('condition',['unknown','I001'])]:
            g=graph();g['nodes'][0]['rules'][0][field]=val
            p,r=sp.combine(g,{'x':profile()});self.assertEqual(r['status'],'UNSUPPORTED_GRAPH');self.assertEqual(p['x'],profile())
    def test_no_presence_witness(self):
        p,r=sp.combine(graph(),{'x':profile(classification='IRRELEVANT_IN_EXPECTED_DOMAIN',presence_sensitive=False)})
        self.assertIs(p['x']['presence_sensitive'],False);self.assertIs(p['x']['value_sensitive'],False);self.assertNotEqual(p['x']['classification'],'PRESENCE_ONLY_STATICALLY_PROVEN')
    def test_conflict_blocks(self):
        with self.assertRaisesRegex(ValueError,'conflicts with reference execution'):
            sp.combine(graph(),{'x':profile(classification='VALUE_SENSITIVE',value_sensitive=True)})
    def test_all_graphs_and_five_free_strings(self):
        r=sp.audit(v.ROOT);self.assertEqual(r['counts']['models'],81);self.assertEqual(r['counts']['inputs'],607);self.assertEqual(r['counts']['presence_only_proven'],279);self.assertEqual(r['counts']['new_value_independence_proofs'],80);self.assertEqual(r['counts']['unsupported_models'],0)
        self.assertEqual(sum(x['model_id']=='SR Permit - DierlijkeMestOpslaan' for x in r['upgrades']),3)
        self.assertEqual(sum(x['model_id']=='SR Permit - AlarminstallatieHebben' for x in r['upgrades']),2)
    def test_public_projection_and_private_receipt(self):
        root=v.ROOT;pp=root/'verification_v50_preflight';env=v.environment(root,pp);a=fx.args();ctx=v.context(root,pp,'SR Permit - AlarminstallatieHebben',a,env)
        cfg=v.config_dict(a,root,env[-2],env[-1],pp)
        def fixture(role,body):
            if role=='v50_joint_solver':return fx.joint_reply(body)
            if role=='v50_joint_review':return fx.joint_review()
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);status,p=v.execute(ctx,a,cfg,folder,env[-1],transport=fixture)
            self.assertEqual(status['adaptation_phase_status'],'SKIPPED');self.assertEqual(status['journal']['llm_calls'],2)
            for i in p['interface_contract.json']['inputs']:
                self.assertEqual(i['operational_semantics']['classification'],'PRESENCE_ONLY_STATICALLY_PROVEN');self.assertIs(i['operational_semantics']['value_sensitive'],False)
            self.assertIn('static_presence_evidence.private.json',status['artifact_sha256']);proof=v.read(folder/'static_presence_evidence.private.json')
            self.assertEqual(len(proof['inputs']),4);self.assertNotIn('condition_path',runtime.canonical(p));self.assertNotIn('graph_sha256',runtime.canonical(p))
            self.assertEqual(v.execute(ctx,a,cfg,folder,env[-1],replay=True,transport=lambda *_:self.fail('No new request')),(status,p))

class ScopedSynthesis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx.Runtime.setUpClass();cls.f=fx.Runtime();cls.c=cls.f.large
        cls.state=j.apply_patch(cls.c,j.blank_state(cls.c),fx.joint_reply(j.request_body(cls.c)))
        cls.freeze,_,_=v.prepare_freeze(cls.c,cls.state,j.validate_review(cls.c,cls.state,fx.joint_review()))
    def issue(self,key='R001',grant=True,kind='MISSING_PROVISION',**kw):
        return {'target_keys':[key],'source_ids':[],'kind':kind,'description':'Fixture material effect.','repair_hint':'No adequate anchored alternative for this fixture effect.' if grant else 'The selected law now adequately covers this fixture effect.','synthetic_allowed':grant,**kw}
    def test_only_single_eligible_owner_may_be_granted(self):
        for row in [self.issue('I001'),self.issue(kind='MAPPING_DEFECT'),self.issue(target_keys=['R001','R002']),self.issue(synthetic_allowed='true'),self.issue(repair_hint='')]:
            with self.subTest(row=row),self.assertRaises(ValueError):
                ad.validate_review(self.c,self.state,self.freeze,{},fx.adaptation_review(issues=[row]))
        state=copy.deepcopy(self.state);state['mappings']['R001']['assessment']='NON_NORMATIVE'
        with self.assertRaises(ValueError):ad.authorization_updates(state,fx.adaptation_review(issues=[self.issue()]))
    def test_no_attempt_number_fallback_and_no_cross_target_permission(self):
        item={'type':'SYNTHETIC_NORM','source_ids':[],'instruction':'Apply the scoped additional requirement.'}
        reply={'model_id':self.state['model_id'],'local_provisions':[{'target_key':'R002','adaptations':[item]}]}
        for n in (1,4,5):
            with self.assertRaisesRegex(ValueError,'not authorized'):
                ad.apply_patch(self.c,self.state,self.freeze,{},reply,['R002'],adaptation_attempt=n,synthetic_allowed_targets=['R001'])
        self.assertEqual(ad.apply_patch(self.c,self.state,self.freeze,{},reply,['R002'],synthetic_allowed_targets=['R002']),{'R002':[item]})
    def test_revocation_removes_permission_and_is_replayable(self):
        a=fx.args();cfg=self.f.config(a);syn={'type':'SYNTHETIC_NORM','source_ids':[],'instruction':'Apply the scoped additional requirement.'};key='R001';solves=[]
        def fixture(role,body):
            st,dy=fx.unpack(body)
            if role=='v50_joint_solver':return fx.joint_reply(body)
            if role=='v50_joint_review':return fx.joint_review(candidates=[key])
            n=dy['adaptation_attempt'];allowed=dy['synthetic_allowed_targets']
            if role=='v50_adaptation_solver':
                solves.append((n,allowed));return fx.provision_reply(body,[syn] if n==2 else [])
            if role=='v50_adaptation_review':
                if n==1:return fx.adaptation_review(issues=[self.issue()])
                if n==2:return fx.adaptation_review(issues=[self.issue(grant=False,kind='UNNECESSARY_PROVISION')])
                self.assertEqual(allowed,[]);self.assertFalse(dy['local_provisions']);return fx.adaptation_review()
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);status,p=v.execute(self.c,a,cfg,folder,self.f.cat,transport=fixture)
            self.assertEqual(solves,[(1,[]),(2,[key]),(3,[])]);self.assertEqual(status['adaptation_attempts_used'],3);self.assertNotIn('reference_adaptations.json',p)
            events=[v.read(x) for x in sorted((folder/'events').glob('*.json'))];updates=[e['data'] for e in events if e['kind']=='SYNTHETIC_AUTHORIZATION_UPDATE'];self.assertEqual([x['authorized_targets'] for x in updates],[[key],[]]);self.assertEqual(updates[-1]['revoked'],[key])
            self.assertEqual(v.execute(self.c,a,cfg,folder,self.f.cat,replay=True,transport=lambda *_:self.fail('No new request')),(status,p))
    def test_invalid_or_conflicting_grants(self):
        with self.assertRaisesRegex(ValueError,'Cannot revoke'):
            ad.authorization_updates(self.state,fx.adaptation_review(issues=[self.issue(grant=False)]))
        with self.assertRaisesRegex(ValueError,'Conflicting'):
            ad.authorization_updates(self.state,fx.adaptation_review(issues=[self.issue(),self.issue(grant=False)]),['R001'])

if __name__=='__main__':unittest.main()
