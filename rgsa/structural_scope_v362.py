"""Classify already-curated structural sources by per-model citation provenance.
No new source targets or recursive reference expansion. Historical aliases resolve
only through the pre-existing structural renumbering map.
"""
import collections
DIRECT = {'DMN_NODE_LABEL','STTR_INPUT_METADATA'}

def classify(mid, structural_ids, level0_articles, catalogue, occurrences, renumbering):
    aliases = collections.defaultdict(set)
    for r in renumbering:
        aliases[r['source_id']].add((r['law'], 'bijlage', r['old']))
    direct=[]; indirect=[]; edges=[]; provenance=[]
    for sid in sorted(set(structural_ids)):
        v=catalogue[sid]; kind,target=sid.rsplit(':',2)[-2:]; law=v['document_abbreviation']
        keys={(law,kind,target)}|aliases[sid]
        evidence=[r for r in occurrences if r['model_id']==mid and (r['law'],r['kind'],r['target']) in keys]
        assert evidence, (mid,sid,'no citation evidence')
        assert all(r['evidence_origin'] in DIRECT|{'INITIAL_LEGAL_TEXT'} for r in evidence), (mid,sid,'unknown evidence origin')
        parents=sorted({r['evidence_id'] for r in evidence if r['evidence_origin']=='INITIAL_LEGAL_TEXT'})
        assert set(parents)<=set(level0_articles), (mid,sid,'non-Level-0 parent',parents)
        level=0 if any(r['evidence_origin'] in DIRECT for r in evidence) else 1
        (direct if level==0 else indirect).append(sid)
        records=[{k:r[k] for k in ('law','kind','target','evidence_origin','evidence_id','evidence')} for r in evidence]
        provenance.append({'model_id':mid,'target_id':sid,'level':level,'evidence':records})
        if parents:
            edges.append({'source_roots':parents,'effective_source_roots':parents,'law':law,'kind':kind,'target':target,'target_id':sid,'level':level,'evidence':[r for r in records if r['evidence_origin']=='INITIAL_LEGAL_TEXT']})
    return direct, indirect, edges, provenance
