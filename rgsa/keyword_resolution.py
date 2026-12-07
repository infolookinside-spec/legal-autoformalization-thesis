"""Bounded lexical discovery, not legal inference. Read-only SQLite per query.
The original reference scope remains unchanged. Keyword hits are only candidates;
chosen hits enter a private target-linked retrieval journal. Previously verified
records retain their original status; new RTF extracts remain unverified.
"""
import collections, functools, hashlib, json, re, sqlite3
from contextlib import closing
from pathlib import Path
import runtime
import historical_definitions as hd
import active_definitions as ad
from rgsa_keyword_catalog.search_laws import search

LAWS=('OP','Awb','Ow','Ob','Bbl','Bkl','Bal','Or')
TOP_K=10
MAX_QUERIES=12
MAX_PER_TARGET=3
MAX_SELECTED=3
MAX_TEXT=100000
ROLES=('keyword_query','keyword_screen')
POLICY='GLOBAL_DEFINITION_RESOLUTION_V3824'
SEARCH_LAWS=(*LAWS,*hd.SEARCH_LAWS,'HISTORICAL_DEFINITIONS')

def check(ok,msg):
    if not ok: raise ValueError(msg)

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def words(s):return ' '.join(re.findall(r'[^\W_]+',s.casefold(),flags=re.UNICODE))

def unique_query(q):return (q['law'],words(q['query']))


def historical_date_supported(query):
    return all(d in ad.HISTORICAL_DATES for d in ad.date_literals(query))


