"""Offline regression for the scoped non-normative behaviour patch."""
import tempfile, unittest
from pathlib import Path
import compress_graph as c
import pipeline as v
import joint_grounding as j
import source_verification as sv
import test_v50_runtime as fx


class BehaviourPatch(unittest.TestCase):
    def test_patch_scope_and_verified_graphs(self):
        root=v.ROOT
        old=v.read(root/'replay_seeds/historical_joint_context/summary.json')
        new=v.read(root/'verification_v50_preflight/summary.json')
        self.assertEqual(len(c.PATCH_MODELS),7)
        changed={k for k,h in old['model_receipts'].items() if h!=new['model_receipts'][k]}
        self.assertEqual(changed,c.PATCH_MODELS)
        self.assertEqual(new['verified_cases'],8802601)
        self.assertEqual(new['mismatches'],0)
        self.assertEqual(new['targets']['total_targets'],1928)
        for mid,counts in [('Outcome - Dakkapel',(14,49)),('Outcome - AnderBouwwerkBouwen',(10,35))]:
            g=v.read(root/'compression_v5/graphs'/f'{mid}.json')
            self.assertEqual((len(g['nodes']),sum(len(n['rules']) for n in g['nodes'])),counts)
            p=v.read(root/'compression_v5/private'/f'{mid}.json')
            self.assertTrue(p['post_compression_simplification']['changes'])
            self.assertEqual(p['verification']['mismatches'],0)
        self.assertNotIn('Outcome - DierlijkeMestOpslaan',changed)

    def test_non_normative_definition_and_repair_instructions(self):
        common=(v.ROOT/'prompts/v50_joint_common.txt').read_text()
        reviewer=(v.ROOT/'prompts/v50_joint_review.txt').read_text()
        adaptation=(v.ROOT/'prompts/v50_adaptation_review.txt').read_text()
        self.assertIn('Absence of a statutory obligation is insufficient',common)
        self.assertIn('neither derivable from public inputs nor demonstrably redundant',reviewer)
        self.assertIn('including recommendations or scope outcomes',adaptation)
        self.assertIn('Never adapt NON_NORMATIVE',adaptation)

    def test_actual_contact_advice_owner_can_be_reclassified_and_authorized(self):
        # Real target inventory, simulated API decisions. This checks orchestration,
        # not the legal correctness or expected wording of the eventual live repair.
        root=v.ROOT; pp=root/'verification_v50_preflight'; env=v.environment(root,pp); a=fx.args()
        ctx=v.context(root,pp,'Outcome - KleinschaligGravenBovenInt',a,env)
        cfg=v.config_dict(a,root,env[-2],env[-1],pp); key='R052'; calls=[]; nreview=0; nsolve=0
        self.assertIn(key,ctx.targets)
        issue={'target_keys':[key],'source_ids':[],'kind':'SOURCE_GAP','description':'Fixture: material assessment recommendation needs grounding.','repair_hint':'Reconsider NON_NORMATIVE before freezing.'}
        synthetic={'type':'SYNTHETIC_NORM','source_ids':[],'instruction':'For this assessment, provide a recommendation to seek clarification when the specified uncertainty conditions apply.'}
        def fixture(role,body):
            nonlocal nreview,nsolve
            calls.append(role); st,dy=fx.unpack(body)
            if role=='v50_joint_solver':
                nsolve+=1;r=fx.joint_reply(body)
                if nsolve==1:
                    next(x for x in r['mappings'] if x['target_key']==key).update(assessment='NON_NORMATIVE',basis=[],rationale='Fixture initial classification.')
                else:
                    self.assertEqual(dy['assigned_target_keys'],[key])
                    next(x for x in r['mappings'] if x['target_key']==key).update(assessment='SOURCE_GAP',basis=[],rationale='Fixture material effect lacks grounding.')
                return r
            if role=='v50_joint_review':
                nreview+=1
                return fx.joint_review(issues=[issue]) if nreview==1 else fx.joint_review(candidates=[key])
            if role=='v50_adaptation_solver':
                self.assertEqual(dy['assigned_target_keys'],[key])
                if dy['adaptation_attempt']==1:
                    self.assertEqual(dy['synthetic_allowed_targets'],[]);return fx.provision_reply(body,[])
                self.assertEqual(dy['synthetic_allowed_targets'],[key]);return fx.provision_reply(body,[synthetic])
            if role=='v50_adaptation_review':
                if dy['adaptation_attempt']==1:
                    return fx.adaptation_review(issues=[{'target_keys':[key],'source_ids':[],'kind':'MISSING_PROVISION','description':'Fixture uncovered recommendation.','repair_hint':'No adequate anchored adaptation for this effect.','synthetic_allowed':True}])
                return fx.adaptation_review()
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            status,project=v.execute(ctx,a,cfg,Path(d),env[-1],transport=fixture)
            self.assertIn(status['status'],(sv.READY,sv.PENDING))
            self.assertEqual(status['adaptation_count'],1)
            self.assertEqual(status['adaptation_attempts_used'],2)
            self.assertEqual(calls.count('v50_joint_solver'),2)
            self.assertEqual(calls.count('v50_joint_review'),2)
            self.assertEqual(v.read(Path(d)/'mapping_registry.private.json')[key]['assessment'],'SOURCE_GAP')
            self.assertIn('reference_adaptations.json',project)
            self.assertEqual(v.execute(ctx,a,cfg,Path(d),env[-1],replay=True,transport=lambda *_:self.fail('Unexpected call'))[0],status)

if __name__=='__main__':unittest.main()
