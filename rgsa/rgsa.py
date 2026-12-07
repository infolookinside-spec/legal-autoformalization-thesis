#!/usr/bin/env python3
"""RGSA v3: persistent reference-to-source mapping, corpus assembly and reviewed export."""
import argparse, collections, copy, csv, hashlib, json, os, re, sys, uuid, zipfile, fcntl
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import runtime
import compact_legal
import corpus_expansion
import source_verification
import mapping_refinement
import three_level_mapping
import reference_input_encoding as input_encoding
import reference_input_domain as input_domain
import reference_execution_semantics as execution_semantics
import reachability_projection
import modular_review
import source_policy_v362 as scope362
import keyword_resolution
import active_definitions
import contract_v32
import contract_v33
import contract_v34
import contract_v35
import contract_v351
import rgsa_legacy as legacy
from rgsa_legacy import read, dump, sha, norm, require, xml_index, prepare, write_csv
ROOT=Path(__file__).resolve().parent
STATUSES={'LEGAL_SUPPORTED','ADMIN_SUPPORTED','TECHNICAL_CONVENTION','REFERENCE_DERIVED','CONFLICTING','UNRESOLVED'}
ROLES={'SUBSTANTIVE_LEGAL','ADMINISTRATIVE','APPLICABILITY','TECHNICAL','AGGREGATION','MIXED','UNRESOLVED'}
SOURCE_ROLES={'IMPLEMENTED','SEMANTIC_DEPENDENCY','SCOPE_PRECONDITION','NOT_IMPLEMENTED','IRRELEVANT','UNRESOLVED'}
DECISIONS={'INCLUDE','SCOPE_ONLY','EXCLUDE','COVERED_BY_PARENT','UNRESOLVED'}
FIELDS=('administrative_requirements','scope_assumptions','gaps','historical_alignment','single_du_eligibility','single_du_rationale','request_assessments','output')
TEXT_TAGS={'vraagTekst','optieText','toelichting','langeToelichting','tekstVoorbehoud','bijlageType','bijlageTekst','omschrijving','titel','naam','tekst','waarde','waardeVraag','gegevensType','optieType','documenttypeGeneriek','inputType','context'}
REQ_TYPES={'official_sttr','official_document','reference_derived','technical_convention','legal_source'}

def leaf_fields(tree,path=''):
    """All literal text leaves, with an unambiguous indexed path; preserve raw spelling."""
    if not isinstance(tree,dict):return {}
    result={}
    tag=tree.get('tag','element'); here=path or '/'+tag
    if isinstance(tree.get('text'),str) and tree['text'].strip():result[here]=tree['text']
    counts=collections.Counter()
    for c in tree.get('children',[]):
        name=c.get('tag','element');counts[name]+=1
        result.update(leaf_fields(c,here+'/'+name+'['+str(counts[name])+']'))
    return result

def metadata_sources(pkg):
    out={}
    for i in pkg['interface_source_metadata']['inputs']:
        for r in i['rules']:
            sid='STTR:'+r['rule_id'];fields=leaf_fields(r.get('metadata',{}));
            # Keep full raw field tree on disk. Include public semantic fields only in the export text.
            public={p:t for p,t in fields.items() if re.sub(r'\[\d+\]$','',p.rsplit('/',1)[-1]) in TEXT_TAGS}
            # Include extracted fallback fields only if the raw leaf tree does not already contain them.
            for k in ('question','attachment_type','explanation','long_explanation','constant_raw','group_name','administrative_type','selection_type'):
                t=r.get(k)
                if isinstance(t,str) and t.strip() and t not in fields.values():fields['/extracted/'+k]=t;public['/extracted/'+k]=t
            for j,o in enumerate(r.get('options',[])):
                t=o.get('text')
                if isinstance(t,str) and t.strip() and t not in fields.values():fields[f'/extracted/options[{j+1}]']=t;public[f'/extracted/options[{j+1}]']=t
            # A constant may be represented by a leaf named differently in different STTR versions.
            if isinstance(r.get('constant_raw'),str) and r['constant_raw'] not in public.values():public['/extracted/constant_raw']=r['constant_raw']
            rec={'source_id':sid,'kind':'STTR','origin':pkg['provenance']['source_file'],'version':pkg['provenance']['source_sha256'],'historical_status':'REFERENCE_METADATA','text':'\n'.join(dict.fromkeys(fields.values())),'fields':fields,'public_fields':public,'metadata':r}
            if sid in out:require(out[sid]==rec,'Conflicting STTR metadata '+sid)
            out[sid]=rec
    return out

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

def compact_model(pkg,aliases,raw=None):
    meta=pkg['interface_source_metadata'];audit=pkg['audit_only'];r=audit['reference_model']
    inputs=[{'input_id':i['input_id'],'name':i['name'],'type_ref':i['type_ref'],'source_ids':[aliases['STTR:'+x['rule_id']] for x in i['rules']]} for i in meta['inputs']]
    # Only the explicit, identity-bound finite-grid sensitivity profile may cross
    # the benchmark boundary. No scenarios, output values, counts or grids.
    profiles=pkg.get('_reference_input_behavior',{})
    for i in inputs:
        i['domain']=input_domain.for_input(pkg,next(x for x in meta['inputs'] if x['name']==i['name']))['domain']
        if i['name'] in profiles:i['operational_semantics']=copy.deepcopy(profiles[i['name']])
        if i['name'] in pkg.get(input_encoding.ATTACHMENT,{}):i['input_encoding']=copy.deepcopy(pkg[input_encoding.ATTACHMENT][i['name']])
    # Test scenarios, auxiliary conditions and execution results are benchmark-only.
    view={'model_id':pkg['model_id'],'provenance':pkg['provenance'],'interface':{'inputs':inputs,'output':meta['output']},'reference_index':r['index']}
    if execution_semantics.ATTACHMENT in pkg:view['private_execution_semantics']=copy.deepcopy(pkg[execution_semantics.ATTACHMENT])
    if raw is not None:view['original_reference_xml']=raw.decode('utf-8-sig')
    return view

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

def expected(pkg):return {n['id']:[r['id'] for r in n['rules']] for n in pkg['audit_only']['reference_model']['index']['nodes']}

def new_registry(mid):return {'model_id':mid,'nodes':{},'rules':{},'requests':{},'assembly':{'source_decisions':{},'inputs':{},'fields':{}},'source_ids':[]}

def missing_targets(reg,exp):
    return {'node_ids':[n for n in exp if n not in reg['nodes']], 'rules':{n:[r for r in rs if r not in reg['rules'].get(n,{})] for n,rs in exp.items() if any(r not in reg['rules'].get(n,{}) for r in rs)}}

def target_empty(t):return not t['node_ids'] and not any(t['rules'].values())

def chunks(target,exp,maxrows):
    current={'node_ids':[],'rules':{}};weight=0
    for n in exp:
        rs=target['rules'].get(n,[]);header=n in target['node_ids'];
        if not header and not rs:continue
        # Preserve table order, split a very large table if necessary.
        groups=[rs[i:i+maxrows] for i in range(0,len(rs),maxrows)] or [[]]
        for j,g in enumerate(groups):
            w=max(1,len(g))
            if weight and weight+w>maxrows:yield current;current={'node_ids':[],'rules':{}};weight=0
            if header and j==0:current['node_ids'].append(n)
            if g:current['rules'].setdefault(n,[]).extend(g)
            weight+=w
    if weight:yield current

def field_quote(e,sources):
    sid=e['source_id'];require(sid in sources,'Unknown evidence source '+str(sid));src=sources[sid];field=e.get('field_path')
    if field is not None:
        require(src['kind']=='STTR' and field in src.get('fields',{}),'Unknown field path '+str(field));q=src['fields'][field]
    else:q=src['text']
    require(isinstance(q,str) and norm(q),'Empty evidence text '+sid);return q

def check_node(x):
    require(x.get('node_role') in ROLES and x.get('status') in STATUSES,'Invalid node role/status');require(isinstance(x.get('rationale'),str) and x['rationale'].strip(),'Missing node rationale');return {k:x[k] for k in ('node_id','node_role','status','rationale')}

def check_rule(x,sources):
    require(x.get('status') in STATUSES and isinstance(x.get('rationale'),str) and x['rationale'].strip(),'Invalid rule status/rationale');ev=x.get('evidence');require(isinstance(ev,list),'Missing evidence array');clean=[]
    for e in ev:
        q=field_quote(e,sources)
        # Legacy migration retains the original claimed quote only as verification, never as new evidence.
        if 'quote' in e:require(isinstance(e['quote'],str) and norm(e['quote']) in norm(q),'Unverified legacy quote '+e['source_id'])
        clean.append({'source_id':e['source_id'],**({'field_path':e['field_path']} if e.get('field_path') is not None else {})})
    if x['status']=='LEGAL_SUPPORTED':require(any(sources[e['source_id']]['kind'] not in ('STTR','official_document') for e in clean),'No legal source')
    if x['status']=='ADMIN_SUPPORTED':require(any(sources[e['source_id']]['kind'] in ('STTR','official_document') for e in clean),'No administrative source')
    return {'rule_id':x['rule_id'],'status':x['status'],'rationale':x['rationale'],'evidence':clean}

def register_requests(reg,requests,exp,aliases,*,legacy_classification=True):
    errors=[]
    if not isinstance(requests,list):return [issue('source_requests','Expected an array')]
    allrules={r for rr in exp.values() for r in rr}
    for req in requests:
        try:
            require(isinstance(req,dict) and all(isinstance(req.get(k),str) and req[k].strip() for k in ('document','query','reason')),'Invalid source request')
            sid=req.get('source_ids',[]);require(isinstance(sid,list) and all(isinstance(x,str) and x.strip() for x in sid),'Invalid requested source ID')
            ns=req.get('affected_node_ids',[]);rs=req.get('affected_rule_ids',[]);require(isinstance(ns,list) and isinstance(rs,list) and set(ns)<=set(exp) and set(rs)<=allrules,'Unknown affected IDs')
            record={k:req[k] for k in ('document','query','reason')};record.update(source_ids=sorted(set(sid)),affected_node_ids=sorted(set(ns)),affected_rule_ids=sorted(set(rs)))
            if legacy_classification:
                classification=req.get('classification','SEMANTIC_DEPENDENCY');require(classification in SOURCE_ROLES,'Invalid source request classification');record['classification']=classification
            # Exact source IDs identify retrieval targets, not natural-language paraphrases.
            # Keep all distinct questions/reasons; deduplication does not adjudicate them.
            key=runtime.digest({'source_ids':record['source_ids'],**({'paragraph_selector':paragraph_selector(record['query'],record['document'])} if paragraph_selector(record['query'],record['document']) else {})} if sid and not active_definitions.MARKER.search(record['query']) else {'document':norm(record['document']).casefold(),'query':norm(record['query']).casefold(),**({'source_ids':record['source_ids']} if sid else {})})[:16]
            record['request_variants']=[{k:copy.deepcopy(record[k]) for k in ('document','query','reason','affected_node_ids','affected_rule_ids')}]
            if key in reg['requests']:
                old=reg['requests'][key];record['request_variants']=list({runtime.digest(x):x for x in old.get('request_variants',[{k:old[k] for k in ('document','query','reason','affected_node_ids','affected_rule_ids')}])+record['request_variants']}.values());record['affected_node_ids']=sorted(set(old['affected_node_ids']+record['affected_node_ids']));record['affected_rule_ids']=sorted(set(old['affected_rule_ids']+record['affected_rule_ids']));record['retrieval_status']=old.get('retrieval_status','PENDING');record['retrieved_ids']=old.get('retrieved_ids',[]);record['verification_status']=old.get('verification_status','NOT_ASSESSED');record.update({k:old[k] for k in ('matched_ids','available_fragments') if k in old})
                if legacy_classification:record['classification']=old['classification'] if old['classification'] in ('IMPLEMENTED','SEMANTIC_DEPENDENCY') else classification
            else:record.update(retrieval_status='PENDING',retrieved_ids=[])
            reg['requests'][key]={'request_id':key,**record}
        except (ValueError,TypeError,KeyError) as e:errors.append(issue('source_requests',str(e)))
    return errors

