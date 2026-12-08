import json
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from convert_dmn import convert
from structural_checks import check_structure, verify_integrity

MODELS = Path(__file__).resolve().parents[2] / 'sources/graus/reference_models'

class ConverterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = (MODELS / 'Outcome - AcculaderInWerkingHebben.xml').read_bytes()
    def xml(self): return ET.fromstring(self.body.decode().replace('${oin}', 'oin'))
    def encoded(self, root): return ET.tostring(root, encoding='utf-8')
    def test_reference_model_eligible(self):
        self.assertEqual(check_structure(self.body)['status'], 'ELIGIBLE')
    def test_integrity_passes(self):
        m = convert(self.body)
        self.assertEqual(verify_integrity(self.body, m)['status'], 'PASS')
    def test_integrity_detects_changed_feel(self):
        m = convert(self.body)
        m['nodes'][0]['logic'][0]['then']['value']['feel'] = 'false'
        self.assertEqual(verify_integrity(self.body, m)['status'], 'FAIL')
    def test_bkm_rejected(self):
        r = self.xml(); ns = r.tag.split('}')[0] + '}'
        ET.SubElement(r, ns+'businessKnowledgeModel', {'id':'bkm1'})
        self.assertEqual(check_structure(self.encoded(r))['status'], 'OUT_OF_SCOPE')
    def test_second_output_rejected(self):
        r = self.xml(); ns = r.tag.split('}')[0] + '}'
        t = next(e for e in r.iter() if e.tag == ns+'decisionTable')
        ET.SubElement(t, ns+'output', {'id':'out2'})
        self.assertIn('UNSUPPORTED_OUTPUT_COLUMNS', [d['code'] for d in check_structure(self.encoded(r))['reasons']])
    def test_bad_policy_rejected(self):
        r = self.xml(); ns = r.tag.split('}')[0] + '}'
        t = next(e for e in r.iter() if e.tag == ns+'decisionTable')
        t.set('hitPolicy','PRIORITY')
        self.assertIn('UNSUPPORTED_HIT_POLICY', [d['code'] for d in check_structure(self.encoded(r))['reasons']])
    def test_unmapped_output_values_rejected(self):
        r = self.xml(); ns = r.tag.split('}')[0] + '}'
        out = next(e for e in r.iter() if e.tag == ns+'output')
        ET.SubElement(out, ns+'outputValues')
        self.assertIn('UNSUPPORTED_DMN_CHILD', [d['code'] for d in check_structure(self.encoded(r))['reasons']])
    def test_foreign_extension_is_accepted_as_metadata(self):
        r=self.xml();ns=r.tag.split('}')[0]+'}'
        ext=ET.SubElement(r,ns+'extensionElements')
        ET.SubElement(ext,'{urn:vendor}metadata')
        self.assertEqual(check_structure(self.encoded(r))['status'],'ELIGIBLE')

if __name__=='__main__': unittest.main()
