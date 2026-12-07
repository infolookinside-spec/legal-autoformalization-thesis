import copy, unittest
import temporal_resolution as t
import pipeline as v
import joint_grounding as j
import retrieval as r
import source_view as s
import compact_legal
from test_v50_runtime import args,unpack,joint_reply,joint_review

class TemporalPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=v.ROOT; pp=root/'verification_v50_preflight'; env=v.environment(root,pp)
        cls.c=v.context(root,pp,'Outcome - BouwwerkVeranderen',args(),env);cls.cat=env[-1]
    def test_boundary_and_continuing_acts(self):
        self.assertTrue(t.active({'version_date':'2024-01-01'}))
        self.assertTrue(t.active({'version_date':'2025-01-01'}))
        self.assertFalse(t.active({'version_date':'2023-12-31','verification_status':'VERIFIED'}))
        self.assertFalse(t.active({'version_date':'2024-01-01','permitted_use':'DEFINITION_ONLY'}))
        for doc,date in t.CONTINUING_CONSOLIDATIONS:
            self.assertTrue(t.active({'document_id':doc,'version_date':date}))
    def test_real_scope_and_keyword_roots(self):
        self.assertTrue(all(t.active(x) for x in self.c.canonical_sources.values()))
        self.assertTrue(all(t.active(x) for x in self.c.scoped_external.values()))
        self.assertTrue(all(t.active(x) for x in self.c.scoped_local.values()))
        cat=t.ActiveKeywordCatalog(self.cat)
        self.assertTrue(all(t.active(cat.records[x]) for ids in cat.roots.values() for x in ids))
        self.assertTrue(any(t.definition_only(x) for x in self.cat.records.values()))
    def test_historical_definition_only_and_literal_text(self):
        sid,record=next((k,x) for k,x in self.cat.records.items() if t.definition_only(x))
        self.assertFalse(t.active(record))
        q=dict(request_type='DEFINITION_LOOKUP',target_keys=['I001'],source_ids=[],document=record['document_id'],term=record['definition_term'],reason='test exact historical term')
        c,e=r.resolve_round(self.c,[q],[],self.cat,'INITIAL')
        self.assertIn(sid,c.canonical_sources)
        view=s.compact_sources({sid:record},{sid:'S001'})
        self.assertEqual(view['S001']['permitted_use'],'DEFINITION_ONLY')
        self.assertEqual(compact_legal.expand_literal(view,'S001'),compact_legal.norm(record['text']))
        self.assertFalse(set(view['S001'])&s.PRIVATE_FIELDS)
        self.assertNotIn('version',view['S001'])
        q2=dict(request_type='DIRECT_LOOKUP',target_keys=['R001'],source_ids=[],document=record['document_id'],article=record['article_number'],paragraph=None,reason='test old law')
        _,e2=r.resolve_round(c,[q2],[e],self.cat,'INITIAL')
        self.assertTrue(all(not x['retrieved_ids'] for x in e2['requests'].values()))
    def test_historical_terminology_freeze_and_normative_guard(self):
        sid,record=next((k,x) for k,x in self.cat.records.items() if t.definition_only(x) and not t.anchors(x,self.c.canonical_sources))
        q=dict(request_type='DEFINITION_LOOKUP',target_keys=['I001'],source_ids=[],document=record['document_id'],term=record['definition_term'],reason='test exact historical term')
        c,_=r.resolve_round(self.c,[q],[],self.cat,'INITIAL')
        alias=c.source_aliases[sid]
        law=next(k for k,x in c.sources.items() if t.active(x) and x['kind'] not in ('STTR','official_document'))
        reply=joint_reply(j.request_body(c),law=law,definition=('I001','Supplied descriptive meaning.',alias))
        state=j.apply_patch(c,j.blank_state(c),reply)
        f,issues,gates=v.prepare_freeze(c,state,j.validate_review(c,state,joint_review()))
        self.assertEqual((issues,gates),([],[]))
        self.assertIn(sid,{x['source_id'] for x in f['legal_corpus']['contextual_provisions']})
        self.assertNotIn(sid,{x['source_id'] for x in f['legal_corpus']['provisions']})
        self.assertIn(sid,{x['source_id'] for x in f['source_verification_queue']['entries']})
        with self.assertRaises(ValueError):
            j.validate_mapping(c,'R001',{'target_key':'R001','assessment':'SUPPORTED','basis':[{'source_id':alias,'reason':'test'}],'rationale':'test'})

    def test_private_dates_do_not_remove_legal_wording(self):
        value={'document_id':'test','version':'test@2024-01-01','version_date':'2024-01-01','valid_from':'2024-01-01','text':'Applicable from 1 January 2024.'}
        self.assertEqual(s.disclose(value),{'document_id':'test','text':value['text']})

if __name__=='__main__':unittest.main()