def merge_mapping(reg,reply,target,exp,sources,aliases):
    """Apply individually valid requested updates; never delete a previously stored row.
    A targeted replacement that is omitted/invalid remains pending even if an old record exists.
    """
    pending=copy.deepcopy(target);errors=[];ok_nodes=set();ok_rows=collections.defaultdict(set)
    if not isinstance(reply,dict) or reply.get('model_id')!=reg['model_id'] or not isinstance(reply.get('node_mappings'),list):return pending,[issue('mapping','Invalid model_id or node_mappings array')]
    counts=collections.Counter(x.get('node_id') for x in reply['node_mappings'] if isinstance(x,dict))
    for m in reply['node_mappings']:
        if not isinstance(m,dict):errors.append(issue('mapping','Invalid node record'));continue
        nid=m.get('node_id')
        if nid not in exp or counts[nid]!=1 or (nid not in target['node_ids'] and nid not in target['rules']):errors.append(issue('mapping','Unknown, duplicate or unrequested node',[nid]));continue
        if nid in target['node_ids']:
            try:reg['nodes'][nid]=check_node(m);ok_nodes.add(nid)
            except (ValueError,TypeError,KeyError) as e:errors.append(issue('nodes',str(e),[nid]))
        rules=m.get('rule_mappings',[])
        if not isinstance(rules,list):errors.append(issue('rules','Expected rule_mappings array',[nid]));continue
        counts_r=collections.Counter(x.get('rule_id') for x in rules if isinstance(x,dict))
        for r in rules:
            if not isinstance(r,dict):errors.append(issue('rules','Invalid rule object',[nid]));continue
            rid=r.get('rule_id')
            if rid not in target['rules'].get(nid,[]) or counts_r[rid]!=1:errors.append(issue('rules','Unknown, duplicate or unrequested row',[nid,rid]));continue
            try:reg['rules'].setdefault(nid,{})[rid]=check_rule(r,sources);ok_rows[nid].add(rid)
            except (ValueError,TypeError,KeyError) as e:errors.append(issue('rules',str(e),[nid,rid]))
    pending['node_ids']=[x for x in target['node_ids'] if x not in ok_nodes]
    pending['rules']={n:[r for r in rs if r not in ok_rows[n]] for n,rs in target['rules'].items() if any(r not in ok_rows[n] for r in rs)}
    errors+=register_requests(reg,reply.get('source_requests',[]),exp,aliases);resolve_loaded_requests(reg,sources)
    if not target_empty(pending):errors.append({'section':'mapping','description':'Incomplete targeted coverage','missing':pending})
    return pending,errors

def mapping_list(reg,exp,quotes=None):
    out=[]
    for n,rs in exp.items():
        if n not in reg['nodes']:continue
        m=copy.deepcopy(reg['nodes'][n]);m['rule_mappings']=[]
        for r in rs:
            if r not in reg['rules'].get(n,{}):continue
            record=copy.deepcopy(reg['rules'][n][r]);
            if quotes is not None:
                for e in record['evidence']:e['quote']=field_quote(e,quotes)
            m['rule_mappings'].append(record)
        out.append(m)
    return out

# Retrieval is independent of functional necessity. Missing requests are operational logs only.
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

def resolved_requests(reg):
    return {key:q for key,q in reg['requests'].items() if request_resolved(q)}

def retrieval_log(reg):
    """Private log, with no materiality decision for a source not supplied."""
    return [{**q,'participated_in_processing':request_resolved(q), 'processing_status':'RETURNED_FOR_ASSESSMENT' if request_resolved(q) else 'NOT_PROCESSED'} for q in reg['requests'].values()]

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

def resolve_loaded_requests(reg,sources):
    for q in reg['requests'].values():
        if request_resolved(q):continue
        ids=q.get('source_ids',[])
        # A root alias is not evidence that the explicitly requested paragraph exists.
        if paragraph_selector(q.get('query',''),q.get('document')) or not ids or not all(k in sources for k in ids):continue
        roots={sources[k].get('article_id') or k for k in ids}
        retrieved={k for k,v in sources.items() if k in roots or roots.intersection(v.get('parent_ids',[]))}|set(ids)
        q.update(retrieval_status='RESOLVED',matched_ids=sorted(ids),retrieved_ids=sorted(retrieved),verification_status=('VERIFIED' if all(sources[k].get('verification_status')=='VERIFIED' for k in retrieved) else 'UNVERIFIED' if any(sources[k].get('verification_status')=='UNVERIFIED' for k in retrieved) else 'NOT_ASSESSED'))


def affected_targets(reg,keys,exp):
    return union_mapping(*(mapping_refinement.targets_for_request(v,reg,exp) for k in keys for v in mapping_refinement.request_variants(reg['requests'][k])))


def merge_mapping_patch(reg,reply,target,exp,sources,visible_sources,aliases):
    """Transactional local patch: evidence must have been supplied, and no unrelated
    records or retrieval targets may be edited. Invalid patches leave the registry intact.
    """
    try:
        require(isinstance(reply,dict) and isinstance(reply.get('node_mappings'),list),'Invalid mapping patch')
        allowed_nodes=set(target['node_ids'])|set(target['rules']);allowed_rules={r for rr in target['rules'].values() for r in rr}
        for m in reply['node_mappings']:
            require(isinstance(m,dict) and m.get('node_id') in allowed_nodes,'Patch attempts to edit unrequested node')
            nid=m['node_id']
            if nid not in target['node_ids']:
                require(not any(k in m for k in ('node_role','status','rationale')),'Patch attempts to edit read-only node header')
            for r in m.get('rule_mappings',[]):
                require(r.get('rule_id') in target['rules'].get(nid,[]),'Patch attempts to edit unrequested row')
                check_rule(r,visible_sources)
        requests=reply.get('source_requests',[]);require(isinstance(requests,list),'Invalid patch source requests')
        for q in requests:
            ns=set(q.get('affected_node_ids',[]));rs=set(q.get('affected_rule_ids',[]))
            require(bool(ns or rs) and ns<=allowed_nodes and rs<=allowed_rules,'Patch request lacks target or names read-only records')
            require(all(n in target['node_ids'] or rs.intersection(target['rules'].get(n,[])) for n in ns),'Patch request would broaden a read-only node anchor')
        trial=copy.deepcopy(reg);pending,errors=merge_mapping(trial,reply,target,exp,sources,aliases)
        if errors or not target_empty(pending):return copy.deepcopy(target),errors or [issue('mapping','Incomplete patch')]
        reg.clear();reg.update(trial);return pending,[]
    except (ValueError,TypeError,KeyError,AttributeError) as e:
        return copy.deepcopy(target),[issue('mapping',str(e))]


def check_source_decision(x,sources):
    sid=x['source_id'];require(sid in sources,'Unknown source decision '+str(sid));role=x.get('role');decision=x.get('decision');require(role in SOURCE_ROLES and decision in DECISIONS,'Invalid source classification');require(isinstance(x.get('rationale'),str) and x['rationale'].strip(),'Missing source rationale');cover=x.get('covering_source_id')
    allowed={'IMPLEMENTED':{'INCLUDE','COVERED_BY_PARENT'},'SEMANTIC_DEPENDENCY':{'INCLUDE','COVERED_BY_PARENT'},'SCOPE_PRECONDITION':{'SCOPE_ONLY','COVERED_BY_PARENT'},'NOT_IMPLEMENTED':{'EXCLUDE'},'IRRELEVANT':{'EXCLUDE'},'UNRESOLVED':{'UNRESOLVED'}}
    require(decision in allowed[role],'Decision inconsistent with source role')
    if decision=='COVERED_BY_PARENT':require(cover in sources[sid].get('parent_ids',[]) and cover in sources and sources[cover]['kind']!='lead_in','Invalid covering source')
    else:require(cover is None,'Unexpected covering_source_id')
    return {'source_id':sid,'role':role,'decision':decision,'rationale':x['rationale'],'covering_source_id':cover}

def check_input(x,pkg,sources):
    orig={i['name']:i for i in pkg['interface_source_metadata']['inputs']};name=x['name'];require(name in orig and x.get('type_ref')==orig[name]['type_ref'],'I/O name/type mismatch')
    require(isinstance(x.get('definition'),str) and x['definition'].strip(),'Missing input definition');require(isinstance(x.get('null_meaning'),str) and x['null_meaning'].strip(),'Missing null meaning');require(isinstance(x.get('source_refs'),list) and all(s in sources for s in x['source_refs']),'Unknown I/O source')
    domain=x.get('domain');require(isinstance(domain,dict) and isinstance(domain.get('kind'),str) and domain['kind'].strip() and set(domain)<={'kind','values','nullable','fixed_value','unit','constraints','representation','notes'},'Invalid domain schema');require(domain.get('values') is None or isinstance(domain['values'],list),'Invalid values');require(domain.get('nullable') is None or type(domain['nullable']) is bool,'Invalid nullable flag')
    # This preliminary semantic assessment must not depend on sampled test values.
    require('__GRAUS_OTHER__' not in runtime.canonical(domain),'Synthetic test marker in semantic domain')
    return {k:x[k] for k in ('name','type_ref','definition','domain','null_meaning','source_refs')}

def check_output(x,pkg):
    require(isinstance(x,dict) and all(x.get(k)==v for k,v in pkg['interface_source_metadata']['output'].items()),'Output mismatch');require(isinstance(x.get('definition'),str) and x['definition'].strip(),'Missing output definition')
    return {k:x[k] for k in ('name','type_ref','output_shape','definition')}

def check_statement(x,sources):
    require(isinstance(x,dict) and x.get('source_type') in REQ_TYPES and isinstance(x.get('text'),str) and x['text'].strip() and isinstance(x.get('source_refs'),list) and all(s in sources for s in x['source_refs']),'Invalid administrative/scope statement')
    t=x['source_type'];refs=x['source_refs']
    if t not in ('reference_derived','technical_convention'):require(bool(refs),'Missing source provenance')
    if t=='official_sttr':require(any(sources[s]['kind']=='STTR' for s in refs),'Missing STTR provenance')
    if t=='official_document':require(any(sources[s]['kind']=='official_document' for s in refs),'Missing document provenance')
    if t=='legal_source':require(any(sources[s]['kind'] not in ('STTR','official_document') for s in refs),'Missing legal provenance')
    return {'text':x['text'],'source_type':t,'source_refs':list(dict.fromkeys(refs))}

def check_field(k,v,pkg,sources,reg):
    exp=expected(pkg);allrules={r for rr in exp.values() for r in rr}
    if k in ('administrative_requirements','scope_assumptions'):
        require(isinstance(v,list),'Expected statement list');return [check_statement(x,sources) for x in v]
    if k=='output':return check_output(v,pkg)
    if k=='gaps':
        require(isinstance(v,list),'Expected gaps list');out=[]
        for g in v:
            require(isinstance(g,dict) and isinstance(g.get('description'),str) and g['description'].strip() and g.get('materiality') in ('BLOCKING','NON_BLOCKING_OUTSIDE_SCOPE','NON_BLOCKING_DOCUMENTATION'),'Invalid gap')
            require(isinstance(g.get('reason'),str) and g['reason'].strip(),'Missing materiality rationale')
            ns=g.get('affected_node_ids',[]);rs=g.get('affected_rule_ids',[]);ss=g.get('source_ids',[]);require(isinstance(ns,list) and isinstance(rs,list) and isinstance(ss,list) and set(ns)<=set(exp) and set(rs)<=allrules and set(ss)<=set(sources),'Unknown gap IDs')
            out.append({'description':g['description'],'materiality':g['materiality'],'reason':g['reason'],'affected_node_ids':ns,'affected_rule_ids':rs,'source_ids':ss})
        return out
    if k=='request_assessments':
        require(isinstance(v,list),'Expected request assessments');out=[];seen=set()
        for x in v:
            q=x.get('request_id');require(q in reg['requests'],'Unknown request assessment');
            if not request_resolved(reg['requests'][q]):continue
            require(q not in seen and type(x.get('required')) is bool and isinstance(x.get('reason'),str) and x['reason'].strip(),'Invalid request assessment');seen.add(q);out.append({j:x[j] for j in ('request_id','required','reason')})
        return out
    if k=='historical_alignment':require(v in ('ALIGNED_WITH_REFERENCE_SNAPSHOT','ALIGNED_BY_NORMATIVE_EQUIVALENCE','PARTIAL','UNRESOLVED'),'Invalid historical alignment');return v
    if k=='single_du_eligibility':require(v in ('ELIGIBLE','INELIGIBLE','UNRESOLVED'),'Invalid eligibility');return v
    if k=='single_du_rationale':require(isinstance(v,str) and v.strip(),'Missing eligibility rationale');return v
    raise ValueError('Unknown assembly field '+k)

def assembly_missing(reg,pkg,sources):
    a=reg['assembly'];fields=[k for k in FIELDS if k not in a['fields']]
    if set(resolved_requests(reg))-set(current_assessments(reg)) and 'request_assessments' not in fields:fields.append('request_assessments')
    return {'source_ids':[s for s in sources if s not in a['source_decisions']], 'input_names':[i['name'] for i in pkg['interface_source_metadata']['inputs'] if i['name'] not in a['inputs']], 'fields':fields}

def assembly_empty(t):return not any(t.values())

def union_assembly(*targets):return {k:list(dict.fromkeys(x for t in targets for x in t.get(k,[]))) for k in ('source_ids','input_names','fields')}

def union_mapping(*targets):
    nodes=list(dict.fromkeys(x for t in targets for x in t.get('node_ids',[])));rows={}
    for t in targets:
        for n,rs in t.get('rules',{}).items():rows[n]=list(dict.fromkeys(rows.get(n,[])+rs))
    return {'node_ids':nodes,'rules':rows}

