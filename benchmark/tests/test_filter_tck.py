import unittest
import tempfile
import json
from pathlib import Path
from unittest.mock import patch
from filter_tck import check_value, check_case, build_report

MODEL = '''<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/DMN/20151101/dmn.xsd" id="d" name="Example">
  <inputData id="i1" name="Age"><variable id="v1" name="Age" typeRef="number"/></inputData>
  <decision id="d1" name="Adult">
    <variable id="v2" name="Adult" typeRef="boolean"/>
    <informationRequirement><requiredInput href="#i1"/></informationRequirement>
    <decisionTable hitPolicy="UNIQUE" id="t1">
      <input id="inc"><inputExpression typeRef="number"><text>Age</text></inputExpression></input>
      <output id="out" name="Adult" typeRef="boolean"/>
      <rule id="r1"><inputEntry><text>&gt;= 18</text></inputEntry><outputEntry><text>true</text></outputEntry></rule>
      <rule id="r2"><inputEntry><text>&lt; 18</text></inputEntry><outputEntry><text>false</text></outputEntry></rule>
    </decisionTable>
  </decision>
</definitions>'''
CASES = '''<testCases xmlns="http://www.omg.org/spec/DMN/20160719/testcase">
 <modelName>Example</modelName>
 <testCase id="001"><inputNode name="Age"><value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="xsd:integer">22</value></inputNode>
 <resultNode name="Adult"><expected><value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="xsd:boolean">true</value></expected></resultNode></testCase>
 <testCase id="002"><inputNode name="Height"><value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="xsd:integer">22</value></inputNode>
 <resultNode name="Adult"><expected><value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="xsd:boolean">true</value></expected></resultNode></testCase>
</testCases>'''
class TCKFilterTests(unittest.TestCase):
    def test_basic_and_exclusion(self):
        with tempfile.TemporaryDirectory() as d:
            suite = Path(d) / 'compliance-level-2' / '0001-example'
            suite.mkdir(parents=True)
            (suite/'Example.dmn').write_text(MODEL)
            (suite/'0001-example-test-01.xml').write_text(CASES)
            profile = json.loads((Path(__file__).resolve().parents[1] / 'executor_capabilities.json').read_text())
            with patch('filter_tck.validate', return_value=([], 2)):
                rep = build_report(d, profile, 'missing-js')
            self.assertEqual(rep['summary']['eligible_test_cases'], 1)
            self.assertEqual(rep['summary']['case_statuses']['OUT_OF_SCOPE'], 1)
            self.assertEqual(rep['suites'][0]['model_status'], 'ELIGIBLE')
    def test_reject_unknown_structure(self):
        with tempfile.TemporaryDirectory() as d:
            suite = Path(d) / 'compliance-level-3' / '0001-example'
            suite.mkdir(parents=True)
            (suite/'Example.dmn').write_text(MODEL.replace('</definitions>', '<businessKnowledgeModel id="x"/></definitions>'))
            (suite/'0001-example-test-01.xml').write_text(CASES)
            profile = json.loads((Path(__file__).resolve().parents[1] / 'executor_capabilities.json').read_text())
            rep = build_report(d, profile, 'missing-js')
            self.assertEqual(rep['summary']['eligible_test_cases'], 0)
            self.assertEqual(rep['suites'][0]['model_status'], 'OUT_OF_SCOPE')
    def test_untyped_value_fails_closed(self):
        import xml.etree.ElementTree as ET
        self.assertEqual(check_value(ET.fromstring('<inputNode name="x"><value>42</value></inputNode>')),
                         'UNSUPPORTED_OR_UNTYPED_SCALAR')
    def test_expected_error_excluded(self):
        from filter_tck import parse_xml
        tc = parse_xml(CASES.encode())
        c = [e for e in tc if e.tag.endswith('testCase')][0]
        out = [e for e in c if e.tag.endswith('resultNode')][0]
        out.set('errorResult','true')
        model = {'external_variables':[{'id':'Age','type':'number'}],
                 'nodes':[{'id':'Adult','output_columns':[{'typeRef':'boolean'}]}]}
        issues = check_case(c,model)
        self.assertIn('EXPECTED_ERROR_RESULT', [x['code'] for x in issues])
if __name__ == '__main__': unittest.main()

class MetadataCompatibilityTests(unittest.TestCase):
    def test_diagram_and_xsi_schema_location_are_ignored(self):
        from structural_checks import check_structure
        xml = MODEL.replace('<definitions ', '<definitions xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="https://www.omg.org/spec/DMN/20230324/MODEL/ model.xsd" logoChoice="Default" ')
        xml = xml.replace('</definitions>', '<DMNDI xmlns="https://www.omg.org/spec/DMN/20180521/DMNDI/"><DMNDiagram id="layout"/></DMNDI></definitions>')
        profile = json.loads((Path(__file__).resolve().parents[1] / 'executor_capabilities.json').read_text())
        rep = check_structure(xml.encode(), profile=profile)
        self.assertEqual(rep['status'], 'ELIGIBLE', rep['reasons'])

    def test_semantic_output_default_not_ignored(self):
        from structural_checks import check_structure
        xml = MODEL.replace('<output id="out" name="Adult" typeRef="boolean"/>', '<output id="out" name="Adult" typeRef="boolean"><defaultOutputEntry><text>false</text></defaultOutputEntry></output>')
        rep = check_structure(xml.encode())
        self.assertEqual(rep['status'], 'OUT_OF_SCOPE')
        self.assertTrue(any('defaultOutputEntry' in x['location'] for x in rep['reasons']))

class NamespacedTckMetadataTests(unittest.TestCase):
    def test_trisotech_namespaced_logochoice(self):
        from structural_checks import check_structure
        import json
        xml = MODEL.replace(
            '<definitions ',
            '<definitions xmlns:triso="http://www.trisotech.com/2015/triso/modeling" triso:logoChoice="Default" ')
        profile = json.loads((Path(__file__).resolve().parents[1] / 'executor_capabilities.json').read_text())
        result = check_structure(xml.encode(), profile=profile)
        self.assertEqual(result['status'], 'ELIGIBLE', result['reasons'])
    def test_other_namespaced_vendor_attribute_rejected(self):
        from structural_checks import check_structure
        xml = MODEL.replace(
            '<definitions ',
            '<definitions xmlns:triso="http://www.trisotech.com/2015/triso/modeling" triso:executionMode="custom" ')
        result = check_structure(xml.encode())
        self.assertEqual(result['status'], 'OUT_OF_SCOPE')

    def test_namespaced_logochoice_does_not_block_orchestration(self):
        xml = MODEL.replace(
            '<definitions ',
            '<definitions xmlns:triso="http://www.trisotech.com/2015/triso/modeling" triso:logoChoice="Default" ')
        with tempfile.TemporaryDirectory() as directory:
            suite = Path(directory) / 'compliance-level-2' / 'test-logochoice'
            suite.mkdir(parents=True)
            (suite/'Example.dmn').write_text(xml)
            (suite/'test-logochoice-test-01.xml').write_text(CASES)
            profile = json.loads((Path(__file__).resolve().parents[1] / 'executor_capabilities.json').read_text())
            with patch('filter_tck.validate', return_value=([], 2)):
                report = build_report(directory, profile, 'missing-js')
            self.assertEqual(report['suites'][0]['model_status'], 'ELIGIBLE', report['suites'][0]['model_reasons'])
            self.assertEqual(report['summary']['eligible_test_cases'], 1)
