"""RGSA v3: persistent reference-to-source mapping, corpus assembly and reviewed export."""

import collections, copy, re
from pathlib import Path
import compact_legal
import source_policy as scope362
from source_preparation import read, dump, sha, norm, require, xml_index, prepare, write_csv

ROOT=Path(__file__).resolve().parent


def alias_map(cat,external,sttr):
    out={k:f'L{i:04d}' for i,k in enumerate(sorted(cat),1)}
    out.update({k:f'E{i:05d}' for i,k in enumerate(sorted(external),1)})
    out.update({k:f'S{i:03d}' for i,k in enumerate(sorted(sttr),1)})
    require(len(set(out.values()))==len(out),'Alias collision');return out


def convert_refs(obj,aliases):
    """Translate only structured source identifiers, not prose, model IDs or rule IDs."""
    if isinstance(obj,list):return [convert_refs(x,aliases) for x in obj]
    if isinstance(obj,dict):
        result={}
        for k,v in obj.items():
            if k in ('source_id','covering_source_id') and isinstance(v,str):result[k]=aliases.get(v,v)
            elif k in ('source_ids','source_refs','historical_anchor_source_ids','retained_source_ids') and isinstance(v,list):result[k]=[aliases.get(x,x) if isinstance(x,str) else x for x in v]
            else:result[k]=convert_refs(v,aliases)
        return result
    return obj


def current_historical_status(v):
    # Acquisition history is immutable, but is not a current verification warning.
    if v.get('verification_status')=='VERIFIED':
        return 'TEXT_VERIFIED'  # alignment is a separate, possibly model-scoped field
    return v.get('historical_status')


def compact_sources(sources,aliases):
    """Lossless decomposition when a parent equals its ordered children + lead-in.
    Fall back to the original text if reconstruction is not exact after whitespace normalization.
    """
    content=compact_legal.compact_content(sources,aliases)
    out={}
    for sid,v in sources.items():
        a=aliases[sid];rec={'kind':v['kind'],'version':v.get('version'),'historical_status':current_historical_status(v),**content[a]}
        if v['kind']!='STTR':
            if v.get('heading') and not v.get('parent_ids'):rec['heading']=v['heading']
            if v.get('parent_ids'):
                pp=[aliases[x] for x in v['parent_ids'] if x in aliases]
                if pp:rec['parent_ids']=pp
            if v.get('article_id'):rec['article_id']=aliases.get(v['article_id'],v['article_id'])
            if v.get('document_id'):rec['document_id']=v['document_id']
            if v.get('article_number'):rec['article_number']=v['article_number']
            for k in ('definition_scope','definition_term','permitted_use','version_date','document_title'):
                if k in v and (k in ('definition_scope','definition_term') or v.get('permitted_use')=='DEFINITION_ONLY'):rec[k]=v[k]
            for k in ('verification_status','alignment_status','alignment_model_id','edition_group','edition_variant','span_start','span_end'):
                if k in v:rec[k]=v[k]
            tr=v.get('temporal_resolution',{})
            if tr.get('status') in ('HISTORICAL_REFERENCE_ALIGNED','HISTORICAL_DEPENDENCY_ALIGNED','HISTORICAL_REFERENCE_EDITION_UNRESOLVED'):
                rec['temporal_resolution']={'status':tr['status'],'scope_note':tr['scope_note'],'basis_description':tr.get('basis_description',''),'basis_source_ids':sorted({aliases[k] for ids in tr.get('model_reference_roots',{}).values() for k in ids if k in aliases})}
            if not v.get('parent_ids'):
                for k in ('historical_family',):
                    if k in v:rec[k]=v[k]
        parent=next((x for x in v.get('parent_ids',[]) if x in sources),None)
        if parent:
            p=sources[parent]
            for key in ('version','historical_status','document_id','article_number','verification_status','alignment_status','alignment_model_id','edition_group','edition_variant'):
                parent_value=current_historical_status(p) if key=='historical_status' else p.get(key)
                if key in rec and rec[key]==parent_value:rec.pop(key)
                elif key not in rec and parent_value is not None:rec[key]=None
            # Only nearest available parent needed; common article identity is inherited.
            rec['parent_ids']=[aliases[parent]]
            if v.get('article_id')==p.get('article_id'):rec.pop('article_id',None)
            if 'temporal_resolution' in rec and v.get('temporal_resolution')==p.get('temporal_resolution'):rec.pop('temporal_resolution')
            # Offsets are private proof/addressing metadata; aliases retain exact identity.
            rec.pop('span_start',None);rec.pop('span_end',None)
        if rec.get('article_id')==a:rec.pop('article_id')
        out[a]=rec
    return out


