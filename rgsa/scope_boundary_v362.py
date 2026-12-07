#!/usr/bin/env python3
"""Reclassify the reviewed per-model graph with document-boundary semantics.
Primary Graus corpus and explicit DMN/STTR citations seed L0. Follow only one hop from primary seeds. Both internal and external targets are terminal.
All historical edges retained as evidence, not silently deleted from the archive.
This operates on curated evidence, not a new exhaustive extraction of legal citations.
"""
import collections, csv, json, copy, hashlib
from pathlib import Path
R=Path(__file__).resolve().parent
E=R/'verification_v362'/'one_hop'
FIELDS=('level0_article_ids','level0_structural_ids','level1_article_ids','level1_structural_ids')
DIRECT={'DMN_NODE_LABEL','STTR_INPUT_METADATA','DMN_ANNOTATION'}
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def rows(p):return list(csv.DictReader(Path(p).open(encoding='utf-8-sig')))
def dump(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def doc(k,c):return c[k].get('document_id') or 'Op:gm0384'
def roots(s):return set().union(*(s.get(f,[]) for f in FIELDS))
def addressable(k,cat):
    return cat[k]['kind'] in ('Artikel','Bijlage','Tabel')
def close(seeds,edges,cat):
    """One hop only from independently established primary sources."""
    seeds={k for k in seeds if addressable(k,cat)}
    l0=set(seeds); l1=set()
    for e in edges:
        t=e.get('target_id')
        if not t or not addressable(t,cat): continue
        for p in set(e['effective_source_roots'])&seeds:
            (l0 if doc(p,cat)==doc(t,cat) else l1).add(t)
    return l0,l1-l0

def matching(r,allowed,cat,aliases):
    kind='article' if r['kind']=='artikel' else r['kind']; suffix=':'+kind+':'+r['target']; bwb=r['bwb_id']
    a={k for k in allowed if k.startswith(bwb+'@') and k.endswith(suffix)}
    a|={v for k,v in aliases.items() if k.startswith(bwb+'@') and k.endswith(suffix) and v in allowed}
    return a

def main():
    previous=read(E/'previous_policy.json'); ext=read(R/'national_review/external_catalog_v362_verified.json'); local=read(R/'prepared/source_catalog.json'); cat={**local,**ext}
    checks=read(R/'verification_v362/local_verification.json'); occurrences=rows(R/'source_inventory/national_reference_occurrences.csv'); aliases=read(R/'verification_v362/historical_id_resolution.json')
    curated=read(R/'verification_v362/model_reference_edges.json'); assert len(curated)==467
    bymodel=collections.defaultdict(list)
    for r in occurrences:bymodel[r['model_id']].append(r)
    p=copy.deepcopy(previous); audit=[]; assoc=[]; seed_evidence=[]; missing=[]; detail=[]; reviewed=[]
    assert len(p['models'])==81
    for mid,s in p['models'].items():
        old=previous['models'][mid]; allowed=roots(old); initial=set(read(R/'prepared/packages'/f'{mid}.json')['audit_only']['initial_source_ids']); seeds=set(initial)
        for k in initial:seed_evidence.append({'model_id':mid,'target_id':k,'origin':'GRAUS_INITIAL_LEGAL_CORPUS'})
        for r in bymodel[mid]:
            if r['evidence_origin'] not in DIRECT:continue
            if r['kind'] not in ('artikel','bijlage','tabel'):continue
            hit=matching(r,allowed,cat,aliases)
            if len(hit)!=1:
                missing.append({'model_id':mid,'type':'DIRECT_CITATION_UNRESOLVED','occurrence':r,'matches':sorted(hit)});continue
            k=next(iter(hit));seeds.add(k);seed_evidence.append({'model_id':mid,'target_id':k,'origin':r['evidence_origin'],'evidence_id':r['evidence_id'],'literal_reference':r['evidence']})
        ea=old['reference_edges']; es=old.get('structural_reference_edges',[]); edges=ea+es
        # All exact national INITIAL_LEGAL_TEXT references in the inventory must be represented.
        for r in bymodel[mid]:
            if r['evidence_origin']!='INITIAL_LEGAL_TEXT' or r['kind']=='document':continue
            hit=matching(r,allowed,cat,aliases)
            assert any(e.get('target_id') in hit and r['evidence_id'] in e['effective_source_roots'] for e in edges),(mid,r)
        l0,l1=close(seeds,edges,cat); assert l0|l1<=allowed
        def process(e,kind):
            parents=set(e['effective_source_roots']); active=parents&seeds; ignored=parents-active; t=e.get('target_id'); newlevel=0 if t in l0 else 1 if t in l1 else None
            disposition='NON_ADDRESSABLE' if t and not addressable(t,cat) else 'KEPT' if active and t else 'UNRESOLVED' if active else 'TERMINAL_OR_UNREACHABLE_ORIGIN'
            entry={'model_id':mid,'kind':kind,'target_id':t,'law':e['law'],'target':e.get('article',e.get('target')),'old_level':e['level'],'new_level':newlevel,'disposition':disposition,'active_origins':sorted(active),'ignored_origins':sorted(ignored),'original_edge':e}
            audit.append(entry)
            for k in sorted(parents):
                detail.append({'model_id':mid,'kind':kind,'source_id':k,'target_id':t,'same_document':doc(k,cat)==doc(t,cat) if t else None,'source_level':0 if k in l0 else 1 if k in l1 else None,'target_level':newlevel,'expansion':'ALLOWED_FROM_PRIMARY' if k in active and (not t or addressable(t,cat)) else 'NOT_EXPANDED'})
            if not active or (t and not addressable(t,cat)):return None
            # Effective sources are exact currently reachable origins. Original aliases are retained in the audit.
            q={**e,'source_roots':sorted(active),'effective_source_roots':sorted(active),'level':newlevel if t else 1}
            return q
        aa=[q for e in ea if (q:=process(e,'ARTICLE')) is not None]; ss=[q for e in es if (q:=process(e,'STRUCTURAL')) is not None]
        for level, ids in enumerate((l0,l1)):
            s[f'level{level}_article_ids']=sorted(k for k in ids if cat[k]['kind']=='Artikel')
            s[f'level{level}_structural_ids']=sorted(k for k in ids if cat[k]['kind']!='Artikel')
        s.update(seed_source_ids=sorted(seeds),initial_local_ids=sorted(initial),reference_edges=aa,structural_reference_edges=ss,unresolved_targets=[e for e in aa+ss if not e.get('target_id')])
        for k in sorted(allowed):
            ol=0 if k in set(old['level0_article_ids']+old['level0_structural_ids']) else 1
            nl=0 if k in l0 else 1 if k in l1 else None
            assoc.append({'model_id':mid,'source_id':k,'law':cat[k].get('document_abbreviation','Op'),'kind':cat[k]['kind'],'old_level':ol,'new_level':nl,'disposition':'OUTSIDE_TERMINAL_SCOPE' if nl is None else 'UNCHANGED' if nl==ol else 'RECLASSIFIED','verification_status':checks.get(k,cat[k]).get('verification_status'),'alignment_status':checks.get(k,cat[k]).get('alignment_status')})
        reviewed.append({'model_id':mid,'old_roots':len(allowed),'new_roots':len(l0|l1),'removed_roots':sorted(allowed-(l0|l1)),'new_level0':len(l0),'new_level1':len(l1),'seed_count':len(seeds),'article_edges_before':len(ea),'article_edges_after':len(aa),'structural_edges_before':len(es),'structural_edges_after':len(ss)})
    assert not missing,missing
    p['schema']='rgsa-single-hop-v362';p['boundary_rule']='SINGLE_HOP_FROM_PRIMARY';p['limitations']=[
        'Scope uses the frozen reviewed article and structural reference graph. Single-hop classification is complete for this graph only; not a new exhaustive reference extraction.',
        'Prepared Graus initial corpus is retained as primary evidence. Direct DMN/STTR national citations use previously reviewed identity/renumbering aliases; no bare act name creates an entire-document scope.',
        'An independently evidenced primary source stays Level 0 even if cited by another document. Neither internal nor external retrieved targets generate outgoing expansion unless independently primary. Structural descendants of a directly cited provision are content, not reference expansion.',
        'Verification and temporal alignment remain independent from source accessibility. Unretrieved sources are logged, not assessed for necessity.']
    p['frozen_article_edge_count']=len(curated)
    p['external_catalog_sha256']=sha(R/'national_review/external_catalog_v362_verified.json')
    dump(E/'edge_audit.json',audit);dump(E/'edge_origin_audit.json',detail);dump(E/'seed_provenance.json',seed_evidence);dump(E/'model_scope_comparison.json',reviewed);dump(E/'direct_citation_unresolved.json',missing)
    def save_csv(name,data):
        if not data:return
        with (E/name).open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
    save_csv('source_associations.csv',assoc);save_csv('edge_origin_audit.csv',detail)
    # Active vs archived roots, verification exposure, and updated stage-D scope.
    active=set().union(*(roots(x) for x in p['models'].values())); oldactive=set().union(*(roots(x) for x in previous['models'].values()))
    bad=lambda k:cat[k].get('verification_status')!='VERIFIED' or cat[k].get('alignment_status')!='ALIGNED'
    extroots={k for k,v in ext.items() if not v.get('parent_ids')}
    def exposure(pol):
        models=[]
        for m,s in pol['models'].items():
            ids=roots(s)&extroots; a=[k for k in sorted(ids) if cat[k]['kind']=='Artikel' and bad(k)];b=[k for k in sorted(ids) if cat[k]['kind']!='Artikel' and bad(k)]
            models.append({'model_id':m,'article_blocker_roots':a,'structural_blocker_roots':b})
        return {'models_with_article_blockers':sum(bool(x['article_blocker_roots']) for x in models),'models_with_structural_blockers':sum(bool(x['structural_blocker_roots']) for x in models),'models_without_national_root_blockers':sum(not x['article_blocker_roots'] and not x['structural_blocker_roots'] for x in models),'models':models}
    before=exposure(previous); after=exposure(p); dump(E/'model_blocker_exposure.json',{'before':before,'after':after})
    structural=[{'source_id':k,'law':ext[k]['document_abbreviation'],'level0_models':sum(k in s['level0_structural_ids'] for s in p['models'].values()),'level1_models':sum(k in s['level1_structural_ids'] for s in p['models'].values()),'verification_status':ext[k]['verification_status'],'alignment_status':ext[k]['alignment_status']} for k in sorted(extroots) if ext[k]['kind']!='Artikel'];save_csv('structural_active_scope.csv',structural)
    art=[{'source_id':k,'law':ext[k]['document_abbreviation'],'article':ext[k]['article_number'],'level0_models':sum(k in s['level0_article_ids'] for s in p['models'].values()),'level1_models':sum(k in s['level1_article_ids'] for s in p['models'].values()),'verification_status':ext[k]['verification_status'],'alignment_status':ext[k]['alignment_status']} for k in sorted(extroots) if ext[k]['kind']=='Artikel'];save_csv('article_active_scope.csv',art)
    summary={'models':81,'frozen_article_edges':len(curated),'reviewed_article_edges':sum(x['kind']=='ARTICLE' for x in audit),'reviewed_structural_edges':sum(x['kind']=='STRUCTURAL' for x in audit),'active_article_edges':sum(len(s['reference_edges']) for s in p['models'].values()),'active_structural_edges':sum(len(s['structural_reference_edges']) for s in p['models'].values()),'ignored_edge_origins':sum(x['expansion']!='ALLOWED_FROM_PRIMARY' for x in detail),'model_source_associations_before':len(assoc),'model_source_associations_after':sum(x['new_level'] is not None for x in assoc),'associations_removed':sum(x['new_level'] is None for x in assoc),'associations_reclassified':sum(x['disposition']=='RECLASSIFIED' for x in assoc),'models_with_removed_roots':sum(bool(x['removed_roots']) for x in reviewed),'old_level_counts':dict(collections.Counter(x['old_level'] for x in assoc)),'new_level_counts':dict(collections.Counter(x['new_level'] for x in assoc if x['new_level'] is not None)),'old_active_external_article_roots':sum(k in extroots and cat[k]['kind']=='Artikel' for k in oldactive),'active_external_article_roots':sum(k in extroots and cat[k]['kind']=='Artikel' for k in active),'active_verified_aligned_external_article_roots':sum(k in extroots and cat[k]['kind']=='Artikel' and not bad(k) for k in active),'old_active_structural_roots':sum(k in extroots and cat[k]['kind']!='Artikel' for k in oldactive),'active_structural_roots':sum(k in extroots and cat[k]['kind']!='Artikel' for k in active),'active_verified_aligned_structural_roots':sum(k in extroots and cat[k]['kind']!='Artikel' and not bad(k) for k in active),'removed_external_roots':sorted((oldactive-active)&extroots),'remaining_external_root_blockers':sorted(k for k in active&extroots if bad(k)),'before':{k:v for k,v in before.items() if k!='models'},'after':{k:v for k,v in after.items() if k!='models'},'direct_citations_unresolved':len(missing),'api_calls':0}
    dump(E/'summary.json',summary);dump(R/'source_policy_v362.json',p); print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
