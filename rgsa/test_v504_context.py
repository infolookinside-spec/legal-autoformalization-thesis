"""Regression of the prompt-only compaction against private authoritative data."""
import copy
import json
import unittest
import v50_joint as j
import v50_prompt_context as pc
import v50_adaptation as adaptation
import reference_input_semantics as inp
import reference_output_semantics as out
import semantic_alignment as semantics
import runtime
import v50_preflight as preflight


def expand_row(row,defaults):
    row=copy.deepcopy(row)
    for path,fields in defaults.items():
        section=pc._get(row,path)
        assert isinstance(section,dict)
        assert not set(section)&set(fields)
        section.update(copy.deepcopy(fields))
    scope=row.get('domain',{}).get('reference_scope',{})
    if scope and 'semantic_categories' not in scope:
        scope['semantic_categories']=[copy.deepcopy(g['category']) for g in row['groups']]
    return row


def validate_compact_context(ctx):
    """Independent checks of the disclosure contract, for every dataset model."""
    ev=ctx.prompt_evidence;original=ctx.evidence; graph=ctx.graph
    assert ev['evidence_view']==pc.POLICY
    assert 'legal_corpus' not in ev and '_wire_aliases' not in ev
    assert ev['sttr_texts']==original['sttr_texts']
    assert {k:v for k,v in ev.items() if k not in ('inputs','output','input_profile_defaults','evidence_view')}=={k:v for k,v in original.items() if k not in ('inputs','output','legal_corpus','_wire_aliases')}
    bynode={n['id']:n['name'] for n in graph['nodes']}
    def label(r):return bynode[r['graph_node']] if 'graph_node' in r else r['original_decision_name']
    def no_tables(h):
        def visit(v):
            if isinstance(v,dict):
                assert not set(v)&{'local_table_evidence','tables','rules','columns','dependencies','outputs'},set(v)
                for x in v.values():visit(x)
            elif isinstance(v,list):
                for x in v:visit(x)
        visit(h)
    assert len(ev['inputs'])==len(original['inputs'])
    for compact,old in zip(ev['inputs'],original['inputs']):
        expanded=expand_row(compact,ev.get('input_profile_defaults',{}));old=copy.deepcopy(old)
        old_hint=old.pop(inp.FIELD,None);hint=expanded.pop(inp.FIELD,None)
        assert expanded==old,(ctx.plan['model_id'],old['target_key'],'interface field changed')
        assert (old_hint is None)==(hint is None)
        if hint is None:continue
        no_tables(hint)
        old_local=old_hint.pop('local_table_evidence');tables=old_local['tables']
        assert hint['reference_exposure']=='PRIVATE_COMPRESSED_GRAPH_AND_LOCAL_LABEL_HINTS'
        assert {k:v for k,v in hint.items() if k not in ('reference_exposure','local_uses','local_hint_omissions')}=={k:v for k,v in old_hint.items() if k!='reference_exposure'}
        assert hint.get('local_hint_omissions',{})==old_local['omissions']
        assert [label(x) for x in hint['local_uses']]==[t['node_name'] for t in tables]
        for use,table in zip(hint['local_uses'],tables):
            assert [x['identity_hops'] for x in use['input_paths']]==list(dict.fromkeys(x['identity_hops'] for x in table['input_path_edges'])) or sorted(x['identity_hops'] for x in use['input_paths'])==sorted(x['identity_hops'] for x in table['input_path_edges'])
            if 'declared_literal_label_cases' in use:
                expected=[]
                for r in table['rules']:
                    if len(r['when'])==len(r['then'])==1 and r['then'][0] in ('true','false'):
                        case=[r['when'][0],r['then'][0]=='true']
                        if case not in expected:expected.append(case)
                assert use['inlined_encoding']=='STRING_DECODER'
                assert use['declared_literal_label_cases']==expected
                assert use['original_hit_policy']==table['hit_policy']
    output=copy.deepcopy(ev['output']);old=copy.deepcopy(original['output']);hint=output.pop(out.FIELD,None);old_hint=old.pop(out.FIELD,None)
    # v5.0.7 neutralizes only legacy output-uncertainty metadata.
    expected=copy.deepcopy(old)
    contract=expected['external_contract']
    if contract.get('status')=='VOCABULARY_ONLY':contract['status']='DECLARED_OUTPUT_VALUES'
    contract.pop('label_semantics',None)
    if contract.get('undetermined_convention')=='UNSPECIFIED':contract.pop('undetermined_convention')
    assert output==expected
    assert (hint is None)==(old_hint is None)
    if hint is not None:
        no_tables(hint);tables=old_hint.pop('tables')
        assert [(u['role'],label(u)) for u in hint['local_uses']]==[(t['table_role'],t['decision_name']) for t in tables]
        assert {k:v for k,v in hint.items() if k not in ('reference_exposure','local_uses')}=={k:v for k,v in old_hint.items() if k not in ('reference_exposure','null_meaning_established')}
    # Each compressed predicate/output and every original technical ancestor
    # annotation is retained exactly; shared node-level context expands to the
    # same former rule-local context, in the same order.
    mid=ctx.plan['model_id'];g=preflight.read(ctx.root/'compression_v5/graphs'/f'{mid}.json');p=preflight.read(ctx.root/'compression_v5/private'/f'{mid}.json')
    names={n['id']:n for n in p['original_index']['nodes']};reverse={v:k for k,v in p['aliases'].items()}
    assert graph['inputs']==g['inputs'] and graph['terminal']==g['terminal'] and len(graph['nodes'])==len(g['nodes'])
    for node,raw in zip(graph['nodes'],g['nodes']):
        n=names[reverse[raw['id']]]
        assert node['id']==raw['id'] and node['name']==n['name'] and node['type']==raw['type'] and node['hit_policy']==raw['policy']
        assert node.get('annotations',[])==n['annotations']
        assert len(node['rules'])==len(raw['rules'])
        for r,old_r in zip(node['rules'],raw['rules']):
            assert ctx.canonical_targets[r['target_key']]=='RULE:'+old_r['id']
            assert r['condition']==old_r['condition'] and r['output']==old_r['output']
            assert r.get('annotations',[])==next(x['annotations'] for x in n['rules'] if x['id']==old_r['id'])
            expected=[]
            for k in p['rule_lineage'][old_r['id']]['technical_ancestor_node_ids']:
                ancestor=names[k];anns=[a for rr in ancestor['rules'] for a in rr['annotations']];item={'name':ancestor['name']}
                if ancestor['annotations']:item['annotations']=ancestor['annotations']
                if anns:item['rule_annotations']=anns
                expected.append(item)
            assert r.get('inlined_origin_context',node.get('inlined_origin_context',[]))==expected
            assert not ('inlined_origin_context' in r and 'inlined_origin_context' in node)
    return True


