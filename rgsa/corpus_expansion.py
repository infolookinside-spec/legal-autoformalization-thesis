"""Private deterministic article-level corpus expansion metrics; no LLM input."""
def report(scope, catalog, initial, obtained, corpus, status):
    fields=('level0_article_ids','level1_article_ids','level0_structural_ids','level1_structural_ids')
    roots=set().union(*(scope.get(f,[]) for f in fields))
    seeds=set(scope['seed_source_ids']); graus=set(scope['initial_local_ids'])
    # Keyword discovery extends the observed retrieval set, not the predeclared
    # reference scope. Preserve the original 'available' metric and identify the
    # newly retrieved article/definition roots separately.
    reference_roots=set(roots)
    keyword_roots=set()
    for k,v in obtained.items():
        if k not in scope.get('source_fingerprints',{}) and v.get('kind')!='STTR':
            root=v.get('article_id') or k
            if root in obtained and obtained[root].get('kind') in ('Artikel','Begrip') and root not in reference_roots:keyword_roots.add(root)
    roots|=keyword_roots
    catalog={**catalog,**obtained}
    def root_ids(ids):
        result=set()
        for k in ids:
            if k not in catalog: continue
            v=catalog[k]
            if k in roots: result.add(k);continue
            if v.get('article_id') in roots:result.add(v['article_id']);continue
            result.update(p for p in v.get('parent_ids',[]) if p in roots)
        return result
    def split(ids):
        return {'articles':sorted(k for k in ids if catalog[k]['kind']=='Artikel'), 'other_roots':sorted(k for k in ids if catalog[k]['kind']!='Artikel')}
    def group(ids):
        g=split(ids);return {**g,'article_count':len(g['articles']),'other_root_count':len(g['other_roots'])}
    ready=status in ('CANDIDATE_READY_FOR_HUMAN_APPROVAL','PROVISIONAL_CANDIDATE_SOURCE_VERIFICATION_REQUIRED') and corpus is not None
    retained=root_ids(x['source_id'] for f in ('provisions','contextual_provisions','official_documents') for x in corpus[f]) if ready else None
    initial_roots=root_ids(initial);obtained_roots=root_ids(obtained)
    incoming={k for g in scope.get('reference_lookup_graph',{}).values() for k in g['incoming']}
    outgoing={k for g in scope.get('reference_lookup_graph',{}).values() for k in g['outgoing']}
    result={'model_id':scope['model_id'],'status':status,'assessment_complete':ready,'graus_original':group(graus),'primary':group(seeds),'available_additional':group(reference_roots-seeds),'keyword_retrieved_outside_reference_scope':group(keyword_roots),'initial_additional_to_graus':group(initial_roots-graus),'retrieved_additional_to_primary':group((obtained_roots-initial_roots)-seeds),'obtained_additional_to_primary':group(obtained_roots-seeds),'required_total':None,'required_additional_to_primary':None,'required_additional_to_graus':None,'required_graus_retained':None,'required_direct_seed_additions':None,'required_incoming_only':None,'required_outgoing_only':None,'required_both_directions':None,'required_keyword_outside_reference_scope':None,'graus_expansion_ratio':None,'graus_missing_share_of_required':None}
    if ready:
        extra=retained-seeds; new=retained-graus
        result.update(required_total=group(retained),required_additional_to_primary=group(extra),required_additional_to_graus=group(new),required_graus_retained=group(retained&graus),required_direct_seed_additions=group(retained&(seeds-graus)),required_incoming_only=group(extra&(incoming-outgoing)),required_outgoing_only=group(extra&(outgoing-incoming)),required_both_directions=group(extra&incoming&outgoing),required_keyword_outside_reference_scope=group(retained&keyword_roots))
        n=result['required_additional_to_graus']['article_count']; b=result['graus_original']['article_count']; t=result['required_total']['article_count']
        result.update(graus_expansion_ratio=n/b if b else None,graus_missing_share_of_required=n/t if t else None)
    return result

def aggregate(reports):
    done=[r for r in reports if r['assessment_complete']]
    return {'models_reported':len(reports),'models_candidate_ready':len(done),'models_not_assessed':len(reports)-len(done),'models_requiring_articles_outside_graus':sum(r['required_additional_to_graus']['article_count']>0 for r in done),'additional_article_model_associations':sum(r['required_additional_to_graus']['article_count'] for r in done),'unique_additional_articles':len({k for r in done for k in r['required_additional_to_graus']['articles']}),'models':sorted(reports,key=lambda r:r['model_id'])}