def retrieval_index(cat,external,aliases):
    local=[]
    for sid,v in cat.items():
        if v['kind'] not in ('Artikel','Begrip'):continue
        # All titles retained, with a short stable ID. Full text only on retrieval.
        local.append([aliases[sid],v.get('heading') or v['text'].split(':',1)[0][:120]])
    groups={}
    for sid,v in external.items():
        if v.get('parent_ids'):continue
        key=(v.get('document_id',v.get('origin')),v['version']);g=groups.setdefault(key,{'document_id':key[0],'version':key[1],'title':v.get('document_title',''),'abbreviation':v.get('document_abbreviation',''),'records':[]})
        label=v.get('article_number') or v.get('heading') or v['text'][:100]
        g['records'].append([aliases[sid],v['kind'],label])
    return local,list(groups.values())


def issue(section,description,ids=None):return {'section':section,'description':description,'ids':list(ids or [])}


_ORDINALS={'eerste':'1','tweede':'2','derde':'3','vierde':'4','vijfde':'5','zesde':'6','zevende':'7','achtste':'8','negende':'9','tiende':'10','first':'1','second':'2','third':'3','fourth':'4','fifth':'5','sixth':'6','seventh':'7','eighth':'8','ninth':'9','tenth':'10'}


def paragraph_selector(query,document=None):
    """Recognise explicit numbered paragraph queries, not legal interpretation."""
    q=query.strip().casefold()
    if document and q.startswith(document.casefold()+' '):q=q[len(document)+1:].lstrip()
    num=r'\d+(?:[.:]\d+)*[a-z]?';ordinal=r'(?:'+ '|'.join(_ORDINALS)+r'|\d+(?:e|de|ste|st|nd|rd|th)?)'
    head=r'(?:art(?:ikel|icle)?\.?\s*)?('+num+r')'
    for pat in (head+r'\s*\(\s*(\d+)\s*\)',head+r'\s*[, ]\s*(?:lid|leden|paragraphs?|subsections?)\s+('+ordinal+r'(?:\s*(?:,|en|and|&)\s*'+ordinal+r')*)',head+r'\s*[, ]\s*('+ordinal+r'(?:\s*(?:,|en|and|&)\s*'+ordinal+r')*)\s+(?:lid|leden|paragraphs?|subsections?)'):
        m=re.fullmatch(pat,q)
        if m:
            vals=[_ORDINALS.get(x,re.sub(r'(?:e|de|ste|st|nd|rd|th)$','',x)) for x in re.findall(ordinal,m[2])]
            return m[1],list(dict.fromkeys(vals))
    return None


def paragraph_records(root,allcat):
    out=collections.defaultdict(list)
    for k,v in allcat.items():
        if v.get('kind')!='Lid' or root not in v.get('parent_ids',[]) or v.get('parent_ids',[None])[0]!=root:continue
        m=re.match(r'\s*(\d+)[.)](?:\s|$)',v.get('text','')) or re.search(r'(?:/item-|__lid_|__para_)(\d+)(?:[-_]|$)',k)
        if m:out[m[1]].append(k)
    return dict(out)


def request_resolved(q):
    return q.get('retrieval_status')=='RESOLVED' and bool(q.get('retrieved_ids'))