def merge_assembly(reg,reply,target,pkg,sources,aliases):
    pending=copy.deepcopy(target);errors=[];a=reg['assembly']
    if not isinstance(reply,dict) or reply.get('model_id')!=reg['model_id']:return pending,[issue('assembly','Wrong model_id')]
    # Source requests are append-only and evaluated separately from assembly repair budgets.
    prior_request_ids=set(resolved_requests(reg));errors+=register_requests(reg,reply.get('source_requests',[]),expected(pkg),aliases);resolve_loaded_requests(reg,sources)
    for field,key,idkey,checker in [('source_decisions','source_ids','source_id',lambda x:check_source_decision(x,sources)),('inputs','input_names','name',lambda x:check_input(x,pkg,sources))]:
        io=reply.get('io_specification',{});data=reply.get(field,[]) if field=='source_decisions' else (io.get('inputs',[]) if isinstance(io,dict) else None)
        if not isinstance(data,list):errors.append(issue(field,'Expected list'));continue
        counts=collections.Counter(x.get(idkey) for x in data if isinstance(x,dict))
        for x in data:
            if not isinstance(x,dict):errors.append(issue(field,'Malformed record'));continue
            sid=x.get(idkey)
            if sid not in target[key] or counts[sid]!=1:errors.append(issue(field,'Duplicate or unrequested record',[sid]));continue
            try:a[field][sid]=checker(x);pending[key].remove(sid)
            except (ValueError,TypeError,KeyError) as e:errors.append(issue(field,str(e),[sid]))
    for k in FIELDS:
        provided=k in reply if k!='output' else isinstance(reply.get('io_specification'),dict) and 'output' in reply['io_specification']
        if not provided:continue
        if k not in target['fields']:errors.append(issue(k,'Unrequested field update'));continue
        try:
            v=reply[k] if k!='output' else reply['io_specification']['output'];checked=check_field(k,v,pkg,sources,reg)
            if k=='request_assessments':require(prior_request_ids<={x['request_id'] for x in checked},'Missing explicit assessment for known source requests')
            a['fields'][k]=checked;pending['fields'].remove(k)
        except (ValueError,TypeError,KeyError) as e:errors.append(issue(k,str(e)))
    if not assembly_empty(pending):errors.append({'section':'assembly','description':'Incomplete targeted assembly','missing':pending})
    return pending,errors

def current_assessments(reg):
    by_id={x['request_id']:x for x in reg['assembly']['fields'].get('request_assessments',[])};out={}
    for key,q in resolved_requests(reg).items():
        # Only explicit post-retrieval assessments count; classification is a search hint.
        if key in by_id:out[key]=by_id[key]
    return out

def candidate(reg,pkg,sources,hydrate=False):
    resolve_loaded_requests(reg,sources)
    a=reg['assembly'];fields=copy.deepcopy(a['fields']);o=fields.pop('output',None)
    assessments=current_assessments(reg);fields['request_assessments']=list(assessments.values())
    return {'model_id':reg['model_id'],'node_mappings':mapping_list(reg,expected(pkg),sources if hydrate else None),'source_decisions':[a['source_decisions'][s] for s in sources if s in a['source_decisions']], 'io_specification':{'inputs':[a['inputs'][i['name']] for i in pkg['interface_source_metadata']['inputs'] if i['name'] in a['inputs']],'output':o},'source_requests':[{**v,**({'assessment':assessments[k]} if k in assessments else {})} for k,v in resolved_requests(reg).items()],**fields}

def validate_candidate(d,pkg,sources,reg):
    errors=[];exp=expected(pkg);m=missing_targets(reg,exp);a=assembly_missing(reg,pkg,sources)
    if not target_empty(m):errors.append({'section':'mapping','description':'Missing node/rule IDs','missing':m})
    if not assembly_empty(a):errors.append({'section':'assembly','description':'Missing assembly records','missing':a})
    if errors:return errors
    dec={x['source_id']:x for x in d['source_decisions']};retained={s for s,x in dec.items() if x['decision'] in ('INCLUDE','SCOPE_ONLY','COVERED_BY_PARENT')};included={s for s,x in dec.items() if x['decision']=='INCLUDE'};scope={s for s,x in dec.items() if x['decision']=='SCOPE_ONLY'}
    for sid,x in dec.items():
        selected_anc=[p for p in sources[sid].get('parent_ids',[]) if p in included|scope and sources[p]['kind']!='lead_in']
        if x['decision']=='COVERED_BY_PARENT':
            cover=x['covering_source_id'];valid=cover in selected_anc and ((cover in included and x['role'] in ('IMPLEMENTED','SEMANTIC_DEPENDENCY')) or (cover in scope and x['role']=='SCOPE_PRECONDITION'))
            if not valid:errors.append(issue('source_decisions','Covering ancestor not selected or role incompatible',[sid,cover]))
        elif selected_anc:
            errors.append(issue('source_decisions','Selected parent would duplicate or silently include a differently classified child',[sid,*selected_anc]))
        if x['decision']=='SCOPE_ONLY' and sources[sid]['kind']=='STTR':errors.append(issue('source_decisions','Use scope statements for STTR, not scope-only source selection',[sid]))
    def effective(s):return dec[s]['covering_source_id'] if dec[s]['decision']=='COVERED_BY_PARENT' else s
    for n in d['node_mappings']:
        for r in n['rule_mappings']:
            if r['status'] in ('LEGAL_SUPPORTED','ADMIN_SUPPORTED'):
                kind_ok=lambda sid:(sources[sid]['kind'] not in ('STTR','official_document')) if r['status']=='LEGAL_SUPPORTED' else (sources[sid]['kind'] in ('STTR','official_document'))
                ev=[e['source_id'] for e in r['evidence'] if kind_ok(e['source_id'])]
                if not any(s in retained and effective(s) in included for s in ev):errors.append({'section':'mapping_sources','description':'Supported row has no retained functional evidence of appropriate kind','ids':ev,'node_ids':[n['node_id']],'rule_ids':[r['rule_id']]})
    for section,items,allow_scope in [('inputs',d['io_specification']['inputs'],False),('administrative_requirements',d['administrative_requirements'],False),('scope_assumptions',d['scope_assumptions'],True)]:
        for x in items:
            invalid=[s for s in x['source_refs'] if s not in retained or (not allow_scope and effective(s) not in included)]
            if invalid:errors.append({'section':section,'description':'Statement or I/O refers to excluded/scope-only source','ids':invalid,'input_names':[x['name']] if 'name' in x else []})
    gaps=d['gaps'];gapnodes={n for g in gaps for n in g['affected_node_ids']};gaprules={r for g in gaps for r in g['affected_rule_ids']};gapsources={s for g in gaps for s in g['source_ids']}
    for q in d.get('source_requests',[]):
        if request_resolved(q) and q.get('assessment',{}).get('required') is False:
            for g in gaps:
                if g['materiality']=='BLOCKING' and set(q.get('source_ids',[])) & set(g['source_ids']) and set(q.get('affected_rule_ids',[])) & set(g['affected_rule_ids']):
                    errors.append(issue('request_assessments','Blocking gap and optional request share exact source and rule IDs',list(set(q['source_ids']) & set(g['source_ids']))))
    for n in d['node_mappings']:
        if n['status'] in ('UNRESOLVED','CONFLICTING') and n['node_id'] not in gapnodes:errors.append(issue('gaps','Unresolved/conflicting node missing explicit gap',[n['node_id']]))
        for r in n['rule_mappings']:
            if r['status'] in ('UNRESOLVED','CONFLICTING') and r['rule_id'] not in gaprules:errors.append(issue('gaps','Unresolved/conflicting row missing explicit gap',[r['rule_id']]))
    for sid,x in dec.items():
        if x['decision']=='UNRESOLVED' and sid not in gapsources:errors.append(issue('gaps','Unresolved source selection missing explicit gap',[sid]))
    # Structural screening of the shared generated prose. The reviewer must also inspect semantics.
    prose=[x['definition']+' '+x['null_meaning']+' '+runtime.canonical(x['domain']) for x in d['io_specification']['inputs']]+[d['io_specification']['output']['definition']]+[x['text'] for x in d['administrative_requirements']+d['scope_assumptions']]
    allids=set(exp)|{r for rr in exp.values() for r in rr};generated='\n'.join(prose)
    if any(i in generated for i in allids):errors.append(issue('shared_projection','Internal node/rule ID in generated prose'))
    if re.search(r'\b(?:not|contains)\s*\(\s*(?:null|[\"\'])|__GRAUS_OTHER__|<decisionTable\b|<inputEntry\b',generated,re.I):errors.append(issue('shared_projection','Executable syntax or synthetic test marker in generated prose'))
    if reg.get('source_scope_sha256'):errors+=scope362.normative_completeness(d,sources)
    return errors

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

def projection(d,sources,pkg):
    """Legacy v3.4 projection for historical replay and regression."""
    return {'legal_corpus.json':legal_projection(d,sources,pkg),'interface_contract.json':contract_v34.interface(pkg,d)}

def projection_check(project,pkg):
    problems=[]
    if set(project)!={'legal_corpus.json','interface_contract.json'}:return [issue('shared_projection','Wrong projection artifact set')]
    ios=project['interface_contract.json']; raw=pkg['interface_source_metadata']
    if not isinstance(ios,dict):return [issue('shared_projection','Invalid interface contract')]
    if set(ios)!={'model_id','inputs','output','policy'} or ios.get('model_id')!=pkg['model_id'] or ios.get('output')!={**raw['output'],'external_contract':contract_v33.output_contract(pkg)} or ios.get('policy')!=contract_v34.POLICY:problems.append(issue('shared_projection','External contract differs from deterministic policy'))
    inputs=ios.get('inputs',[])
    if not isinstance(inputs,list):return problems+[issue('shared_projection','Invalid input list')]
    if len(inputs)!=len(raw['inputs']):problems.append(issue('shared_projection','Wrong input count'))
    required={'name','type_ref','definition','domain','semantic_constraints','value_definitions'}
    identifiers={x for x in set(expected(pkg))|{rid for rr in expected(pkg).values() for rid in rr} if len(x)>5}
    for i,ri in zip(inputs,raw['inputs']):
        if not isinstance(i,dict) or set(i)!=required:
            problems.append(issue('shared_projection','Wrong input fields'));continue
        domain=contract_v33.analyze(pkg,ri)[0]
        if i['name']!=ri['name'] or i['type_ref']!=ri['type_ref'] or i['domain']!=domain:
            problems.append(issue('shared_projection','Wrong input contract'));continue
        if not isinstance(i['definition'],str) or not i['definition'].strip():
            problems.append(issue('shared_projection','Missing definition'));continue
        base={k:i[k] for k in ('name','type_ref','definition','domain')}; expected_semantics,_=contract_v34.semantics(pkg,ri,base)
        if i!=expected_semantics:
            problems.append(issue('shared_projection','Source semantics or category grouping changed'));continue
        texts=[i['definition'],*i['semantic_constraints']]
        for g in i['value_definitions']:
            texts.append(g['definition'])
            for example in g['documented_examples']:texts.extend(example['explanations'])
        if any(re.search(r'__GRAUS_OTHER__|<decisionTable|<inputEntry|\bcontains\s*\(|\bnot\s*\(',t,re.I) for t in texts):problems.append(issue('shared_projection','Executable or benchmark detail in semantic content'))
        if any(x in t for t in texts for x in identifiers):problems.append(issue('shared_projection','Internal identifier in semantic content'))
    problems+=legal_projection_check(project['legal_corpus.json'],pkg)
    return problems

def legal_projection_check(corpus,pkg):
    problems=[]
    if set(corpus)!={'model_id','provisions','contextual_provisions','official_documents'} or corpus.get('model_id')!=pkg['model_id']:problems.append(issue('shared_projection','Wrong legal corpus envelope'))
    for key in ('provisions','contextual_provisions','official_documents'):
        for record in corpus.get(key,[]):
            if set(record)-set(PUBLIC_SOURCE_FIELDS) or not {'source_id','kind','text','version'}<=set(record):problems.append(issue('shared_projection','Invalid public source fields'))
            if any(not isinstance(v,str) for k,v in record.items() if k not in ('parent_ids','span_start','span_end','article_id','article_number','document_id') ) or ('parent_ids' in record and (not isinstance(record['parent_ids'],list) or not all(isinstance(x,str) for x in record['parent_ids']))):problems.append(issue('shared_projection','Invalid public source field types'))
    if any(x.get('kind')=='STTR'  for k in ('provisions','contextual_provisions','official_documents') for x in corpus[k]):problems.append(issue('shared_projection','Raw STTR in public corpus'))
    return problems