class CompactContext(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c=j.make_context(j.ROOT,'Outcome - BouwwerkVeranderen')
        cls.s=j.make_context(j.ROOT,'SR Permit - BouwwerkSlopen')
        cls.large=j.make_context(j.ROOT,'Outcome - KleinschaligGravenBovenInt')

    def state(self,c,with_hint=False):
        rows=[];maps=[]
        for k,t in c.targets.items():
            if t['level'] in j.IO_LEVELS:
                row={'target_key':k,'definition':'','semantic_constraints':[],'value_definitions':[],'evidence_refs':[],'unresolved_issues':[]}
                if with_hint:
                    base=semantics.targets(c.evidence)[k];eid=base.get(inp.ID_FIELD) or base.get(out.ID_FIELD)
                    if eid:row.update(definition='Supplied factual classification.',evidence_refs=[eid])
                rows.append(row)
            else:maps.append({'target_key':k,'assessment':'NON_NORMATIVE','rationale':'Structural regression fixture.','basis':[]})
        return j.apply_patch(c,j.blank_state(c),{'model_id':c.plan['model_id'],'io_records':rows,'mappings':maps,'source_requests':[]})

    def test_exact_metadata_and_provenance(self):
        for c in (self.c,self.s,self.large):self.assertTrue(validate_compact_context(c))

    def test_joint_solver_review_use_same_compact_evidence(self):
        c=self.c;original=copy.deepcopy(c.evidence);state=self.state(c)
        for body in (j.request_body(c),j.request_body(c,role='review',state=state),j.request_body(c,state=state,assigned=[next(iter(c.targets))])):
            stable=json.loads(body['input'][0]['content'][1]['text'].split('\n',1)[1])
            self.assertEqual(stable['interface_evidence'],c.prompt_evidence);self.assertEqual(stable['model'],c.graph)
        self.assertEqual(c.evidence,original)

    def test_string_label_binding_preserved(self):
        row=next(i for i in self.c.prompt_evidence['inputs'] if i['name']=='aantal woningen gelijk UR')
        uses=row[inp.FIELD]['local_uses'];byname={u['original_decision_name']:u for u in uses if 'original_decision_name' in u}
        self.assertIn(['"Nee, er komt een woning bij"',True],byname['nieuwe woning bij CR']['declared_literal_label_cases'])
        self.assertIn(['not(null, "Nee, er komt een woning bij")',False],byname['nieuwe woning bij CR']['declared_literal_label_cases'])
        self.assertIn(['"Ja"',True],byname['aantal woningen blijft gelijk CR']['declared_literal_label_cases'])

    def test_presence_label_binding_preserved(self):
        uses=[u for r in self.s.prompt_evidence['inputs'] for u in r.get(inp.FIELD,{}).get('local_uses',[])]
        self.assertEqual(sum(u.get('inlined_encoding')=='PRESENCE' for u in uses),2)
        self.assertTrue(all('declared_literal_label_cases' not in u for u in uses if u.get('inlined_encoding')=='PRESENCE'))

    def test_cite_compact_hint_and_export_only_public_contract(self):
        c=self.c;state=self.state(c,with_hint=True);contract=j.project_interface(c,state)
        self.assertEqual(contract['policy']['version'],'5.0.7')
        self.assertTrue(any(x.get('semantic_reconstruction',{}).get('private_evidence_scope')=='COMPRESSED_GRAPH_AND_INPUT_LOCAL_HINTS' for x in contract['inputs']))
        self.assertEqual(contract['output']['semantic_reconstruction']['private_evidence_scope'],'COMPRESSED_GRAPH_AND_OUTPUT_LOCAL_HINTS')
        self.assertNotIn('local_uses',runtime.canonical(contract));self.assertNotIn('input_profile_defaults',runtime.canonical(contract))
        self.assertNotIn('local_table_evidence',runtime.canonical(contract))

    def test_adaptation_graph_shares_provenance_without_original_tables(self):
        c=self.c;state=self.state(c);review={'verdict':'PASS','issues':[],'adaptation_targets':[],'summary':'Fixture only.','notes':[]}
        freeze=j.freeze_selection(c,state,j.validate_review(c,state,review))
        body=adaptation.request_body(c,state,freeze,{},role='review',model='gpt-6.1-terra')
        stable=json.loads(body['input'][0]['content'][1]['text'].split('\n',1)[1]);self.assertEqual(stable['model'],c.graph)
        self.assertNotIn('local_table_evidence',runtime.canonical(stable))

if __name__=='__main__':unittest.main()
