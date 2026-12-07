"""Structured address and private source-check metadata regression tests."""
import copy, json, unittest
import v50_runtime as v
import v50_joint as j
import v50_retrieval as ret
import v50_source_view as sv
import v50_search_address as addr
import compact_legal
from test_v50_runtime import args,unpack

class StructuredRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=v.ROOT; pp=root/'verification_v50_preflight'; env=v.environment(root,pp)
        cls.c=v.context(root,pp,'Outcome - BouwwerkVeranderen',args(),env);cls.cat=env[-1]
    def definition(self,document='Bbl',term='mantelzorg',reason='test'):
        return dict(request_type='DEFINITION_LOOKUP',target_keys=['I001'],source_ids=[],document=document,term=term,reason=reason)
    def article(self,article='22.28',paragraph=None):
        return dict(request_type='DIRECT_LOOKUP',target_keys=['R001'],source_ids=[],document='OP',article=article,paragraph=paragraph,reason='Heading mentions article 22.27; lookup exact requested article only.')
    def resolve(self,qs,ctx=None,history=()):return ret.resolve_round(ctx or self.c,qs,history,self.cat,'INITIAL')
    def test_exact_article_and_paragraph(self):
        for paragraph,count in [(None,14),(1,2)]:
            c,e=self.resolve([self.article(paragraph=paragraph)]);q=next(iter(e['requests'].values()))
            self.assertEqual(len(q['retrieved_ids']),count);self.assertEqual(q['retrieval_status'],'RESOLVED')
            self.assertTrue(all('__art_22.28' in s for s in q['retrieved_ids']))
            self.assertEqual(len(q['matched_ids']),1)
            if paragraph:self.assertTrue(q['matched_ids'][0].endswith('__para_1'))
    def test_exact_act_and_explicit_reference(self):
        for law,term,expected in [('Bbl','verblijfsgebied',{'BWBR0041297'}),('Bkl','verblijfsgebied',{'BWBR0041297','BWBR0041313'}),('Bbl','bouwwerk',set())]:
            _,e=self.resolve([self.definition(law,term)]);q=next(iter(e['requests'].values()))
            self.assertEqual({self.cat.records[s]['document_id'] for s in q['retrieved_ids']},expected)
    def test_canonical_aliases_and_no_reassessment(self):
        c,e=self.resolve([self.definition()]);new,f=self.resolve([self.definition('BWBR0041297',' MANTELZORG ')],c,[e]);self.assertEqual(f['requests'],{});self.assertEqual(f['reassessment_target_keys'],[]);self.assertEqual(new.binding_sha256,c.binding_sha256);self.assertEqual(f['skipped_requests'][0]['status'],'ALREADY_SEARCHED')
    def test_edition_field_not_part_of_contract(self):
        accepted,errors=j.collect_requests([{**self.definition(),'effective_date':'2025-01-01'}],self.c,['I001'],{});self.assertEqual(accepted,[]);self.assertEqual(len(errors),1)
    def test_unique_address_budget(self):
        qs=[self.definition('Bbl' if i%2 else 'BWBR0041297',reason=str(i)) for i in range(20)]
        accepted,errors=j.collect_requests(qs,self.c,['I001'],{});self.assertEqual(errors,[]);self.assertEqual(len(accepted),20);_,e=self.resolve(accepted);self.assertEqual(len(e['requests']),1);self.assertEqual(len(next(iter(e['requests'].values()))['target_questions']),20)
    def test_legacy_prose_rejected_individually(self):
        q=self.article('22.28 Inperkingen artikel 22.27');accepted,errors=j.collect_requests([q,self.definition()],self.c,['R001','I001'],{});self.assertEqual(len(accepted),1);self.assertEqual(len(errors),1)
    def test_verification_grade_not_in_source_view(self):
        c,e=self.resolve([self.definition()]);sid=next(iter(e['requests'].values()))['retrieved_ids'][0];record=copy.deepcopy(c.canonical_sources[sid]);a={sid:record};b=copy.deepcopy(a);a[sid].update(verification_status='UNVERIFIED',historical_status='UNVERIFIED',alignment_status='UNVERIFIED');b[sid].update(verification_status='VERIFIED',historical_status='TEXT_VERIFIED',alignment_status='VERIFIED');self.assertEqual(sv.compact_sources(a,c.source_aliases),sv.compact_sources(b,c.source_aliases));self.assertEqual(a[sid]['verification_status'],'UNVERIFIED')
        stable,dynamic=unpack(j.request_body(c,feedback=[ret.feedback(c,[e],['I001'])]));merged={**stable['source_records'],**dynamic['additional_source_records']}
        self.assertEqual(compact_legal.expand_literal(merged,c.source_aliases[sid]),compact_legal.norm(record['text']))
        def check(x):
            if isinstance(x,dict):
                self.assertFalse(set(x)&sv.PRIVATE_FIELDS)
                for y in x.values():check(y)
            elif isinstance(x,list):
                for y in x:check(y)
            elif isinstance(x,str):self.assertNotIn(x,{'UNVERIFIED','VERIFIED','TEXT_VERIFIED','FOUND_UNVERIFIED','FOUND_VERIFIED','NOT_ASSESSED'})
        check(stable);check(dynamic)

if __name__=='__main__':unittest.main()