def blockers(d,review,sources=None,model_id=None):
    out=[]
    for i in d.get('io_specification',{}).get('inputs',[]):
        if not i.get('source_refs'):out.append({'kind':'INPUT_DEFINITION_SOURCE_REQUIRED','input':i['name']})
    for g in d.get('gaps',[]):
        if g['materiality']=='BLOCKING':out.append({'kind':'MATERIAL_GAP','description':g['description']})
    for q in d.get('source_requests',[]):
        if not request_resolved(q):continue
        if q.get('assessment',{}).get('required') and q.get('verification_status')=='UNVERIFIED':
            selected_ids={x['source_id'] for x in d.get('source_decisions',[]) if x['decision'] in ('INCLUDE','SCOPE_ONLY')}
            relevant=selected_ids & set(q.get('retrieved_ids',[]))
            if not sources or not relevant or any(sources[k].get('verification_status')!='VERIFIED' for k in relevant):out.append({'kind':'REQUIRED_SOURCE_UNVERIFIED','request_id':q['request_id'],'document':q['document'],'query':q['query']})
    if d.get('single_du_eligibility')!='ELIGIBLE':out.append({'kind':'ELIGIBILITY','status':d.get('single_du_eligibility')})
    if d.get('historical_alignment') not in ('ALIGNED_WITH_REFERENCE_SNAPSHOT','ALIGNED_BY_NORMATIVE_EQUIVALENCE'):out.append({'kind':'HISTORICAL_ALIGNMENT','status':d.get('historical_alignment')})
    if sources is not None:
        selected=[sources[x['source_id']] for x in d.get('source_decisions',[]) if x['decision'] in ('INCLUDE','SCOPE_ONLY')]
        # Do not silently combine distinct editions of the same renumbered Bbl provision.
        variants=collections.defaultdict(set)
        for v in selected:
            if v.get('historical_family'):variants[v['historical_family']].add(v['historical_variant'])
            if v.get('edition_group'):variants[v['edition_group']].add(v['edition_variant'])
        for family,ids in variants.items():
            if len(ids)>1:out.append({'kind':'HISTORICAL_VARIANT_OVERLAP','family':family,'source_ids':sorted(ids)})
        if d.get('historical_alignment')=='ALIGNED_BY_NORMATIVE_EQUIVALENCE' and not any(v.get('alignment_status')=='ALIGNED_BY_NORMATIVE_EQUIVALENCE' for v in selected):out.append({'kind':'EQUIVALENCE_EVIDENCE_REQUIRED'})
        for x in d.get('source_decisions',[]):
            v=sources[x['source_id']]
            if x['decision'] in ('INCLUDE','SCOPE_ONLY') and v.get('alignment_status')=='ALIGNED_BY_NORMATIVE_EQUIVALENCE' and v.get('alignment_model_id')!=model_id:out.append({'kind':'EQUIVALENCE_SCOPE_MISMATCH','source_id':x['source_id']})
            if x['decision'] in ('INCLUDE','SCOPE_ONLY') and v.get('verification_status')=='UNVERIFIED':out.append({'kind':'SOURCE_VERIFICATION_REQUIRED','source_id':x['source_id']})
            if x['decision'] in ('INCLUDE','SCOPE_ONLY') and v.get('alignment_status')=='UNVERIFIED':out.append({'kind':'SOURCE_ALIGNMENT_REQUIRED','source_id':x['source_id']})
            if x['decision'] in ('INCLUDE','SCOPE_ONLY') and re.fullmatch(r'(?is)(?:Bijlage [^\n]+\s*)?\[?Vervallen\]?\.?',v.get('text','').strip()):out.append({'kind':'REPEAL_MARKER_NOT_NORM','source_id':x['source_id']})
    if not review or review.get('verdict')!='PASS' or review.get('issues'):out.append({'kind':'REVIEW','status':review.get('verdict') if review else None})
    return out

def contract_blockers(project):
    if project['interface_contract.json']['output']['external_contract']['status']=='NEEDS_EXTERNAL_CONTRACT':return [{'kind':'EXTERNAL_OUTPUT_CONTRACT_REQUIRED'}]
    return [{'kind':'INPUT_DOMAIN_REVIEW_REQUIRED','input':i['name']} for i in project['interface_contract.json']['inputs'] if i['domain']['extraction_status']=='REVIEW_REQUIRED']

def validate_review(r,pkg,sources):
    require(isinstance(r,dict) and r.get('verdict') in ('PASS','REVISE','BLOCK') and isinstance(r.get('issues'),list) and isinstance(r.get('summary'),str),'Malformed review')
    require((r['verdict']=='PASS')== (not r['issues']),'PASS must have no issues; REVISE/BLOCK must identify issues')
    exp=expected(pkg);rules={x for rr in exp.values() for x in rr};inputs={i['name'] for i in pkg['interface_source_metadata']['inputs']}
    for i in r['issues']:
        require(isinstance(i,dict) and isinstance(i.get('description'),str) and i['description'].strip() and isinstance(i.get('suggested_action'),str) and i['suggested_action'].strip(),'Malformed review issue')
        for k,allowed in [('node_ids',set(exp)),('rule_ids',rules),('source_ids',set(sources)),('input_names',inputs),('assembly_fields',set(FIELDS))]:require(isinstance(i.get(k,[]),list) and set(i.get(k,[]))<=allowed,'Unknown review target '+k)
        require(any(i.get(k) for k in ('node_ids','rule_ids','source_ids','input_names','assembly_fields')),'Reviewer issue has no repair target')
    return r

def source_neighborhood(ids,sources):
    base={s for s in ids if s in sources};parents={p for s in base for p in sources[s].get('parent_ids',[]) if p in sources};roots=base|parents
    return [s for s in sources if s in roots or any(p in roots for p in sources[s].get('parent_ids',[]))]

def validation_targets(errors,pkg,sources):
    t={'source_ids':[],'input_names':[],'fields':[]};m={'node_ids':[],'rules':{}};exp=expected(pkg);all_inputs=[x['name'] for x in pkg['interface_source_metadata']['inputs']]
    for e in errors:
        section=e['section'];ids=e.get('ids',[])
        if section=='mapping' and 'missing' in e:m=union_mapping(m,e['missing'])
        elif section=='assembly' and 'missing' in e:t=union_assembly(t,e['missing'])
        elif section=='source_decisions':t['source_ids']+=source_neighborhood(ids,sources)
        elif section=='mapping_sources':
            rs=set(e.get('rule_ids',[]));m=union_mapping(m,{'node_ids':[],'rules':{n:[r for r in rr if r in rs] for n,rr in exp.items() if any(r in rs for r in rr)}});t['source_ids']+=source_neighborhood(ids,sources);t['fields']+=['gaps']
        elif section=='inputs':t['input_names']+=e.get('input_names',[]) or all_inputs;t['source_ids']+=source_neighborhood(ids,sources)
        elif section in FIELDS:t['fields'].append(section);t['source_ids']+=source_neighborhood(ids,sources)
        elif section=='shared_projection':t=union_assembly(t,{'source_ids':source_neighborhood(ids,sources),'input_names':all_inputs,'fields':['administrative_requirements','scope_assumptions','output']})
        else:t=union_assembly(t,{'source_ids':list(sources),'input_names':all_inputs,'fields':list(FIELDS)})
    return m,union_assembly(t)

def reviewer_targets(review,pkg,sources,reg):
    exp=expected(pkg);m={'node_ids':[],'rules':{}};t={'source_ids':[],'input_names':[],'fields':[]}
    for i in review.get('issues',[]):
        ns=set(i.get('node_ids',[]));rs=set(i.get('rule_ids',[]));m=union_mapping(m,{'node_ids':[n for n in exp if n in ns], 'rules':{n:[r for r in rr if n in ns or r in rs] for n,rr in exp.items() if n in ns or any(r in rs for r in rr)}})
        t['source_ids']+=source_neighborhood(i.get('source_ids',[]),sources);t['input_names']+=i.get('input_names',[]);t['fields']+=i.get('assembly_fields',[])
    if not target_empty(m):
        relevant=[e['source_id'] for n,rs in m['rules'].items() for r in rs for e in reg['rules'].get(n,{}).get(r,{}).get('evidence',[])]
        t['source_ids']+=source_neighborhood(relevant,sources);t['fields']+=['gaps','request_assessments','single_du_eligibility','single_du_rationale']
    return m,union_assembly(t)

def seed_from_v2(path,pkg,reg,sources,cat,external,aliases):
    """Import the best structurally covered v2 attempt, after reference and evidence checks.
    No prior verdict or corpus decision is inherited. All imported mappings remain reviewable.
    """
    mid=pkg['model_id'];exp=expected(pkg);refsha=pkg['audit_only']['reference_model']['sha256'];allcat={**cat,**external};files=[]
    def inspect(name,parsed,req):
        try:
            body=json.loads(req);d=json.loads(parsed);static=next(json.loads(x['text'].split('\n',1)[1]) for x in body['messages'][0]['content'] if x.get('text','').startswith('Immutable reference evidence (JSON):\n'))
            model=static['model'];require(model['model_id']==mid and model['audit_only']['reference_model']['sha256']==refsha and model['audit_only']['reference_model']['index']==pkg['audit_only']['reference_model']['index'],'Old reference differs')
            evidence={**static['source_records'],**json.loads(body['messages'][1]['content'].split('\n',1)[1]).get('additional_source_records',{})}
            # Exact source versions/texts from the current authoritative local catalog only.
            valid={k for k,v in evidence.items() if k in sources and (sources[k]['kind']=='STTR' or sources[k]['text']==v.get('text')) or k in allcat and allcat[k]['text']==v.get('text') and allcat[k]['version']==v.get('version')}
            trial={**sources,**{k:v for k,v in allcat.items() if k in valid}};temp=new_registry(mid)
            # A v2 quote can be validated against a nested STTR leaf, not only the old flattened field.
            maps=copy.deepcopy(d.get('node_mappings',[]))
            for m in maps:
                for r in m.get('rule_mappings',[]):
                    for e in r.get('evidence',[]):
                        sid=e.get('source_id');q=e.get('quote','')
                        if sid in trial and trial[sid]['kind']=='STTR' and q:
                            matches=[p for p,t in trial[sid]['fields'].items() if norm(q) in norm(t)]
                            if matches:e['field_path']=matches[0]
            target={'node_ids':list(exp),'rules':exp};_,errs=merge_mapping(temp,{'model_id':d.get('model_id'),'node_mappings':maps,'source_requests':[]},target,exp,trial,aliases)
            # Only evidence verified by current data may survive; no old source/eligibility decision is reused.
            score=(len(temp['nodes'])+sum(len(v) for v in temp['rules'].values()),len(temp['nodes']))
            return score, name,temp,trial,d,errs
        except (ValueError,TypeError,KeyError,StopIteration,IndexError):return None
    p=Path(path)
    if p.is_file():
        with zipfile.ZipFile(p) as z:
            for name in sorted(z.namelist()):
                if re.search(r'/audit/'+re.escape(mid)+r'/auditor_\d+\.parsed\.json$', '/'+name):
                    req=name.replace('.parsed.json','.request.json')
                    if req in z.namelist():
                        v=inspect(name,z.read(name),z.read(req));
                        if v:files.append(v)
    else:
        folder=p/'audit'/mid
        for f in sorted(folder.glob('auditor_*.parsed.json')):
            q=f.with_name(f.name.replace('.parsed.json','.request.json'))
            if q.is_file():
                v=inspect(str(f),f.read_bytes(),q.read_bytes());
                if v:files.append(v)
    if not files:return {'status':'NO_COMPATIBLE_SEED'}
    score,name,temp,trial,d,errs=max(files,key=lambda x:(x[0],x[1]));reg['nodes']=temp['nodes'];reg['rules']=temp['rules'];sources.update(trial)
    # Old requests are tentative; the new assembly must explicitly reassess their materiality.
    reqs=[]
    for q in d.get('source_requests',[]):
        q=copy.deepcopy(q);q['classification']='UNRESOLVED';q.setdefault('affected_node_ids',[]);q.setdefault('affected_rule_ids',[]);reqs.append(q)
    register_requests(reg,reqs,exp,aliases)
    for q in reg['requests'].values():q['legacy_unassessed']=True
    return {'status':'IMPORTED_UNREVIEWED','attempt':name,'nodes':len(reg['nodes']),'rules':sum(len(v) for v in reg['rules'].values()),'errors':errs,'note':'No prior source selection or verdict inherited.'}

def seed_from_v311(path,pkg,reg,sources,allcat,aliases,config,package_sha,ref_sha,seed_records):
    """Explicit migration of mapping only; no reuse of prior assembly, reviews or API cache."""
    mid=pkg['model_id'];prefix='pilot311_dakkapel/audit/'+mid+'/'
    with zipfile.ZipFile(path) as z:
        names=[n for n in z.namelist() if n.endswith('/audit/'+mid+'/registry.json')]
        require(len(names)==1,'Expected one previous registry');prefix=names[0].rsplit('/',1)[0]+'/'
        def old(n):return json.loads(z.read(prefix+n))
        prev=old('registry.json');cfg=old('run_configuration.json');oldsrc=old('sources.json')
    require(cfg['protocol']=='3.1.1' and prev['model_id']==mid,'Incompatible previous registry')
    keys=('protocol','model','reviewer_model','endpoint','service_tier','reasoning_effort','max_completion_tokens','raw_xml','prompt_sha256','pipeline_sha256','runtime_sha256','catalog_sha256')
    oldconfig={k:cfg[k] for k in keys}
    for k in ('model','reviewer_model','endpoint','service_tier','reasoning_effort','max_completion_tokens','raw_xml','catalog_sha256'):
        require(cfg[k]==config[k],'Previous run configuration differs: '+k)
    require(prev['identity']==cfg['identity']==runtime.digest({**oldconfig,'package_sha256':package_sha,'reference_sha256':ref_sha,'external_seed_fingerprints':{k:runtime.digest(v) for k,v in seed_records.items()}}),'Previous package/reference/seed identity mismatch')
    require(set(prev['source_fingerprints'])==set(oldsrc),'Previous source set differs')
    for k,v in oldsrc.items():
        require(k in allcat and runtime.digest(v)==prev['source_fingerprints'][k] and runtime.digest(allcat[k])==prev['source_fingerprints'][k],'Previous source changed: '+k)
    sources.update({k:allcat[k] for k in oldsrc})
    exp=expected(pkg);affected_nodes=set();affected_rules=set()
    for q in prev['requests'].values():
        affected_nodes.update(q.get('affected_node_ids',[]));affected_rules.update(q.get('affected_rule_ids',[]))
    for nid,m in prev['nodes'].items():
        if nid in exp and nid not in affected_nodes:reg['nodes'][nid]=check_node(m)
    for nid,rows in prev['rules'].items():
        for rid,row in rows.items():
            if nid in exp and rid in exp[nid] and rid not in affected_rules and nid not in affected_nodes:
                reg['rules'].setdefault(nid,{})[rid]=check_rule(row,sources)
    return {'status':'IMPORTED_UNREVIEWED_MAPPING_ONLY','nodes':len(reg['nodes']),'rules':sum(map(len,reg['rules'].values())),'excluded_nodes':sorted(affected_nodes),'excluded_rules':sorted(affected_rules),'archive_sha256':sha(Path(path).read_bytes())}

