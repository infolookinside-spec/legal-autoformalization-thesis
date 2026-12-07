"""Bounded lexical discovery, not legal inference. Read-only SQLite per query.
The original reference scope remains unchanged. Keyword hits are only candidates;
chosen hits enter a private target-linked retrieval journal. Previously verified
records retain their original status; new RTF extracts remain unverified.
"""
import source_paths

import collections, functools, hashlib, json, re, sqlite3
from contextlib import closing
from pathlib import Path
import historical_definitions as hd
import active_definitions as ad
from search_laws import search

LAWS=('OP','Awb','Ow','Ob','Bbl','Bkl','Bal','Or')


TOP_K=10


MAX_QUERIES=12


MAX_PER_TARGET=3


MAX_SELECTED=3


MAX_TEXT=100000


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
        self.db=source_paths.keyword_index(Path(root))/'legal_search.sqlite'
        self.manifest=self.db.with_suffix('.manifest.json')
        self.fingerprint={'policy':POLICY,'index_sha256':sha(self.db),'manifest_sha256':sha(self.manifest),'raw_archive_sha256':sha(self.db.parent/'BWBR00.zip'),'top_k':TOP_K,'max_queries_per_round':MAX_QUERIES,'max_queries_per_target':MAX_PER_TARGET,'max_selected_per_query':MAX_SELECTED}
        manifest=json.loads(self.manifest.read_text());check(manifest['date']=='2024-01-01','Unexpected keyword reference date')
        historical=manifest.get('historical_sources',{})
        check(manifest.get('historical_definition_date')==hd.DATE and set(historical)==set(hd.LAWS),'Incomplete historical definition catalogue')
        for did,src in historical.items():
            path=source_paths.historical(Path(root))/src['file']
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