def resolve_requests(reg,cat,external,sources,required_overrides=None,scope=None):
    """Resolve in the supplied scope only. The legacy overrides argument is ignored."""
    allcat={**cat,**external};added={};changed=[]
    for key,req in reg['requests'].items():
        if request_resolved(req):continue
        if req.get('request_type')=='KEYWORD_SEARCH':raise ValueError('Unmaterialized keyword request')
        if req.get('request_type')=='REFERENCE_LOOKUP':
            # The hashed, model-scoped policy is the sole authority for links.
            # Expand one adjacency set, never traverse neighbours recursively.
            graph=(scope or {}).get('reference_lookup_graph',{})
            anchors=req['source_ids'];direction=req['direction']
            require(anchors and set(anchors)<=set(graph) and direction in ('INCOMING','OUTGOING','BOTH'),'Invalid directional request or missing validated scope')
            directions=('incoming','outgoing') if direction=='BOTH' else (direction.lower(),)
            links=collections.defaultdict(list)
            for anchor in sorted(set(anchors)):
                require(anchor in allcat,'Directional anchor outside scoped catalogue')
                for d in directions:
                    for sid in sorted(set(graph[anchor][d])):
                        require(sid in allcat,'Directional graph target outside scoped catalogue')
                        require(d!='incoming' or scope362.doc(anchor,allcat)==scope362.doc(sid,allcat),'Cross-document incoming link prohibited')
                        links[sid].append({'source_id':anchor,'direction':d.upper()})
            hits=sorted(links)
            results=[];matched=set();retrieved=set()
            for sid in hits:
                sub={'requests':{'exact':{'source_ids':[sid],'document':'reference_graph','query':'Exact source record'}}}
                delta,_=resolve_requests(sub,cat,external,{**sources,**added})
                item=sub['requests']['exact'];results.append({'source_id':sid,'retrieval_status':item['retrieval_status'],'reference_links':links[sid]})
                if request_resolved(item):
                    matched.update(item['matched_ids']);retrieved.update(item['retrieved_ids']);added.update(delta)
            req.update(lookup_results=results,matched_ids=sorted(matched),retrieved_ids=sorted(retrieved),
                       retrieval_status='RESOLVED' if retrieved else 'NO_LINKS_IN_INDEX' if not hits else 'LINKS_NOT_RETRIEVED',
                       verification_status=('VERIFIED' if all(allcat[k].get('verification_status')=='VERIFIED' for k in retrieved) else 'UNVERIFIED' if any(allcat[k].get('verification_status')=='UNVERIFIED' for k in retrieved) else 'NOT_ASSESSED') if retrieved else 'NOT_ASSESSED')
            if retrieved:changed.append(key)
            continue
        ids=req['source_ids'][:];doc=req['document'];query=req['query'];selector=paragraph_selector(query,doc)
        def fail(status):
            req.update(retrieval_status=status,retrieved_ids=[],verification_status='NOT_ASSESSED');req.pop('matched_ids',None)
        if not ids:
            nums=[selector[0]] if selector else (re.findall(r'(?<![\w.])\d+(?:[.:]\d+)*[a-z]?(?![\w.])',query,re.I) if re.fullmatch(r'\s*(?:art(?:ikel|icle)?\.?\s*)?\d+(?:[.:]\d+)*[a-z]?\s*',query,re.I) else re.findall(r'(?<![\w.])\d+(?:[.:]\d+)+[a-z]?(?![\w.])',query,re.I))
            structural=re.fullmatch(r'\s*(bijlage|annex|hoofdstuk|chapter|paragraaf|section|tabel|table|§)\s*([\w.]+)\s*',query,re.I)
            if structural and doc!='local_omgevingsplan':
                kind={'annex':'bijlage','chapter':'hoofdstuk','section':'paragraaf','§':'paragraaf','table':'tabel'}.get(structural[1].casefold(),structural[1].casefold());number=structural[2].casefold()
                groups=[[k for k,v in external.items() if not v.get('parent_ids') and k.casefold().endswith(':'+kind+':'+number) and doc.casefold() in {str(v.get('document_id','')).casefold(),str(v.get('document_title','')).casefold(),str(v.get('document_abbreviation','')).casefold()}]]
            elif doc=='local_omgevingsplan':
                groups=[[k for k,v in cat.items() if v['kind']=='Artikel' and k.endswith('__art_'+n)] for n in nums]
            else:
                groups=[[k for k,v in external.items() if v.get('kind')=='Artikel' and n==v.get('article_number') and doc.casefold() in {str(v.get('document_id','')).casefold(),str(v.get('document_title','')).casefold(),str(v.get('document_abbreviation','')).casefold()}] for n in nums]
            if not groups or any(len(g)!=1 for g in groups):
                fail('NOT_IN_ALLOWED_SCOPE_OR_UNRESOLVED');continue
            ids=[g[0] for g in groups]
        if not ids or any(k not in allcat for k in ids):
            fail('NOT_IN_ALLOWED_SCOPE_OR_UNRESOLVED');continue
        if selector:
            number,paragraphs=selector;roots={allcat[k].get('article_id') or k for k in ids}
            if len(roots)!=1:
                fail('NOT_IN_ALLOWED_SCOPE_OR_UNRESOLVED');continue
            root=next(iter(roots));record=allcat.get(root,{})
            if not (record.get('article_number')==number or root.endswith('__art_'+number)):
                fail('NOT_IN_ALLOWED_SCOPE_OR_UNRESOLVED');continue
            parts=paragraph_records(root,allcat);req['available_fragments']=sorted(parts,key=int)
            if any(len(parts.get(n,[]))!=1 for n in paragraphs):
                # An unsegmented article cannot establish that a paragraph does not exist.
                fail('FRAGMENT_NOT_FOUND' if parts else 'FRAGMENT_UNRESOLVED');continue
            ids=[parts[n][0] for n in paragraphs]
        if any(len(allcat[k]['text'])>100000 for k in ids):
            fail('REQUIRES_SEGMENTATION');continue
        retrieved=set()
        for sid in ids:
            v=allcat[sid];root=v.get('article_id') or sid
            if root not in allcat:root=sid
            retrieved.update(k for k,w in allcat.items() if k==root or root in w.get('parent_ids',[]))
            retrieved.add(sid)
        for k in allcat:
            if k in retrieved and k not in sources:added[k]=allcat[k]
        req['matched_ids']=sorted(ids);req['retrieved_ids']=sorted(retrieved);req['retrieval_status']='RESOLVED';req['verification_status']='UNVERIFIED' if any(allcat[k].get('verification_status')=='UNVERIFIED' for k in retrieved) else ('VERIFIED' if all(allcat[k].get('verification_status')=='VERIFIED' for k in retrieved) else 'NOT_ASSESSED');changed.append(key)
    return added,changed