def load_external(path):
    if not path:return {}
    result=read(path);require(isinstance(result,dict),'External catalog must be object')
    for k,v in result.items():
        require(isinstance(v,dict) and k==v.get('source_id') and all(isinstance(v.get(f),str) and v[f] for f in ('text','origin','version','historical_status','kind')),'Invalid external source '+str(k));require(v['kind'] in ('Artikel','Lid','Li','Begrip','lead_in','external_legal','official_document','Bijlage','Tabel'),'Unsupported external source kind '+k)
    return result

def external_seed_map(path,external,manifest):
    """Explicit operator-selected article roots by model. No fuzzy matching or implicit inclusion."""
    if not path:return {}
    result=read(path);require(isinstance(result,dict),'External seed map must be an object')
    for mid,ids in result.items():
        require(mid in manifest and isinstance(ids,list) and len(ids)==len(set(ids)),'Invalid external seed mapping for '+str(mid))
        for sid in ids:require(sid in external and external[sid].get('kind')=='Artikel' and external[sid].get('article_id',sid)==sid,'Unknown/non-root external seed: '+str(sid))
    return result

def seeded_external_records(external,roots):
    return {k:v for k,v in external.items() if k in roots or any(r in v.get('parent_ids',[]) for r in roots)}

def audit(a):
    three_level=getattr(a,'three_level',True)
    if three_level:
        require(not any(getattr(a,k,None) for k in ('mapping_replay_seed','semantic_replay')), 'v4.11 changes phase ordering and mapping contracts; use a fresh full audit, not an earlier replay seed')
    a.reasoning_state=getattr(a,'reasoning_state',False) and three_level
    if getattr(a,'endpoint',None) is None:a.endpoint='https://api.openai.com/v1/responses' if three_level else 'https://api.openai.com/v1/chat/completions'
    require(not a.reasoning_state or a.endpoint.rstrip('/').endswith('/responses'),'Opaque reasoning state requires Responses API; use --no-reasoning-state for Chat Completions')
    require(getattr(a,'reasoning_state_max_bytes',650000)>0,'Reasoning state byte limit must be positive')
    if getattr(a,'frontloaded_high_review',False):
        require(three_level and not any(getattr(a,k,None) for k in ('mapping_replay_seed','semantic_replay','seed_audit','seed_v311')), 'Front-loaded adaptation review requires a fresh registry-first audit')
        require(getattr(a,'reasoning_effort',None)=='medium', 'Front-loaded adaptation review requires --reasoning-effort medium')
    configured_profile=getattr(a,'reasoning_profile',None)
    uniform_effort=getattr(a,'reasoning_effort',None)
    require(not (configured_profile is not None and uniform_effort is not None),'Choose either --reasoning-profile or --reasoning-effort, not both')
    if three_level and uniform_effort is None:
        profile=configured_profile if isinstance(configured_profile,dict) else read(Path(configured_profile) if configured_profile else ROOT/'reasoning_profile.json')
        a.reasoning_profile=runtime.validate_reasoning_profile(profile)
    elif configured_profile is not None:
        raise ValueError('Stage-specific reasoning is available only in the registry-first audit')
    else:a.reasoning_profile=None
    base=Path(a.prepared);stats=read(base/'preparation_summary.json');require(sha((base/'source_catalog.json').read_bytes())==stats['source_catalog_sha256'],'Catalog checksum mismatch');require(sha((base/'legal_sources'/'consolidaties.xml').read_bytes())==stats['legal_xml_sha256'],'Legal XML checksum mismatch')
    cat=read(base/'source_catalog.json');manifest={x['model_id']:x for x in read(base/'manifest.json')};external=load_external(a.external_sources);require(not set(cat)&set(external),'External ID collision');external_seeds=external_seed_map(getattr(a,'external_seeds',None),external,manifest);paths=sorted((base/'packages').glob('*.json'));paths=[p for p in paths if not a.select or p.stem in a.select];require(paths and (not a.select or len(paths)==len(set(a.select))),'Missing selected model');out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    policy_path=getattr(a,'source_policy',None);policy=scope362.Policy(policy_path,base,a.external_sources,cat) if policy_path else None
    if policy:
        require(not getattr(a,'seed_v311',None) and not a.seed_audit,'Changed source boundary requires a fresh Mapping audit')
        require(not getattr(a,'external_seeds',None),'Level-0 seeds are fixed by the document-boundary policy; do not override')
    prices=read(a.prices) if a.prices else None;a.run_id=uuid.uuid4().hex;a.limiter=runtime.Limiter(a.rpm,a.tpm)
    prompt_hashes={role:sha((ROOT/'prompts'/f'{role}.txt').read_bytes()) for role in ('common','mapping','mapping_refinement','assembly','semantic','reviewer','legal_review','semantic_review')};config={'protocol':'3.6','model':a.model,'reviewer_model':a.reviewer_model or a.model,'endpoint':a.endpoint,'service_tier':a.service_tier,'reasoning_effort':a.reasoning_effort,'max_completion_tokens':a.max_completion_tokens,'raw_xml':a.raw_xml,'prompt_sha256':prompt_hashes,'pipeline_sha256':sha(Path(__file__).read_bytes()+(ROOT/'modular_review.py').read_bytes()+(ROOT/'source_policy_v362.py').read_bytes()+(ROOT/'scope_boundary_v362.py').read_bytes()+(ROOT/'compact_legal.py').read_bytes()+(ROOT/'mapping_refinement.py').read_bytes()),'runtime_sha256':sha((ROOT/'runtime.py').read_bytes()),'review_policy':'MODULAR_3.6','contract_sha256':sha((ROOT/'contract_v351.py').read_bytes()+(ROOT/'contract_v35.py').read_bytes()+(ROOT/'contract_v34.py').read_bytes()+(ROOT/'contract_v33.py').read_bytes()+(ROOT/'contract_v32.py').read_bytes()),'catalog_sha256':stats['source_catalog_sha256']}
    three_level=getattr(a,'three_level',True)
    if three_level:
        a.keyword_rounds=getattr(a,'keyword_rounds',0)
        a.keyword_catalog=keyword_resolution.Catalog(ROOT,policy) if policy else None
        require(policy is not None,'Registry-first audit requires bounded v3.6.2 source policy')
        require(not a.raw_xml,'Registry-first audit uses verified JSON only; remove --raw-xml')
        import reference_input_behavior
        a.reference_input_behavior_registry=reference_input_behavior.load(ROOT)
        a.rule_reachability_registry=reachability_projection.load(ROOT,a.reference_input_behavior_registry)
        a.rule_reachability_registry_sha256=runtime.digest(a.rule_reachability_registry)
        config.update(protocol='4.11',reasoning_state=a.reasoning_state,reasoning_context=getattr(a,'reasoning_context','auto'),reasoning_state_max_bytes=getattr(a,'reasoning_state_max_bytes',650000),reachability_registry_sha256=a.rule_reachability_registry_sha256,reachability_projection_policy=reachability_projection.POLICY,reference_input_behavior_sha256=runtime.digest(a.reference_input_behavior_registry),reasoning_profile=a.reasoning_profile,mapping_mode=getattr(a,'mapping_mode','auto'),mapping_chunk_rows=a.mapping_chunk_rows,mapping_chunk_targets=getattr(a,'mapping_chunk_targets',100),review_policy=three_level_mapping.POLICY,prompt_sha256={role:sha((ROOT/'prompts'/f'{role}.txt').read_bytes()) for role in three_level_mapping.PROMPTS},pipeline_sha256=three_level_mapping.pipeline_digest(ROOT))
    if three_level:config.update(review_rounds=a.rounds,semantic_rounds=getattr(a,'semantic_rounds',a.rounds),cache_mode=a.cache_mode,source_rounds=a.source_rounds,adaptation_rounds=getattr(a,'adaptation_rounds',0),keyword_rounds=getattr(a,'keyword_rounds',0),keyword_catalog_fingerprint=a.keyword_catalog.fingerprint if a.keyword_catalog else None)
    if three_level and config['protocol']=='4.11':
        config['reviewer_source_rounds']=three_level_mapping.bg.RESERVE
        if getattr(a,'mapping_replay_seed',None):
            require(not a.dry_run,'Mapping replay imports actual prior proposals; use a full run, not dry-run')
            config['mapping_replay_seed_sha256']=sha(Path(a.mapping_replay_seed).read_bytes())
    if getattr(a,'frontloaded_high_review',False):config['frontloaded_high_review']=True
    if policy:config.update(source_policy_sha256=policy.sha256,legal_reference_date=scope362.DATE,max_reference_depth=1,boundary_rule=policy.data['boundary_rule'])
    def process(p):
        pkg=read(p);mid=pkg['model_id'];folder=out/'audit'/mid;folder.mkdir(parents=True,exist_ok=True);reg=None;source_map={};history=[];external_hash=runtime.digest(external);scope_record=None;allcat={};initial_sources={}
        runtime.emit('MODEL_START',model_id=mid,phase='PREFLIGHT',stage='model_preflight',run_id=a.run_id,reasoning_profile=a.reasoning_profile,reasoning_effort_override=uniform_effort,resume=a.resume,dry_run=a.dry_run)
        def finish(status,**kw):
            d={'status':status,'model_id':mid,**kw}
            if policy:
                d['source_policy_sha256']=policy.sha256
                if (folder/'source_scope.private.json').is_file():d['source_scope_sha256']=sha((folder/'source_scope.private.json').read_bytes())
            if status=='CANDIDATE_READY_FOR_HUMAN_APPROVAL' and d.get('review_policy')=='MODULAR_3.6':d['approval_sha256']=modular_review.approval_sha(d)
            if three_level and scope_record is not None:
                obtained=read(folder/'sources.json') if (folder/'sources.json').exists() else initial_sources
                corpus=read(folder/'projection/legal_corpus.json') if status in (source_verification.READY,source_verification.PENDING) else None
                dump(folder/'corpus_expansion.private.json',corpus_expansion.report(scope_record,allcat,initial_sources,obtained,corpus,status))
            dump(folder/'status.json',d);runtime.emit('MODEL_RESULT',run_id=a.run_id,**d);return d
        try:
            require(sha(p.read_bytes())==manifest[mid]['package_sha256'],'Prepared package checksum mismatch');ref=pkg['audit_only']['reference_model'];raw=(base/ref['xml_path']).read_bytes();require(sha(raw)==ref['sha256'] and xml_index(raw)==ref['index'],'Reference checksum/index mismatch')
            sttr=metadata_sources(pkg);initial=pkg['audit_only']['initial_source_ids'];scope_record=None
            if policy:
                scoped_cat,scoped_ext,initial_sources,scope_record=policy.scope(mid,initial)
                dump(folder/'source_scope.private.json',scope_record)
                seed_records={k:v for k,v in initial_sources.items() if k in scoped_ext}
            else:
                scoped_cat,scoped_ext=cat,external
                initial_sources={k:v for k,v in cat.items() if any(k==s or k.startswith(s+'__') for s in initial)}
                seed_records=seeded_external_records(external,external_seeds.get(mid,[]));initial_sources.update(seed_records)
            aliases=alias_map(scoped_cat,scoped_ext,sttr);reverse={v:k for k,v in aliases.items()};initial_sources.update(sttr);source_map=dict(initial_sources);allcat={**scoped_cat,**scoped_ext,**sttr};exp=expected(pkg);identity_fields={'package_sha256':sha(p.read_bytes()),'reference_sha256':sha(raw),'external_catalog_sha256':external_hash,'external_seed_fingerprints':{k:runtime.digest(v) for k,v in seed_records.items()},**({'source_scope_sha256':runtime.digest(scope_record)} if scope_record else {})};identity=runtime.digest({**config,**identity_fields})
            view=compact_model(pkg,aliases,raw if a.raw_xml else None);local_index,ext_index=retrieval_index(scoped_cat,scoped_ext,aliases);init_compact=compact_sources(initial_sources,aliases);rp=folder/'registry.json';dump(folder/'source_aliases.json',{v:k for k,v in aliases.items()})
            if three_level:
                if getattr(a,'semantic_replay',False):
                    import semantic_replay
                    semantic_replay.migrate(sys.modules[__name__],folder,config,identity_fields,identity,a)
                return three_level_mapping.run_model(sys.modules[__name__],a,folder,base,pkg,p,raw,scope_record,scoped_cat,scoped_ext,initial_sources,sttr,aliases,view,local_index,ext_index,identity,config,finish)
            if a.dry_run:
                require(not rp.exists(),'Dry run requires a separate --out directory from an existing audit');t={'node_ids':list(exp),'rules':exp};ts=list(chunks(t,exp,a.mapping_chunk_rows));payload={'model':view,'source_records':init_compact,'catalog_index':local_index,'external_index':ext_index,'_initial_source_ids':list(init_compact),'target':ts[0],'existing_target_records':[],'feedback':[],'known_requests':[]};body=runtime.body_for('mapping',payload,a,ROOT);dump(folder/'dry_run_request.json',body);dump(folder/'dry_run_plan.json',{'mapping_chunks':ts,'nodes':len(exp),'rules':sum(map(len,exp.values())),'initial_source_count':len(initial_sources),'request_utf8_bytes':len(runtime.canonical(body).encode()),'estimated_rate_limit_tokens':runtime.reservation(body,a)});return finish('DRY_RUN_NOT_AUDITED',nodes=len(exp),rules=sum(map(len,exp.values())),mapping_chunks=len(ts),request_utf8_bytes=len(runtime.canonical(body).encode()),estimated_rate_limit_tokens=runtime.reservation(body,a))
            if a.resume and rp.exists():
                reg=read(rp);require(reg.get('identity')==identity,'Registry identity changed; use a new --out directory (or --no-resume)');require(reg.get('model_id')==mid,'Registry model mismatch')
                for sid,digest in reg.get('source_fingerprints',{}).items():require(sid in allcat and runtime.digest(allcat[sid])==digest,'Previously used source changed or removed: '+sid);source_map[sid]=allcat[sid]
                history=reg.get('history',[]);previous=read(folder/'status.json') if (folder/'status.json').is_file() else {}
                if previous.get('status')=='CANDIDATE_READY_FOR_HUMAN_APPROVAL' and reg.get('last_external_sha256')==external_hash:
                    verify_ready(folder,pkg,base,previous);return finish('CANDIDATE_READY_FOR_HUMAN_APPROVAL',**{k:v for k,v in previous.items() if k not in ('status','model_id')})
            else:
                reg=new_registry(mid);reg['identity']=identity
                if getattr(a,"seed_v311",None):
                    require(not a.seed_audit,"Choose only one migration source");seed=seed_from_v311(a.seed_v311,pkg,reg,source_map,allcat,aliases,config,sha(p.read_bytes()),sha(raw),seeded_external_records(external,external_seeds.get(mid,[])));reg["seed"]=seed;dump(folder/"seed_report.json",seed)
                elif a.seed_audit:
                    seed=seed_from_v2(a.seed_audit,pkg,reg,source_map,cat,external,aliases);reg['seed']=seed;dump(folder/'seed_report.json',seed)
            dump(folder/'run_configuration.json',{**config,'run_id':a.run_id,'workers':a.workers,'mapping_chunk_rows':a.mapping_chunk_rows,'validation_rounds':a.validation_rounds,'source_rounds':a.source_rounds,'review_rounds':a.rounds,'cache_mode':a.cache_mode,'external_catalog_sha256':external_hash,'identity':identity})
            def save():
                if scope_record:
                    scope362.verify_used(scope_record,source_map,sttr);reg['source_scope_sha256']=runtime.digest(scope_record)
                reg['source_ids']=list(source_map);reg['source_fingerprints']={k:runtime.digest(v) for k,v in source_map.items()};reg['history']=history;reg['last_external_sha256']=external_hash;dump(rp,reg);dump(folder/'retrieval_log.private.json',retrieval_log(reg))
            def log(stage,**data):
                history.append({'stage':stage,**data});save();dump(folder/'history.json',history)
            def call(role,extra,payload_override=None):
                # Immutable common/model prefix; dynamically added evidence and targeted task at the end.
                if payload_override is None:
                    added={k:v for k,v in source_map.items() if k not in initial_sources};records={**init_compact,**compact_sources(added,aliases)};payload={'model':view,'source_records':records,'catalog_index':local_index,'external_index':ext_index,'_initial_source_ids':list(init_compact),**convert_refs(extra,aliases)}
                else:payload=payload_override
                if role=='reviewer' and 'formalization_projection' in extra:
                    # Projection must be the exact objects destined for export, not alias-rewritten copies.
                    payload['formalization_projection']=extra['formalization_projection'];payload['semantic_trace_private']=extra['semantic_trace_private'];payload['semantic_input_private']=contract_v351.prepare(pkg,extra['formalization_projection']['legal_corpus.json']);payload['projection_source_aliases']={k:aliases[k] for k in source_map if k in aliases}
                n=len(history);dump(folder/'status.json',{'status':'RUNNING','model_id':mid,'phase':role,'step':n});save();reply=runtime.call(role,payload,a,folder/f'{role}_{n:04d}',ROOT,dump,read,require);return convert_refs(reply,reverse)
            def map_target(t,feedback,refinement=False):
                pending=copy.deepcopy(t)
                for attempt in range(a.validation_rounds+1):
                    if target_empty(pending):break
                    next_pending={'node_ids':[],'rules':{}};parts=list(chunks(pending,exp,a.mapping_chunk_rows));attempt_errors=[]
                    for j,chunk in enumerate(parts):
                        # Send only old records targeted for replacement, not the whole registry.
                        existing=[]
                        for nid in list(dict.fromkeys(chunk['node_ids']+list(chunk['rules']))):
                            if nid in reg['nodes'] or reg['rules'].get(nid):existing.append({**reg['nodes'].get(nid,{'node_id':nid}),'rule_mappings':[reg['rules'][nid][r] for r in chunk['rules'].get(nid,[]) if r in reg['rules'].get(nid,{})]})
                        reg['pending_mapping']=union_mapping(next_pending,*parts[j:]);reg['pending_mapping_refinement']=refinement;reg['mapping_feedback']=feedback;save()
                        if refinement:
                            payload,visible=mapping_refinement.build_payload(view,chunk,reg,source_map,aliases,local_index,ext_index,feedback,existing,compact_sources,source_neighborhood,convert_refs,exp,reference_edges=(scope_record['reference_edges']+scope_record.get('structural_reference_edges',[])) if scope_record else ())
                            reply=call('mapping_refinement',{},payload);remain,errors=merge_mapping_patch(reg,reply,chunk,exp,source_map,visible,aliases)
                            metrics={'visible_node_count':len(payload['model']['reference_index']['nodes']),'visible_rule_count':sum(len(n.get('rules',[])) for n in payload['model']['reference_index']['nodes']),'visible_source_count':len(visible),'payload_utf8_bytes':len(runtime.canonical(payload).encode())}
                        else:
                            reply=call('mapping',{'target':chunk,'existing_target_records':existing,'feedback':feedback,'known_requests':list(resolved_requests(reg).values())});remain,errors=merge_mapping(reg,reply,chunk,exp,source_map,aliases);metrics={}
                        next_pending=union_mapping(next_pending,remain);attempt_errors.extend(errors)
                        reg['pending_mapping']=union_mapping(next_pending,*parts[j+1:]);log('mapping_refinement' if refinement else 'mapping',target=chunk,errors=errors,remaining=remain,**metrics)
                    pending=next_pending;reg['pending_mapping']=pending;feedback=attempt_errors;reg['mapping_feedback']=feedback;save()
                return pending
            def assemble_target(t,feedback):
                pending=copy.deepcopy(t)
                for attempt in range(a.validation_rounds+1):
                    if assembly_empty(pending):break
                    reg['pending_assembly']=pending;reg['assembly_feedback']=feedback;save();existing=candidate(reg,pkg,source_map)
                    # No duplicate copies of source text or evidence quotes in the registry.
                    reply=call('assembly',{'target':pending,'mapping_registry':existing.pop('node_mappings'),'existing_assembly':existing,'feedback':feedback,'known_requests':list(resolved_requests(reg).values()),'validation_warnings':[x for h in history for x in h.get('errors',[]) if x.get('section')=='source_requests']});pending,errors=merge_assembly(reg,reply,pending,pkg,source_map,aliases);reg['pending_assembly']=pending;reg['assembly_feedback']=errors;log('assembly',errors=errors,remaining=pending);feedback=errors
                return pending
            def resolve_now():
                # Retrieve every requested source inside the fixed model scope before assessing necessity.
                added,changed=resolve_requests(reg,scoped_cat,scoped_ext,source_map)
                source_map.update(added)
                mt,scheduled=mapping_refinement.schedule(reg,exp);changed=list(dict.fromkeys(changed+scheduled))
                if not target_empty(mt):
                    reg['pending_mapping']=union_mapping(reg.get('pending_mapping',{}),mt);reg['pending_mapping_refinement']=True;reg['mapping_feedback']=[{'description':'New retrieved source material','source_ids':list(added)}]
                if added:
                    reg['pending_assembly']=union_assembly(reg.get('pending_assembly',{}),{'source_ids':source_neighborhood(list(added),source_map),'input_names':[i['name'] for i in pkg['interface_source_metadata']['inputs']],'fields':list(FIELDS)})
                if changed and not added:reg['pending_assembly']=union_assembly(reg.get('pending_assembly',{}),{'source_ids':[],'input_names':[],'fields':['request_assessments']})
                if changed:log('source_resolution',added_source_ids=list(added),resolved_request_ids=changed,refinement_target=mt)
                else:save()
                return added,changed,mt
            def finish_incomplete(reason,errors=None):
                d=candidate(reg,pkg,source_map);dump(folder/'interface_discrepancy_report.private.json',contract_v33.discrepancy(pkg));dump(folder/'candidate.json',d);dump(folder/'sources.json',source_map);dump(folder/'validation_issues.json',errors or []);dump(folder/'pending_source_requests.json',retrieval_log(reg));save()
                if target_empty(missing_targets(reg,exp)) and assembly_empty(assembly_missing(reg,pkg,source_map)):write_reports(folder,reg,pkg,source_map,d)
                return finish('REVIEW_REQUIRED',reason=reason,missing_mapping=missing_targets(reg,exp),missing_assembly=assembly_missing(reg,pkg,source_map),pending_mapping=reg.get('pending_mapping',{}),pending_assembly=reg.get('pending_assembly',{}))
            save();pending=union_mapping(missing_targets(reg,exp),reg.get('pending_mapping',{}))
            if not target_empty(pending):
                remain=map_target(pending,reg.get('mapping_feedback',[]),refinement=bool(reg.get('pending_mapping_refinement')) and target_empty(missing_targets(reg,exp)))
                if not target_empty(remain):return finish_incomplete('MAPPING_VALIDATION_BUDGET_EXHAUSTED')
            reg['pending_mapping']={'node_ids':[],'rules':{}};reg['pending_mapping_refinement']=False;save()
            source_cycles=0;assembly_feedback=reg.get('assembly_feedback',[]);review_feedback=[]
            # Resolve known requested legal sources, then revisit the affected rows only.
            while source_cycles<a.source_rounds:
                added,changed,t=resolve_now()
                if not added and target_empty(t):break
                source_cycles+=1
                if not target_empty(t) and not target_empty(map_target(t,[{'description':'New retrieved source material','source_ids':list(added)}],refinement=True)):return finish_incomplete('SOURCE_MAPPING_REPAIR_INCOMPLETE')
                reg['pending_assembly']=union_assembly(reg.get('pending_assembly',{}),{'source_ids':source_neighborhood(list(added)+[e['source_id'] for n,rr in t['rules'].items() for r in rr for e in reg['rules'].get(n,{}).get(r,{}).get('evidence',[])],source_map),'input_names':[i['name'] for i in pkg['interface_source_metadata']['inputs']],'fields':list(FIELDS)});save()
            first=union_assembly(assembly_missing(reg,pkg,source_map),reg.get('pending_assembly',{}))
            # A restored assembly may need to adjudicate newly resolved sources or changed external index.
            if not assembly_empty(first) and not assembly_empty(assemble_target(first,assembly_feedback)):return finish_incomplete('ASSEMBLY_VALIDATION_BUDGET_EXHAUSTED')
            for review_round in range(a.rounds+1):
                # Independently budget source expansion and structural repair; no global model barrier.
                while source_cycles<a.source_rounds:
                    added,changed,t=resolve_now()
                    if not added and target_empty(t):
                        pending_assess=reg.get('pending_assembly',{})
                        if changed and not assembly_empty(pending_assess) and not assembly_empty(assemble_target(pending_assess,[])):return finish_incomplete('SOURCE_ASSEMBLY_REPAIR_INCOMPLETE')
                        break
                    source_cycles+=1
                    if not target_empty(t) and not target_empty(map_target(t,[{'description':'New retrieved source material','source_ids':list(added)}],refinement=True)):return finish_incomplete('SOURCE_MAPPING_REPAIR_INCOMPLETE')
                    t2=union_assembly(assembly_missing(reg,pkg,source_map),reg.get('pending_assembly',{}),{'source_ids':source_neighborhood(list(added)+[e['source_id'] for n,rr in t['rules'].items() for r in rr for e in reg['rules'].get(n,{}).get(r,{}).get('evidence',[])],source_map),'input_names':[i['name'] for i in pkg['interface_source_metadata']['inputs']],'fields':list(FIELDS)})
                    if not assembly_empty(assemble_target(t2,[{'description':'New retrieved source material','source_ids':list(added)}])):return finish_incomplete('SOURCE_ASSEMBLY_REPAIR_INCOMPLETE')
                for validation_round in range(a.validation_rounds+1):
                    if set(resolved_requests(reg))-set(current_assessments(reg)):
                        at={'source_ids':[],'input_names':[],'fields':['request_assessments']}
                        if not assembly_empty(assemble_target(at,[])):return finish_incomplete('SOURCE_ASSESSMENT_INCOMPLETE')
                    d=candidate(reg,pkg,source_map);errors=validate_candidate(d,pkg,source_map,reg);project=None
                    if not errors:project={'legal_corpus.json':legal_projection(d,source_map,pkg)};errors=legal_projection_check(project['legal_corpus.json'],pkg)
                    dump(folder/'validation_issues.json',errors)
                    if not errors:break
                    if validation_round==a.validation_rounds:return finish_incomplete('CROSS_VALIDATION_BUDGET_EXHAUSTED',errors)
                    mt,at=validation_targets(errors,pkg,source_map)
                    if not target_empty(mt) and not target_empty(map_target(mt,errors)):return finish_incomplete('CROSS_VALIDATION_MAPPING_INCOMPLETE',errors)
                    if not assembly_empty(at) and not assembly_empty(assemble_target(at,errors)):return finish_incomplete('CROSS_VALIDATION_ASSEMBLY_INCOMPLETE',errors)
                dump(folder/'interface_discrepancy_report.private.json',contract_v33.discrepancy(pkg));dump(folder/'candidate.json',d);dump(folder/'sources.json',source_map);dump(folder/'pending_source_requests.json',retrieval_log(reg));preview=folder/'projection';preview.mkdir(exist_ok=True)
                # Legal review does not depend on generated semantic definitions.
                records=compact_sources(source_map,aliases)
                lp=modular_review.legal_payload(view,records,local_index,ext_index,init_compact,d,project['legal_corpus.json'],aliases,convert_refs)
                legal_review=modular_review.run('legal_review',lp,a,folder,ROOT,sys.modules[__name__],pkg,source_map,reverse)
                semantic_trace=None;semantic_review=None
                for stale in (preview/'interface_contract.json',folder/'semantic_trace.private.json',folder/'semantic_discrepancies.private.json'):
                    if stale.exists():stale.unlink()
                if legal_review['verdict']!='PASS' and (folder/'semantic_review.receipt.json').exists():(folder/'semantic_review.receipt.json').unlink()
                dump(preview/'legal_corpus.json',project['legal_corpus.json'])
                source_gates=scope362.strict_source_blockers(d,source_map) if scope_record else []
                if legal_review['verdict']=='PASS' and not source_gates:
                    project,semantic_trace=contract_v351.construct(pkg,project,a,folder,ROOT,dump,read,require,logname='semantic_v351')
                    for name,obj in project.items():dump(preview/name,obj)
                    dump(folder/'semantic_trace.private.json',semantic_trace)
                    sp=modular_review.semantic_payload(pkg,project,semantic_trace)
                    semantic_review=modular_review.run('semantic_review',sp,a,folder,ROOT,sys.modules[__name__],pkg,source_map)
                review=({'verdict':'BLOCK','issues':[{'description':g['kind'],'suggested_action':'Verify selected source or document justified exclusion; never assume equivalence.','source_ids':[g['source_id']]} for g in source_gates],'summary':'Deterministic source gate blocked semantic construction; legal reviewer verdict: '+legal_review['verdict'],'notes':[legal_review['summary']]} if source_gates and semantic_review is None and legal_review['verdict']=='PASS' else modular_review.combine(legal_review,semantic_review))
                log('modular_review',verdict=review['verdict'],issues=review['issues'])
                dump(folder/'review.json',review);dump(folder/'reference_discrepancies.private.json',{'gaps':d['gaps'],'review_notes':review.get('notes',[]),'reference_derived_or_conflicting_rules':[{'node_id':n['node_id'],**rr} for n in d['node_mappings'] for rr in n['rule_mappings'] if rr['status'] in ('REFERENCE_DERIVED','CONFLICTING','UNRESOLVED')]})
                blocked=blockers(d,review,source_map,mid)+source_gates+(contract_blockers(project)+contract_v351.blockers(semantic_trace) if semantic_trace is not None else [{'kind':'SEMANTIC_REVIEW_PENDING'}]);dump(folder/'export_gate.json',{'protocol':'3.6','blockers':blocked,'eligible_for_human_approval':not blocked})
                if not blocked:
                    write_reports(folder,reg,pkg,source_map,d)
                    return finish('CANDIDATE_READY_FOR_HUMAN_APPROVAL',candidate_sha256=sha((folder/'candidate.json').read_bytes()),source_sha256=sha((folder/'sources.json').read_bytes()),reference_sha256=sha(raw),package_sha256=sha(p.read_bytes()),review_sha256=sha((folder/'review.json').read_bytes()),projection_sha256={k:sha((preview/k).read_bytes()) for k in project},registry_sha256=sha(rp.read_bytes()),semantic_trace_sha256=sha((folder/'semantic_trace.private.json').read_bytes()),review_policy='MODULAR_3.6',modular_receipt_sha256={role:sha((folder/f'{role}.receipt.json').read_bytes()) for role in modular_review.ROLES},legal_expert_validation=False)
                if semantic_review is not None: # A semantic failure must not restart Mapping/Assembly.
                    write_reports(folder,reg,pkg,source_map,d);return finish('REVIEW_REQUIRED',blockers=blocked,review_verdict=review['verdict'])
                if review_round==a.rounds or review['verdict']=='BLOCK' or not review['issues']:
                    write_reports(folder,reg,pkg,source_map,d);return finish('REVIEW_REQUIRED',blockers=blocked,review_verdict=review['verdict'])
                if all(x.get('input_names') and not x.get('node_ids') and not x.get('rule_ids') and not x.get('assembly_fields') for x in review['issues']):
                    write_reports(folder,reg,pkg,source_map,d);return finish('REVIEW_REQUIRED',blockers=blocked,review_verdict=review['verdict'])
                mt,at=reviewer_targets(review,pkg,source_map,reg)
                if not target_empty(mt) and not target_empty(map_target(mt,review['issues'])):return finish_incomplete('REVIEW_MAPPING_REPAIR_INCOMPLETE')
                # Reassess sources referenced by newly repaired mappings as well as previous evidence.
                at=union_assembly(at,{'source_ids':source_neighborhood([e['source_id'] for n,rr in mt['rules'].items() for r in rr for e in reg['rules'].get(n,{}).get(r,{}).get('evidence',[])],source_map),'input_names':[],'fields':[]})
                if not assembly_empty(at) and not assembly_empty(assemble_target(at,review['issues'])):return finish_incomplete('REVIEW_ASSEMBLY_REPAIR_INCOMPLETE')
                review_feedback=review['issues']
            return finish_incomplete('UNEXPECTED_LOOP_END')
        except Exception as e:
            dump(folder/'error.json',{'error':str(e),'type':type(e).__name__});return finish('INTERRUPTED' if isinstance(e,InterruptedError) else 'FAILED',error=str(e))
    summary=[];interrupted=False
    with (out/'.run.lock').open('a') as lock, runtime.capture_events(a.run_id,out/'events'/f'{a.run_id}.jsonl',verbose=getattr(a,'verbose_events',False)):
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        runtime.emit('RUN_START',run_id=a.run_id,phase='PREFLIGHT',stage='audit_start',model_count=len(paths),workers=a.workers,reasoning_profile=a.reasoning_profile,reasoning_effort_override=uniform_effort)
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            futures=[pool.submit(process,p) for p in paths]
            try:
                for future in as_completed(futures):summary.append(future.result());dump(out/'run_summary.json',sorted(summary,key=lambda x:x['model_id']))
            except KeyboardInterrupt:
                interrupted=True;a.limiter.stop()
                for future in futures:future.cancel()
                print('Interrupted: queued work cancelled; active calls may finish and save checkpoints.',file=sys.stderr,flush=True)
        if interrupted:summary=[f.result() for f in futures if f.done() and not f.cancelled() and f.exception() is None]
        dump(out/'run_summary.json',sorted(summary,key=lambda x:x['model_id']))
        if three_level:
            dump(out/'constant_output_models.json',{
                'policy':three_level_mapping.POLICY,
                'processed_models':len(summary),'requested_models':len(paths),
                'complete':not interrupted and len(summary)==len(paths) and not any(x['status'] in ('FAILED','INTERRUPTED') for x in summary),
                'status_counts':dict(collections.Counter(x['status'] for x in summary)),
                'models':sorted((x for x in summary if x['status']=='CONSTANT_OUTPUT'),key=lambda x:x['model_id'])})
        if three_level:
            reports=[read(out/'audit'/x['model_id']/'corpus_expansion.private.json') for x in summary if (out/'audit'/x['model_id']/'corpus_expansion.private.json').is_file()]
            dump(out/'corpus_expansion_summary.private.json',corpus_expansion.aggregate(reports))
            queues=source_verification.pending_queues(out,read)
            dump(out/'source_verification_queue.json',source_verification.aggregate(queues))
            ready=[x for x in summary if x['status'] in (source_verification.READY,source_verification.PENDING) and x.get('model_class') in ('STRICT','ADAPTED')]
            dump(out/'model_classification_summary.private.json',{'candidate_class_counts':dict(collections.Counter(x['model_class'] for x in ready)),'unclassified_models':len(summary)-len(ready),'candidate_adaptation_count':sum(x['adaptation_count'] for x in ready),'models':[{'model_id':x['model_id'],'status':x['status'],'candidate_class':x.get('model_class'),'adaptation_count':x.get('adaptation_count'),'adaptation_sha256':x.get('adaptation_sha256')} for x in sorted(summary,key=lambda x:x['model_id'])],'note':'Candidate classes before human approval; no failed model is classified STRICT or ADAPTED.'})
        runtime.summarize(out,dump,read,prices,a.run_id)
        runtime.emit('RUN_COMPLETE',run_id=a.run_id,phase='FINALIZATION',stage='audit_complete',model_count=len(summary),status_counts=dict(collections.Counter(x['status'] for x in summary)),interrupted=interrupted)
    if interrupted:raise SystemExit(130)
    if any(x['status'] in ('FAILED','INTERRUPTED') for x in summary):raise SystemExit(1)

