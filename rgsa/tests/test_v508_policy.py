import tempfile, unittest
from pathlib import Path
import v50_runtime as v
import test_v50_runtime as fx

class ConditionalAdaptation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx.Runtime.setUpClass(); cls.f=fx.Runtime()
    def run_case(self, assessment='SUPPORTED', candidate=False, io_issue=False):
        f=self.f; a=fx.args(); calls=[]
        def transport(role,body):
            calls.append(role)
            if role=='v50_joint_solver':
                reply=fx.joint_reply(body,assessment=assessment,rationale='Fixture assessment.')
                if io_issue: reply['io_records'][0]['unresolved_issues']=[{'description':'Fixture residual I/O.'}]
                return reply
            if role=='v50_joint_review':return fx.joint_review(candidates=[f.rule] if candidate else [])
            if role=='v50_adaptation_solver':return fx.provision_reply(body,[])
            if role=='v50_adaptation_review':return fx.adaptation_review()
            self.fail(role)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);cfg=f.config(a)
            status,p=v.execute(f.small,a,cfg,path,f.cat,transport=transport)
            self.assertIsNotNone(p)
            receipt=v.read(path/'adaptation_review.json')
            events=[v.read(x)['kind'] for x in sorted((path/'events').glob('*.json'))]
            self.assertEqual(v.execute(f.small,a,cfg,path,f.cat,replay=True,transport=lambda *_:self.fail('Unexpected call')),(status,p))
            return status,calls,receipt,events
    def test_clean_pass(self):
        for assessment in ('SUPPORTED','NON_NORMATIVE'):
            with self.subTest(assessment=assessment):
                s,c,r,e=self.run_case(assessment)
                self.assertEqual(c,['v50_joint_solver','v50_joint_review']);self.assertEqual(s['adaptation_attempts_used'],0)
                self.assertEqual(s['adaptation_phase_status'],'SKIPPED');self.assertEqual(r['status'],'SKIPPED');self.assertNotIn('review',r)
                self.assertIn('ADAPTATION_SKIPPED',e);self.assertNotIn('ADAPTATION_ATTEMPT',e)
    def test_residual_assessments(self):
        for assessment in ('LEGAL_MISMATCH','SOURCE_GAP','UNRESOLVED'):
            with self.subTest(assessment=assessment):
                s,c,r,e=self.run_case(assessment)
                self.assertIn('v50_adaptation_review',c);self.assertEqual(s['adaptation_phase_status'],'REVIEWED');self.assertNotIn('ADAPTATION_SKIPPED',e)
    def test_explicit_candidate(self):
        s,c,r,e=self.run_case(candidate=True);self.assertIn('v50_adaptation_solver',c);self.assertIn('v50_adaptation_review',c)
    def test_unresolved_io(self):
        s,c,r,e=self.run_case(io_issue=True);self.assertIn('v50_adaptation_review',c);self.assertEqual(s['unresolved_io_issue_count'],1)