class Catalog:
    def __init__(self,root,policy):
        self.db=Path(root)/'rgsa_keyword_catalog/legal_search.sqlite'
        self.manifest=self.db.with_suffix('.manifest.json')
        self.fingerprint={'policy':POLICY,'index_sha256':sha(self.db),'manifest_sha256':sha(self.manifest),'raw_archive_sha256':sha(self.db.parent/'BWBR00.zip'),'top_k':TOP_K,'max_queries_per_round':MAX_QUERIES,'max_queries_per_target':MAX_PER_TARGET,'max_selected_per_query':MAX_SELECTED}
        manifest=json.loads(self.manifest.read_text());check(manifest['date']=='2024-01-01','Unexpected keyword reference date')
        historical=manifest.get('historical_sources',{})
        check(manifest.get('historical_definition_date')==hd.DATE and set(historical)==set(hd.LAWS),'Incomplete historical definition catalogue')
        for did,src in historical.items():
            path=Path(root)/'historical_laws_2023'/src['file']
            check(src['valid_from']<=hd.DATE<=src['valid_to'] and src['title']==hd.LAWS[did] and sha(path)==src['sha256'],'Historical edition or raw document changed: '+did)
        self.fingerprint['historical_definition_date']=hd.DATE
        self.records=dict(policy.all)
        self.roots={}; self.by_hit={}; self.hit_meta={}; self.definitions=ad.DefinitionIndex();self.historical_by_term=collections.defaultdict(list);self.hit_by_source={}
        existing=collections.defaultdict(list)
        for k,v in policy.external.items():
            if v.get('kind')=='Artikel' and v.get('version_date')=='2024-01-01' and not v.get('parent_ids'):
                existing[(v.get('document_id'),v.get('article_number'))].append(k)
        with closing(sqlite3.connect(self.db.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            for row in db.execute('SELECT * FROM records ORDER BY id'):
                row=dict(row);hid=row['id'];sid=None
                # Only complete addressable articles/definitions are admitted.
                # Raw overlapping appendix chunks remain discovery-only.
                if row['law']=='OP' and row['source_ref'] in policy.local and row['kind'] in ('article','definition'):
                    sid=row['source_ref'];check(policy.local[sid]['text']==row['body'],'Local search record differs from frozen catalogue')
                elif row['kind']==hd.KIND:
                    sid,record=hd.make_record(row,manifest)
                    check(sid not in self.records,'Duplicate historical definition address '+sid)
                    self.records[sid]=record
                elif row['kind']=='national_definition' and row['law'] in LAWS[1:]:
                    # Scope-sensitive stable address: same term in different acts
                    # or glossary sections is not the same legal definition.
                    from urllib.parse import quote
                    appendix,section,scope_text=row['context'].split(' / ',2)
                    address=':'.join(quote(x,safe='') for x in (appendix,section,row['heading']))
                    sid=f"KW:{row['document_id']}@2024-01-01:definition:{address}"
                    check(sid not in self.records,'Duplicate national definition '+sid)
                    self.records[sid]={'source_id':sid,'kind':'Begrip','article_id':sid,'parent_ids':[],
                        'text':row['body'],'heading':appendix+' / '+section+' / '+row['heading'],
                        'definition_scope':scope_text,'definition_term':row['heading'],
                        'document_id':row['document_id'],'document_abbreviation':row['law'],'document_title':row['law'],
                        'origin':manifest['sources'][row['document_id']]['url'],'official_url':manifest['sources'][row['document_id']]['url'],
                        'version':row['document_id']+'@2024-01-01','version_date':'2024-01-01',
                        'historical_status':'DISCOVERY_ONLY_RTF','verification_status':'UNVERIFIED','alignment_status':'UNVERIFIED',
                        'source_sha256':row['raw_sha256'],'raw_file':row['source_ref'].split(' | ')[0],
                        'verification_evidence':{'source_ref':row['source_ref'],'validity':row['validity'],'index_record_id':hid,
                            'scope_text':scope_text,'note':'RTF glossary entry; independently verify full text, scope, structure and historical applicability before export.'}}
                elif row['kind']=='article' and row['law'] in LAWS[1:] and row['article'] and row['body'].strip() and len(row['body'])<MAX_TEXT and not re.fullmatch(r'\s*\[?(?:Vervallen|Gereserveerd)\]?\.?\s*',row['body'],re.I):
                    matches=existing[(row['document_id'],row['article'])]
                    # Ambiguous historical editions are not silently unified.
                    if len(matches)==1:sid=matches[0]
                    elif not matches:
                        sid=f"KW:{row['document_id']}@2024-01-01:article:{row['article']}"
                        check(sid not in self.records,'Duplicate indexed article address '+sid)
                        self.records[sid]={'source_id':sid,'kind':'Artikel','article_id':sid,'parent_ids':[],'text':row['heading']+'\n'+row['body'],'heading':row['heading'],'article_number':row['article'],'document_id':row['document_id'],'document_abbreviation':row['law'],'document_title':row['law'],'origin':manifest['sources'][row['document_id']]['url'],'version':row['document_id']+'@2024-01-01','version_date':'2024-01-01','historical_status':'DISCOVERY_ONLY_RTF','verification_status':'UNVERIFIED','alignment_status':'UNVERIFIED','source_sha256':row['raw_sha256'],'raw_file':row['source_ref'].split(' | ')[0],'verification_evidence':{'source_ref':row['source_ref'],'validity':row['validity'],'index_record_id':hid,'note':'RTF discovery extract only; text and structure must be independently checked before use as retained legal evidence.'}}
                if sid is not None:
                    self.by_hit[hid]=sid
                    self.definitions.add(row,sid)
                    self.hit_meta[hid]={'candidate_id':hid,'law':row['law'],'article':row['article'],'heading':row['heading'],'context':row['context'],'kind':row['kind'],'source_id':sid,'verification_status':self.records[sid].get('verification_status'),'alignment_status':self.records[sid].get('alignment_status')}
                    self.hit_by_source.setdefault(sid,hid)
                    if hd.is_historical(self.records[sid]):
                        self.hit_meta[hid].update(version_date=hd.DATE,permitted_use=hd.USE,document_title=self.records[sid]['document_title'])
                        self.historical_by_term[ad.norm(row['heading'])].append(sid)
        self.definitions.finalize(self.records)
        self.historical_ids=functools.lru_cache(maxsize=4096)(self._historical_ids)
        # Precompute exact source neighborhoods (root plus addressable descendants).
        rootset=set(self.by_hit.values());children=collections.defaultdict(list)
        for sid,v in self.records.items():
            for parent in set(v.get('parent_ids',[]))&rootset:children[parent].append(sid)
        self.roots={k:tuple(sorted({k,*children[k]})) for k in rootset}
    def _historical_ids(self,term,preferred=None):
        # Never combine temporal editions in an ordinary current-law lookup.
        return tuple(sorted(set(self.historical_by_term.get(ad.norm(term),())),
                            key=lambda sid:(self.records[sid]['document_id']!=preferred,sid)))

    def historical_exact(self,q):
        if q.get('request_type','DIRECT_LOOKUP') not in ('DIRECT_LOOKUP','DEFINITION_LOOKUP'):return []
        if not historical_date_supported(q.get('query','')):return []
        parsed=ad.split_query(q.get('query',''))
        if not parsed:return []
        term,_=parsed
        return list(self.historical_ids(term,hd.requested_document(q.get('document',''))))

    def historical_hints(self,ids):
        # Discovery metadata only, deliberately no visible source ID or text.
        # An unanchored old definition is NOT admitted as legal evidence.
        return [{'document':v['document_id'],'document_title':v['document_title'],
                 'article_number':v.get('article_number'),'heading':v['heading'],
                 'definition_term':v['definition_term'],'definition_scope':v['definition_scope'],
                 'version_date':hd.DATE,'status':'REQUIRES_EXPLICIT_CURRENT_REFERENCE'}
                for v in (self.records[s] for s in ids)]

    def historical_resolution(self,q,active):
        if q.get('request_type','DIRECT_LOOKUP') not in ('DIRECT_LOOKUP','DEFINITION_LOOKUP'):return None
        # Reuse the prior narrow explicit-address resolver, then discover exact
        # terms globally. The current-law incorporation proof remains mandatory.
        clean={k:v for k,v in q.items() if k not in ('active_definition_lookup','historical_definition_lookup')}
        explicit=ad.historical_intent(clean)
        if not historical_date_supported(clean.get('query','')):
            return {'ids':[],'hints':[],'anchors':[]} if explicit else None
        legacy=hd.explicit_matches(clean,self.records,active)
        if clean.get('source_ids') and not explicit:return None
        current=self.definitions.resolve(clean,self.records)
        # An ordinary successful current lookup does not search the old partition.
        if not explicit and legacy is None and current is not None and current['ids']:return None
        ids=self.historical_exact(clean)
        anchored=[s for s in ids if hd.anchors(self.records[s],active)]
        if not explicit and legacy is None and not anchored:return None
        # Explicit historical requests never silently become active-law requests.
        matches=list(dict.fromkeys([*(legacy or []),*anchored]))
        if not matches and not explicit and legacy is None:return None
        return {'ids':matches,'hints':self.historical_hints(ids),
                'anchors':sorted({a for sid in matches for a in hd.anchors(self.records[sid],active)})}

    def active_resolution(self,q):
        result=self.definitions.resolve(q,self.records)
        if result is None:
            # A bare term missing from current law can still be recognized as
            # a definition discovery when the historical exact index knows it.
            if not ad.current_intent(q) or q.get('source_ids') or not self.historical_exact(q):return None
            result={'term':ad.split_query(q['query'])[0],'ids':[],'links':[]}
        result['historical_hints']=self.historical_hints(self.historical_exact(q)) if not result['ids'] and ad.current_intent(q) else []
        return result

    def resolve_historical_requests(self,requests,sources):
        added={};changed=[]
        active={k:v for k,v in sources.items() if not hd.is_historical(v) and v.get('kind') not in ('STTR','official_document')}
        for key,q in requests.items():
            if q.get('retrieval_status')!='PENDING':continue
            result=self.historical_resolution(q,active)
            if result is None:continue
            matches=result['ids']
            q.update(historical_definition_lookup=True,historical_scope_source_ids=sorted(active),historical_anchor_source_ids=result['anchors'],
                     historical_definition_candidates=result['hints'],matched_ids=matches,retrieved_ids=matches,
                     retrieval_status='RESOLVED' if matches else 'HISTORICAL_DEFINITION_NOT_RESOLVED',
                     verification_status='UNVERIFIED' if matches else 'NOT_ASSESSED')
            if matches:
                changed.append(key)
                added.update({sid:self.records[sid] for sid in matches if sid not in sources})
        return added,changed

    def resolve_active_definition_requests(self,requests,sources):
        added={};changed=[]
        for key,q in requests.items():
            if q.get('retrieval_status')!='PENDING':continue
            result=self.active_resolution(q)
            if result is None:continue
            matches=result['ids']
            status='RESOLVED' if matches else 'ACTIVE_DEFINITION_NOT_RESOLVED'
            verification='VERIFIED' if matches and all(self.records[s].get('verification_status')=='VERIFIED' for s in matches) else 'UNVERIFIED' if matches else 'NOT_ASSESSED'
            q.update(active_definition_lookup=True,definition_term=result['term'],definition_reference_links=result['links'],
                     historical_definition_candidates=result['historical_hints'],matched_ids=matches,retrieved_ids=matches,
                     retrieval_status=status,verification_status=verification)
            if matches:
                changed.append(key)
                added.update({sid:self.records[sid] for sid in matches if sid not in sources})
        return added,changed
    def aliases(self,base):
        # Initial scope aliases never change. The additional namespace is stable
        # over retrieval rounds and over resume/export. It is not sent as an index.
        extra=sorted(set(self.records)-set(base))
        return {**base,**{sid:f'K{i:05d}' for i,sid in enumerate(extra,1)}}
    def hits(self,query):
        law=query['law'];text=query['query'];parsed=ad.split_query(text)
        explicit=bool(ad.MARKER.search(text));historical=law in (*hd.SEARCH_LAWS,'HISTORICAL_DEFINITIONS')
        if historical and not historical_date_supported(text):return []
        # Explicit historical dates cannot be looked up against the 2024 partition.
        if not historical and (ad.historical_intent({'document':law,'query':text}) or (explicit and not ad.current_intent({'document':law,'query':text}))):return []
        # Keyword queries sometimes add discriminating words after the marker.
        # Only a genuinely exact prefix already present in the index qualifies.
        if not parsed and explicit:
            prefix=text[:ad.MARKER.search(text).start()].strip(' ,;:')
            if prefix and not ad.ADDRESS.match(prefix):parsed=(ad.norm(prefix),'')
        preferred=[]
        if parsed:
            term,qualifier=parsed
            if historical:
                preferred=[self.hit_by_source[s] for s in self.historical_exact({'document':law,'query':text})]
                if not preferred:
                    preferred=[self.hit_by_source[s] for s in self.historical_ids(term,hd.requested_document(law))]
            elif law in (*LAWS,'ALL') and not ad.historical_intent({'document':law,'query':text}):
                ids,_=self.definitions.candidates(term,ad.law_for(law),qualifier)
                preferred=[self.hit_by_source[s] for s in ids]
        if preferred:
            # All exact scoped candidates are returned; no BM25 distractors or
            # arbitrary truncation of same-term definitions. Ordinary searches
            # remain bounded by TOP_K and by their requested act.
            candidates=list(dict.fromkeys(preferred))
        else:
            selector=None if law=='ALL' or (explicit and not historical) else 'HISTORICAL_DEFINITIONS' if historical else law
            rows=search(self.db,text,selector,TOP_K,addressable=True)
            candidates=list(dict.fromkeys(row['id'] for row in rows))
        result=[];seen=set()
        for hid in candidates:
            if hid not in self.by_hit:continue
            meta=self.hit_meta[hid];sid=meta['source_id'];src=self.records[sid]
            if sid in seen:continue
            seen.add(sid)
            result.append({**meta,'rank':len(result)+1,'excerpt':src['text'][:3200]})
            if not preferred and len(result)==TOP_K:break
        return result


def definition_request(q):
    return (q.get('request_type','DIRECT_LOOKUP') in ('DIRECT_LOOKUP','DEFINITION_LOOKUP') and
            bool(q.get('active_definition_lookup') or q.get('historical_definition_candidates') or
                 ad.MARKER.search(q.get('query',''))))

def definition_fallbacks(reg):
    # One keyword planning opportunity for each unresolved definition request /
    # target association, even when the row is SUPPORTED or MISMATCH. The existing
    # per-target and per-round budgets still apply; successful requests are never
    # implicitly retained or repeated.
    attempted={(x['request_id'],x['target_key']) for e in reg.get('keyword_search_rounds',[]) for x in e.get('definition_fallbacks',[])}
    out=[]
    for key,q in reg['requests'].items():
        if q.get('retrieval_status') in ('PENDING','RESOLVED') or not definition_request(q):continue
        for x in q.get('target_questions',[]):
            k=x['target_key'];pair=(key,k)
            if k in reg['records'] and pair not in attempted:
                out.append({'request_id':key,'target_key':k})
                attempted.add(pair)
    return out

def gaps(reg):
    fallback={x['target_key'] for x in definition_fallbacks(reg)}
    return [k for k in reg['targets'] if k in fallback or reg['records'].get(k,{}).get('assessment')=='SOURCE_GAP']

def validate_queries(reply,keys,previous):
    check(isinstance(reply,dict) and set(reply)=={'queries'} and isinstance(reply['queries'],list) and len(reply['queries'])<=MAX_QUERIES,'Invalid keyword query envelope or budget')
    seen=set();counts=collections.Counter();pairs=set()
    for event in previous:
        for q in event['queries']:
            for k in q['target_keys']:counts[k]+=1;pairs.add((k,unique_query(q)))
    result=[]
    for q in reply['queries']:
        check(isinstance(q,dict) and set(q)=={'request_type','law','query','reason','target_keys'} and q['request_type']=='KEYWORD_SEARCH','Invalid keyword request schema')
        check(q['law'] in (*SEARCH_LAWS,'ALL') and isinstance(q['query'],str) and 1<=len(q['query'])<=240 and 1<=len(words(q['query']).split())<=18 and isinstance(q['reason'],str) and 0<len(q['reason'].strip())<=800,'Invalid keyword query/law/reason')
        ks=q['target_keys'];check(isinstance(ks,list) and ks and all(isinstance(k,str) for k in ks) and len(ks)==len(set(ks)) and set(ks)<=set(keys),'Keyword query must target current blocking SOURCE_GAP records')
        token=unique_query(q);check(token not in seen,'Duplicate query; group related targets');seen.add(token)
        for k in ks:
            check(counts[k]<MAX_PER_TARGET and (k,token) not in pairs,'Keyword query budget or repeated target/query');counts[k]+=1;pairs.add((k,token))
        result.append(dict(q))
    return result

def validate_selection(reply,queries,hits):
    check(isinstance(reply,dict) and set(reply)=={'selections'} and isinstance(reply['selections'],list),'Invalid candidate selection envelope')
    seen=set();result=[]
    for x in reply['selections']:
        check(isinstance(x,dict) and set(x)=={'query_index','candidate_id','reason','target_keys'},'Invalid candidate selection schema')
        i=x['query_index'];hid=x['candidate_id'];check(type(i) is int and 0<=i<len(queries) and type(hid) is int and hid in {z['candidate_id'] for z in hits[i]},'Candidate was not returned by the specified query')
        ks=x['target_keys'];check(isinstance(ks,list) and ks and all(isinstance(k,str) for k in ks) and len(ks)==len(set(ks)) and set(ks)<=set(queries[i]['target_keys']),'Selection target outside query')
        check(isinstance(x['reason'],str) and 0<len(x['reason'].strip())<=800 and (i,hid) not in seen,'Invalid or duplicate candidate selection');seen.add((i,hid));result.append(dict(x))
    check(all(sum(x['query_index']==i for x in result)<=MAX_SELECTED for i in range(len(queries))),'Too many selected candidates per query')
    return result

def materialize(event,catalog):
    requests={};added={}
    for selection in event['selections']:
        i=selection['query_index'];q=event['queries'][i];sid=catalog.by_hit[selection['candidate_id']];ids=catalog.roots[sid]
        key=runtime.digest([POLICY,event['round'],i,selection['candidate_id'],selection['target_keys']])[:16]
        rec={'request_id':key,'request_type':'KEYWORD_SEARCH','document':q['law'],'query':q['query'],'reason':q['reason'],'classification':'SEMANTIC_DEPENDENCY','source_ids':[sid],'retrieval_status':'RESOLVED','matched_ids':[sid],'retrieved_ids':list(ids),'verification_status':'VERIFIED' if all(catalog.records[s].get('verification_status')=='VERIFIED' for s in ids) else 'UNVERIFIED','target_questions':[{'target_key':k,'reason':selection['reason'],'classification':'SEMANTIC_DEPENDENCY','request_type':'KEYWORD_SEARCH','document':q['law'],'query':q['query']} for k in selection['target_keys']]}
        check(key not in requests,'Keyword request collision');requests[key]=rec
        for s in ids:added[s]=catalog.records[s]
    return requests,added

def verify_used(r,scope,sources,sttr,reg,catalog,max_rounds,replay=False):
    base={s:v for s,v in sources.items() if s in scope['source_fingerprints'] or s in sttr}
    r.scope362.verify_used(scope,base,sttr)
    expected={};authorized={};previous=[]
    events=reg.get('keyword_search_rounds',[])
    check(len(events)<=max_rounds,'Keyword round budget exceeded')
    fallback_seen=set()
    for i,e in enumerate(events):
        for item in e.get('definition_fallbacks',[]):
            check(set(item)=={'request_id','target_key'},'Invalid definition fallback receipt')
            key,k=item['request_id'],item['target_key'];q=reg['requests'].get(key,{})
            check((key,k) not in fallback_seen and k in e['gap_keys'] and q.get('retrieval_status') not in ('PENDING','RESOLVED') and definition_request(q) and any(x['target_key']==k for x in q.get('target_questions',[])),'Invalid definition fallback association')
            fallback_seen.add((key,k))
        check(e['round']==i and set(e['gap_keys'])<=set(reg['targets']),'Invalid keyword round')
        validate_queries({'queries':e['queries']},e['gap_keys'],previous)
        # On resume/export, re-run exact lexical retrieval; save-time checks use
        # the already captured results to avoid repeating all FTS searches.
        if replay:check(e['hits']==[catalog.hits(q) for q in e['queries']],'Keyword search evidence changed')
        validate_selection({'selections':e['selections']},e['queries'],e['hits'])
        req,delta=materialize(e,catalog);expected.update(req);authorized.update(delta);previous.append(e)
    actual={k:v for k,v in reg['requests'].items() if v.get('request_type')=='KEYWORD_SEARCH'}
    if reg.get('policy') in ('RGSA_V4_UNIFIED_RETRIEVAL_GLOBAL_REVIEW','RGSA_V48_UNIFIED_REPAIR','RGSA_V49_CANONICAL_SPARSE','RGSA_V410_EXTERNAL_BEHAVIOUR','RGSA_V411_SEMANTICS_BEFORE_ADAPTATION'):
        import unified_retrieval
        check(not events,'Legacy keyword screening journal in v4')
        authorized.update(unified_retrieval.verify_keyword_sources(reg,sources,catalog,replay))
    else:check(actual==expected,'Keyword request journal differs from recorded selection')
    # Replay the exact dated definition lookups against the active source snapshot.
    recorded={k for e in reg.get('source_retrieval_rounds',[]) for k in e['request_ids']}
    for key,q in reg['requests'].items():
        if not q.get('historical_definition_lookup'):continue
        ids=q.get('historical_scope_source_ids',[])
        check(key in recorded and ids==sorted(set(ids)) and set(ids)<=set(sources),'Invalid historical retrieval journal')
        active={s:sources[s] for s in ids}
        check(all(not hd.is_historical(v) and v.get('kind') not in ('STTR','official_document') for v in active.values()),'Invalid historical reference anchor scope')
        result=catalog.historical_resolution(q,active)
        check(result is not None,'Historical lookup is no longer applicable')
        matches=result['ids']
        check(matches is not None and matches==q.get('matched_ids')==q.get('retrieved_ids') and q.get('retrieval_status')==('RESOLVED' if matches else 'HISTORICAL_DEFINITION_NOT_RESOLVED') and q.get('verification_status')==('UNVERIFIED' if matches else 'NOT_ASSESSED'),'Historical definition lookup changed')
        check(q.get('historical_anchor_source_ids')==result['anchors'] and q.get('historical_definition_candidates')==result['hints'],'Historical applicability anchors or candidates changed')
        authorized.update({sid:catalog.records[sid] for sid in matches})
    for key,q in reg['requests'].items():
        if not q.get('active_definition_lookup'):continue
        check(key in recorded and not q.get('historical_definition_lookup'),'Invalid active definition retrieval journal')
        result=catalog.active_resolution(q)
        check(result is not None,'Active definition lookup is no longer applicable')
        matches=result['ids']
        check(q.get('definition_term')==result['term'] and q.get('definition_reference_links')==result['links'] and q.get('historical_definition_candidates')==result['historical_hints'],'Definition term, reference links or historical candidates changed')
        verification='VERIFIED' if matches and all(catalog.records[s].get('verification_status')=='VERIFIED' for s in matches) else 'UNVERIFIED' if matches else 'NOT_ASSESSED'
        check(matches is not None and matches==q.get('matched_ids')==q.get('retrieved_ids') and q.get('retrieval_status')==('RESOLVED' if matches else 'ACTIVE_DEFINITION_NOT_RESOLVED') and q.get('verification_status')==verification,'Active definition lookup changed')
        authorized.update({sid:catalog.records[sid] for sid in matches})
    check(set(sources)-set(base)<=set(authorized) and set(authorized)<=set(sources),'Unrecorded keyword source or missing retrieved source')
    check(all(runtime.digest(v)==runtime.digest(sources[s]) for s,v in authorized.items()),'Keyword retrieved source changed')


def run_round(r,a,folder,reg,sources,view,aliases,catalog):
    """Plan, retrieve, screen. Caller must remap before further retrieval; independent review follows the completed discovery batch.
    No request is made if the model has no recorded material source gap. A correctable REVISE may precede search.
    """
    previous=reg.get('keyword_search_rounds',[]);ks=gaps(reg);i=len(previous)
    if not ks or i>=a.keyword_rounds:return None
    eligible=[k for k in ks if sum(k in q['target_keys'] for e in previous for q in e['queries'])<MAX_PER_TARGET]
    if not eligible:return None
    # Supply only current gaps and the relevant prior evidence, not the whole legal index.
    def gap_summary(k):
        row=reg['records'][k];basis=[b['source_id'] for b in row['basis']+row['excluded_dependencies']]
        return {'target_key':k,'rationale':row['rationale'],'failed_definition_requests':[{'document':reg['requests'][x['request_id']]['document'],'query':reg['requests'][x['request_id']]['query'],'historical_definition_candidates':reg['requests'][x['request_id']].get('historical_definition_candidates',[])} for x in definition_fallbacks(reg) if x['target_key']==k],'existing_legal_evidence':[{'heading':sources[s].get('heading',''),'text':sources[s]['text'][:600]} for s in dict.fromkeys(basis) if sources[s]['kind']!='STTR']}
    payload={'model_id':reg['model_id'],'activity':view.get('provenance',{}),'gaps':[gap_summary(k) for k in eligible],'previous_queries':[q for e in previous for q in e['queries']],'failed_reference_requests':[{'document':q.get('document'),'query':q.get('query'),'reason':q.get('reason'),'retrieval_status':q.get('retrieval_status'),'historical_definition_candidates':q.get('historical_definition_candidates',[])} for q in reg['requests'].values() if q.get('retrieval_status')!='RESOLVED'],'laws':list(SEARCH_LAWS),'historical_definition_laws':{**{'HIST:'+k:v for k,v in hd.LAWS.items()},'HISTORICAL_DEFINITIONS':'All historical definitions (2023-12-31) only'},'budgets':{'queries_per_round':MAX_QUERIES,'queries_per_target_total':MAX_PER_TARGET}}
    def call(role,payload,validate):
        for attempt in range(a.validation_rounds+1):
            try:
                r.dump(folder/'status.json',{'status':'RUNNING','model_id':reg['model_id'],'phase':'LEGAL_GROUNDING','stage':role,'round':i+1,'validation_attempt':attempt+1,'target_count':len(eligible)})
                raw=runtime.call(role,payload,a,folder/f'{role}_{i:02d}_{attempt}',r.ROOT,r.dump,r.read,r.require,log_context={'model_id':reg['model_id'],'stage':role,'round':i+1,'round_type':'keyword_search','validation_attempt':attempt+1,'target_count':len(eligible)})
                return validate(raw)
            except (ValueError,TypeError,KeyError,AttributeError) as err:
                runtime.emit('VALIDATION_ERROR',run_id=getattr(a,'run_id',None),model_id=reg['model_id'],phase='LEGAL_GROUNDING',stage=role,role=role,round=i+1,validation_attempt=attempt+1,error=str(err)[:500])
                if attempt==a.validation_rounds:raise
                payload={**payload,'validation_feedback':str(err)}
    qs=call('keyword_query',payload,lambda obj:validate_queries(obj,eligible,previous))
    hits=[catalog.hits(q) for q in qs]
    runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=reg['model_id'],phase='LEGAL_GROUNDING',stage='keyword_retrieval',engine='python',round=i+1,query_count=len(qs),candidate_count=sum(map(len,hits)))
    selections=call('keyword_screen',{'model_id':reg['model_id'],'gaps':[gap_summary(k) for k in eligible],'queries':qs,'hits':hits,'max_selected_per_query':MAX_SELECTED},lambda obj:validate_selection(obj,qs,hits)) if any(hits) else []
    event={'round':i,'gap_keys':eligible,'queries':qs,'hits':hits,'selections':selections,'definition_fallbacks':[x for x in definition_fallbacks(reg) if x['target_key'] in eligible]}
    req,delta=materialize(event,catalog)
    return event,req,delta