def write_reports(folder,reg,pkg,sources,d):
    # Legacy report builder expects quoted evidence; derive exact text in Python, never from new LLM prose.
    report=copy.deepcopy(d);report['node_mappings']=mapping_list(reg,expected(pkg),sources)
    legacy.mapping_reports(folder,report,pkg,sources)
    rows=[{k:x.get(k,'') for k in ('source_id','role','decision','rationale','covering_source_id')} for x in d['source_decisions']];write_csv(folder/'source_decisions.csv',rows,['source_id','role','decision','rationale','covering_source_id'])
    cov=read(folder/'coverage.json');cov.update({'source_role_counts':dict(collections.Counter(x['role'] for x in d['source_decisions'])),'blocking_gaps':sum(g['materiality']=='BLOCKING' for g in d['gaps']),'nonblocking_gaps':sum(g['materiality']!='BLOCKING' for g in d['gaps']),'note':'Mapping coverage is structural, not proof of legal or behavioral correctness.'});dump(folder/'coverage.json',cov)

def verify_ready(folder,pkg,base,status):
    if status.get('review_policy')==three_level_mapping.POLICY:return three_level_mapping.verify_ready(sys.modules[__name__],folder,pkg,base,status)
    require(status.get('status')=='CANDIDATE_READY_FOR_HUMAN_APPROVAL','Not eligible for export')
    for file,key in [('candidate.json','candidate_sha256'),('sources.json','source_sha256'),('review.json','review_sha256'),('registry.json','registry_sha256')]:require(sha((folder/file).read_bytes())==status[key],'Audit file changed: '+file)
    require(sha((base/pkg['audit_only']['reference_model']['xml_path']).read_bytes())==status['reference_sha256'],'Reference changed');require(sha((base/'packages'/f"{pkg['model_id']}.json").read_bytes())==status['package_sha256'],'Package changed')
    d=read(folder/'candidate.json');sources=read(folder/'sources.json');reg=read(folder/'registry.json');
    if status.get('source_policy_sha256'):
        policy=scope362.Policy(ROOT/'source_policy_v362.json',base,ROOT/'national_review/external_catalog_v362_verified.json',read(base/'source_catalog.json'))
        require(policy.sha256==status['source_policy_sha256'],'Current source policy changed; run fresh audit')
        scopefile=folder/'source_scope.private.json';require(sha(scopefile.read_bytes())==status.get('source_scope_sha256'),'Source scope receipt changed')
        _,_,_,expected_scope=policy.scope(pkg['model_id'],pkg['audit_only']['initial_source_ids']);require(read(scopefile)==expected_scope and reg.get('source_scope_sha256')==runtime.digest(expected_scope),'Source scope mismatch')
        scope362.verify_used(expected_scope,sources,metadata_sources(pkg));require(not scope362.strict_source_blockers(d,sources),'Unverified or unaligned selected sources')
    require(candidate(reg,pkg,sources)==d and not validate_candidate(d,pkg,sources,reg),'Candidate/registry integrity or validation failure');review=validate_review(read(folder/'review.json'),pkg,sources);require(not blockers(d,review,sources,pkg["model_id"]),'Candidate has blockers')
    trace_file=folder/'semantic_trace.private.json';require(trace_file.is_file() and sha(trace_file.read_bytes())==status.get('semantic_trace_sha256'),'Semantic source trace changed or missing')
    trace=read(trace_file); saved=read(folder/'projection'/'interface_contract.json')
    if saved.get('policy') in (contract_v35.POLICY,contract_v351.POLICY):
        semantic_module=contract_v351 if saved.get('policy')==contract_v351.POLICY else contract_v35
        project={'legal_corpus.json':legal_projection(d,sources,pkg),'interface_contract.json':saved};require(not legal_projection_check(project['legal_corpus.json'],pkg) and semantic_module.verify(pkg,project,trace) and not semantic_module.blockers(trace),'Invalid semantic contract')
    else:
        project=projection(d,sources,pkg);require(not projection_check(project,pkg) and trace==contract_v34.build(pkg,d)[1],'Legacy semantic trace mismatch')
    require(not contract_blockers(project),'Incomplete output or input domain contract')
    require(set(status['projection_sha256'])==set(project),'Projection manifest mismatch')
    for name,obj in project.items():
        file=folder/'projection'/name;require(sha(file.read_bytes())==status['projection_sha256'][name] and read(file)==obj,'Reviewed projection changed: '+name)
    if status.get('review_policy')=='MODULAR_3.6' or status.get('modular_receipt_sha256'):
        require(bool(status.get('modular_receipt_sha256')),'Missing modular review receipts')
        modular_review.verify_receipts(folder,status,ROOT,sys.modules[__name__],pkg,sources,project,trace,review)
        require(status.get('approval_sha256')==modular_review.approval_sha(status),'Combined approval digest mismatch')
    elif (folder/'run_configuration.json').exists() and read(folder/'run_configuration.json').get('protocol')=='3.6':
        require(False,'Missing modular review receipts')
    return project

