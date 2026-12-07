import unittest
from pathlib import Path
from unittest.mock import patch
import tempfile
import adaptation_replay as ar
import v50_runtime as v

class ConditionalCompleteness(unittest.TestCase):
    def test_prompts(self):
        for role,phrase in [('common','necessary and sufficient conditions, alternative routes'),('solver','combined effect specifies both directions'),('review','collective necessity, sufficiency and consistency against public inputs')]:
            self.assertIn(phrase,(v.ROOT/f'prompts/v50_adaptation_{role}.txt').read_text())
    def test_propaan_seed(self):
        with tempfile.TemporaryDirectory() as d,patch('runtime.urllib.request.urlopen',side_effect=AssertionError('No HTTP during validation')):
            a,cfg,ctx,state,history,freeze,review,old=ar.restore(ar.DEFAULT_SEED,v.ROOT/'verification_v50_preflight')
            self.assertEqual(state['model_id'],'SR Permit - PropaanOpslaan')
            self.assertEqual(len(ctx.targets),30)
            self.assertEqual(cfg['adaptation_replay']['source_joint_llm_calls_reused'],11)
            self.assertEqual(old['adaptation_count'],14)
            self.assertEqual(old['adaptation_attempts_used'],5)
            self.assertEqual(len(freeze['official_source_targets']),21)