PUBLIC_SOURCE_FIELDS=("source_id","kind","text","article_id","article_number","document_id","parent_ids","version","span_start","span_end","official_url","structural_markup","definition_scope","definition_term","version_date","permitted_use")


def legal_projection(d,sources,pkg):
    """Literal public legal corpus, independent of semantic constructor."""
    mid=d['model_id']
    def source_record(s):
        v=sources[s]
        return {k:copy.deepcopy(v[k]) for k in PUBLIC_SOURCE_FIELDS if k in v and (k not in ('version_date','permitted_use') or v.get('permitted_use')=='DEFINITION_ONLY')}
    legal=[];admin_sources=[];scope_sources=[]
    for x in d['source_decisions']:
        sid=x['source_id'];v=sources[sid]
        decision=x.get('decision','COVERED_BY_PARENT' if x.get('covered_by') else 'INCLUDE')
        if decision=='INCLUDE':
            if v['kind']=='official_document':admin_sources.append(source_record(sid))
            elif v['kind']!='STTR':legal.append(source_record(sid))
        elif decision=='SCOPE_ONLY':scope_sources.append(source_record(sid))
    return {'model_id':mid,'provisions':legal,'contextual_provisions':scope_sources,'official_documents':admin_sources}


def legal_projection_check(corpus,pkg):
    problems=[]
    if set(corpus)!={'model_id','provisions','contextual_provisions','official_documents'} or corpus.get('model_id')!=pkg['model_id']:problems.append(issue('shared_projection','Wrong legal corpus envelope'))
    for key in ('provisions','contextual_provisions','official_documents'):
        for record in corpus.get(key,[]):
            if set(record)-set(PUBLIC_SOURCE_FIELDS) or not {'source_id','kind','text','version'}<=set(record):problems.append(issue('shared_projection','Invalid public source fields'))
            if any(not isinstance(v,str) for k,v in record.items() if k not in ('parent_ids','span_start','span_end','article_id','article_number','document_id') ) or ('parent_ids' in record and (not isinstance(record['parent_ids'],list) or not all(isinstance(x,str) for x in record['parent_ids']))):problems.append(issue('shared_projection','Invalid public source field types'))
    if any(x.get('kind')=='STTR'  for k in ('provisions','contextual_provisions','official_documents') for x in corpus[k]):problems.append(issue('shared_projection','Raw STTR in public corpus'))
    return problems


def contract_blockers(project):
    if project['interface_contract.json']['output']['external_contract']['status']=='NEEDS_EXTERNAL_CONTRACT':return [{'kind':'EXTERNAL_OUTPUT_CONTRACT_REQUIRED'}]
    return [{'kind':'INPUT_DOMAIN_REVIEW_REQUIRED','input':i['name']} for i in project['interface_contract.json']['inputs'] if i['domain']['extraction_status']=='REVIEW_REQUIRED']