def export(a):
    base=Path(a.prepared);require(a.select in {p.stem for p in (base/'packages').glob('*.json')},'Unknown model');folder=Path(a.audit)/'audit'/a.select;pkg=read(base/'packages'/f'{a.select}.json');status=read(folder/'status.json');require(not getattr(a,'strict_v362',False) or bool(status.get('source_policy_sha256')),'Legacy audit has no bounded v3.6.2 source scope; run fresh audit');require(a.approve_sha==status.get('approval_sha256' if status.get('review_policy') in ('MODULAR_3.6',three_level_mapping.POLICY) else 'candidate_sha256'),'Explicit approval hash required: approval_sha256 for modular audit, candidate_sha256 for legacy audit');project=verify_ready(folder,pkg,base,status);out=Path(a.out)/a.select;require(not out.exists() or not any(out.iterdir()),'Use fresh export directory');out.mkdir(parents=True,exist_ok=True)
    # Copy exact reviewed bytes; no re-generation after human approval.
    for name in project:
        dest=out/name;tmp=dest.with_suffix(dest.suffix+'.tmp');tmp.write_bytes((folder/'projection'/name).read_bytes());tmp.replace(dest)
    import legal_complexity
    metrics,occurrences=legal_complexity.measure_model(a.select,project['legal_corpus.json']['provisions'],read(folder/'sources.json'),scope='APPROVED_CORPUS_UNCALIBRATED')
    private_out=Path(a.out)/'_audit_metrics'/a.select;dump(private_out/'complexity_metrics.json',metrics);dump(private_out/'complexity_occurrences.json',occurrences)
    if status.get('review_policy')==three_level_mapping.POLICY:
        dump(private_out/'model_classification.json',{'model_id':a.select,'model_class':status['model_class'],'approval_sha256':status['approval_sha256'],'adaptation_sha256':status['adaptation_sha256'],'adaptation_approved':status['model_class']=='ADAPTED','reference_exposure':status.get('reference_exposure'),'reference_behavior_input_count':status.get('reference_behavior_input_count'),'reference_scope_selection':status.get('reference_scope_selection'),'reachability_excluded_rule_count':status.get('reachability_excluded_rule_count'),'metrics':read(folder/'reference_adaptation_assessment.private.json')})
    if status.get('source_verification_receipt_sha256'):
        dump(private_out/'source_verification_receipt.json',read(folder/source_verification.RECEIPT))
    runtime.emit('EXPORT_COMPLETE',model_id=a.select,phase='FINALIZATION',stage='human_approved_export',engine='python',out=str(out),status='EXPORTED')
    print('Exported explicitly approved candidate:',out)

def finalize_sources(a):
    base=Path(a.prepared);out=Path(a.audit);require(out.is_dir(),'Audit directory missing')
    require(a.select in {p.stem for p in (base/'packages').glob('*.json')},'Unknown model')
    folder=out/'audit'/a.select;pkg=read(base/'packages'/f'{a.select}.json')
    with (out/'.run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        status=read(folder/'status.json');require(status['status']==source_verification.PENDING,'Only a completed provisional candidate can be finalized')
        require(a.provisional_sha==status['approval_sha256'],'Explicit provisional candidate digest required')
        three_level_mapping.verify_ready(sys.modules[__name__],folder,pkg,base,status,allow_provisional=True)
        queue=read(folder/source_verification.QUEUE);att=source_verification.validate_attestations(queue,read(Path(a.verification_file)))
        receipt={'queue_sha256':runtime.digest(queue),'attestations':att,'eligible_for_human_approval':True}
        dump(folder/source_verification.RECEIPT,receipt)
        status.update(status=source_verification.READY,pending_source_count=0,source_verification_receipt_sha256=sha((folder/source_verification.RECEIPT).read_bytes()))
        status['approval_sha256']=three_level_mapping.approval_sha(status)
        three_level_mapping.verify_ready(sys.modules[__name__],folder,pkg,base,status)
        dump(folder/'status.json',status)
        if (out/'run_summary.json').is_file():
            summary=read(out/'run_summary.json');summary=[status if x['model_id']==a.select else x for x in summary];dump(out/'run_summary.json',summary)
        queues=source_verification.pending_queues(out,read)
        dump(out/'source_verification_queue.json',source_verification.aggregate(queues))
        report=folder/'corpus_expansion.private.json'
        if report.is_file():
            obj=read(report);obj['status']=source_verification.READY;dump(report,obj)
            reports=[read(p) for p in out.glob('audit/*/corpus_expansion.private.json')]
            dump(out/'corpus_expansion_summary.private.json',corpus_expansion.aggregate(reports))
        classes=out/'model_classification_summary.private.json'
        if classes.is_file():
            obj=read(classes)
            for row in obj['models']:
                if row['model_id']==a.select:row['status']=source_verification.READY
            dump(classes,obj)
        runtime.emit('SOURCE_VERIFICATION_COMPLETE',phase='FINALIZATION',stage='finalize_sources',engine='python',**status)

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True);b=sub.add_parser('prepare');b.add_argument('--packages',required=True);b.add_argument('--graus',required=True);b.add_argument('--out',required=True);b.set_defaults(func=prepare)
    b=sub.add_parser('audit');b.add_argument('--prepared',required=True);b.add_argument('--out',required=True);b.add_argument('--select',action='append');b.add_argument('--external-sources',default=str(ROOT/'national_review/external_catalog_v362_verified.json'));b.add_argument('--source-policy',default=str(ROOT/'source_policy_v362.json'));b.add_argument('--external-seeds',help='Optional operator-selected per-model external article root IDs');b.add_argument('--seed-v311',help='Explicit mapping-only migration from v3.1.1 ZIP');b.add_argument('--mapping-replay-validate-only',action='store_true');b.add_argument('--mapping-replay-seed',help='Import a v4.3 mapping-only seed for fresh full review and bounded refinement');b.add_argument('--seed-audit',help='Optional v2 audit folder or ZIP; import only verified mappings');b.add_argument('--model',required=True);b.add_argument('--reviewer-model');b.add_argument('--dry-run',action='store_true');b.add_argument('--raw-xml',action='store_true');b.add_argument('--endpoint');b.add_argument('--reasoning-state',action=argparse.BooleanOptionalAction,default=False,help='Experimental opt-in only; default is independent stateless calls (no opaque history)');b.add_argument('--reasoning-context',choices=['auto','all_turns','current_turn'],default='auto');b.add_argument('--reasoning-state-max-bytes',type=int,default=650000);b.add_argument('--rounds',type=int,default=5,help='Unified legal review repair rounds');b.add_argument('--semantic-rounds',type=int,default=2,help='Additional semantic review repair rounds');b.add_argument('--validation-rounds',type=int,default=2);b.add_argument('--source-rounds',type=int,default=3,help='Unified retrieval rounds per model; assess returned sources even after budget exhausted');b.add_argument('--verbose-events',action='store_true',help='Print complete JSON events instead of compact progress (always saved to file)');b.add_argument('--adaptation-rounds',type=int,choices=range(6),default=5,help='Unified adaptation correction attempts; 0 permits only the initial proposal');b.add_argument('--keyword-rounds',type=int,choices=range(4),default=3,help='Deprecated compatibility argument; v4 uses --source-rounds for all retrieval types');b.add_argument('--mapping-chunk-rows',type=int,default=100);b.add_argument('--mapping-mode',choices=['auto','separate'],default='auto',help='Retained compatibility option: both modes pack only RULE/NODE targets' );b.add_argument('--mapping-chunk-targets',type=int,default=100,help='Maximum mapping records per call (further reduced by explicit completion budget)');b.add_argument('--timeout',type=int,default=900);b.add_argument('--max-completion-tokens',type=int);b.add_argument('--workers',type=int,default=8);b.add_argument('--rpm',type=int,default=0);b.add_argument('--tpm',type=int,default=0);b.add_argument('--bytes-per-token',type=float,default=2.5);b.add_argument('--retries',type=int,default=5);b.add_argument('--max-retry-wait',type=float,default=180);b.add_argument('--cache-mode',choices=['explicit','auto'],default='explicit');b.add_argument('--service-tier',choices=['default','flex'],default='default');b.add_argument('--reasoning-effort',help='Uniform override for all LLM operations (disables the stage-specific profile)');b.add_argument('--frontloaded-high-review',action='store_true',help='v4.5: first Adaptation Review uses High, all other requests Medium');b.add_argument('--reasoning-profile',help='Path to a complete operation-to-effort JSON profile; defaults to reasoning_profile.json in the registry-first audit');b.add_argument('--resume',dest='resume',action='store_true');b.add_argument('--no-resume',dest='resume',action='store_false');b.add_argument('--prices',default=str(ROOT/'prices_2026-11-25.json'));b.add_argument('--legacy-assembly',dest='three_level',action='store_false',help='Historical reproducibility only: restore v3.6.2 LLM Assembly workflow');b.set_defaults(func=audit,resume=True,three_level=True)
    b=sub.add_parser('usage');b.add_argument('--out',required=True);b.add_argument('--prices',default=str(ROOT/'prices_2026-11-25.json'));b.set_defaults(func=lambda a:runtime.summarize(a.out,dump,read,read(a.prices)));b=sub.add_parser('export');b.add_argument('--prepared',required=True);b.add_argument('--audit',required=True);b.add_argument('--select',required=True);b.add_argument('--approve-sha',required=True);b.add_argument('--out',required=True);b.set_defaults(func=export,strict_v362=True);b=sub.add_parser('finalize-sources');b.add_argument('--prepared',required=True);b.add_argument('--audit',required=True);b.add_argument('--select',required=True);b.add_argument('--verification-file',required=True);b.add_argument('--provisional-sha',required=True);b.set_defaults(func=finalize_sources);a=p.parse_args()
    require(min(getattr(a,'rounds',0),getattr(a,'validation_rounds',0),getattr(a,'source_rounds',0),getattr(a,'rpm',0),getattr(a,'tpm',0),getattr(a,'retries',0),getattr(a,'max_retry_wait',0))>=0 and min(getattr(a,'workers',1),getattr(a,'mapping_chunk_rows',1),getattr(a,'mapping_chunk_targets',1),getattr(a,'bytes_per_token',1))>0,'Invalid budgets/runtime options');a.func(a)
if __name__=='__main__':
    # v5 production CLI; shared historical helper functions remain importable.
    if len(sys.argv)>1 and sys.argv[1]=='--legacy-v411':
        raise SystemExit('Historical release not included; use its original archive.')
    elif len(sys.argv)>1 and sys.argv[1] in ('audit','export','finalize-sources','--help','-h'):
        from v50_runtime import main as main_v50
        main_v50(sys.argv[1:])
    else:main()
