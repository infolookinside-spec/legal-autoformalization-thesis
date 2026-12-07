#!/usr/bin/env python3
"""RGSA v2: reference-guided source audit with concurrent, resumable API execution. Linux, Python 3.10+."""
import argparse, collections, csv, hashlib, json, os, re, sys, time, urllib.request, urllib.error, zipfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import uuid
import runtime
import fcntl
from sttr_metadata_extractor import parse, local, kids, child, val
ROOT=Path(__file__).resolve().parent

def read(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def dump(p,x):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix(p.suffix+'.tmp');tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');tmp.replace(p)
def sha(b): return hashlib.sha256(b).hexdigest()
def norm(s): return ' '.join(s.split())
def require(ok,msg):
    if not ok: raise ValueError(msg)
def text(e): return norm(''.join(e.itertext())) if e is not None else ''
def ref(e): return e.get('href','').removeprefix('#')
def xml_index(raw):
    r=parse(raw);nodes=[];inputs=[]
    for i in kids(r,'inputData'):
        v=child(i,'variable');inputs.append({'id':i.get('id'),'name':i.get('name'),'type':v.get('typeRef') if v is not None else None})
    for d in kids(r,'decision'):
        ts=kids(d,'decisionTable');require(len(ts)==1,'Unsupported decision expression: '+d.get('name',''));t=ts[0];v=child(d,'variable')
        deps=[{'kind':local(x),'id':ref(x)} for ir in kids(d,'informationRequirement') for x in ir if local(x) in ('requiredDecision','requiredInput')]
        columns=[{'id':x.get('id'),'expression':val(child(x,'inputExpression'),'text') if child(x,'inputExpression') is not None else None,'type':child(x,'inputExpression').get('typeRef') if child(x,'inputExpression') is not None else None,'input_values':val(child(x,'inputValues'),'text') if child(x,'inputValues') is not None else None} for x in kids(t,'input')]
        outputs=[{'attributes':dict(x.attrib),'output_values':val(child(x,'outputValues'),'text') if child(x,'outputValues') is not None else None,'default':val(child(x,'defaultOutputEntry'),'text') if child(x,'defaultOutputEntry') is not None else None} for x in kids(t,'output')]
        rules=[{'id':x.get('id'),'when':[val(y,'text') for y in kids(x,'inputEntry')],'then':[val(y,'text') for y in kids(x,'outputEntry')],'annotations':[text(y) for y in x if local(y) not in ('inputEntry','outputEntry')]} for x in kids(t,'rule')]
        require(all(x['id'] and len(x['when'])==len(columns) and len(x['then'])==len(outputs) for x in rules),'Malformed rule '+d.get('id',''))
        nodes.append({'id':d.get('id'),'name':d.get('name'),'type':v.get('typeRef') if v is not None else None,'dependencies':deps,'table_id':t.get('id'),'hit_policy':t.get('hitPolicy','UNIQUE'),'aggregation':t.get('aggregation'),'columns':columns,'outputs':outputs,'rules':rules,'annotations':[text(x) for x in d if local(x)=='description']})
    ids=[x['id'] for x in inputs+nodes];require(len(set(ids))==len(ids) and all(ids),'Duplicate/missing node ID')
    require(all(dep['id'] in ids for n in nodes for dep in n['dependencies']),'Unresolved dependency')
    used={dep['id'] for n in nodes for dep in n['dependencies'] if dep['kind']=='requiredDecision'};tops=[n['id'] for n in nodes if n['id'] not in used]
    return {'inputs':inputs,'nodes':nodes,'terminal_ids':tops}

def catalog(raw,origin):
    r=parse(raw);out={}; parent={c:e for e in r.iter() for c in e};expr=next((text(x) for x in r.iter() if local(x)=='FRBRExpression'),None)
    kinds=('Artikel','Lid','Li','Begrip','Divisietekst','Divisie');digest=sha(raw)
    def own_content(e):
        # Keep the exact local text and lead-in, without concatenating child provisions.
        parts=[e.text or '']
        for c in e:
            if not (local(c) in kinds and c.get('wId')):
                parts.append(own_content(c))
            parts.append(c.tail or '')
        return ''.join(parts)
    for e in r.iter():
        if local(e) not in kinds or not e.get('wId'): continue
        sid=e.get('wId'); a=e;anc=[]
        while a in parent:
            a=parent[a]
            if a.get('wId'):anc.append(a.get('wId'))
        heading=child(e,'Kop');article=next((x for x in [sid]+anc if '__art_' in x and re.search(r'__art_[^_]+$',x)),None)
        out[sid]={'source_id':sid,'kind':local(e),'article_id':article,'parent_ids':anc,'heading':text(heading),'text':text(e),'origin':origin,'version':expr,'source_sha256':digest,'historical_status':'SOURCE_SNAPSHOT','refs':[{'text':text(x),'attributes':dict(x.attrib)} for x in e.iter() if local(x) in ('IntRef','ExtRef')]}
        own=norm(own_content(e))
        # A derived fragment ID, not a new legislative address. Text is unchanged except whitespace.
        if own and own!=out[sid]['text'] and local(e) in ('Artikel','Lid','Li','Divisietekst','Divisie'):
            fragment=sid+'__lead_in'
            out[fragment]={**out[sid],'source_id':fragment,'kind':'lead_in','text':own,'parent_ids':[sid]+anc,'derived_from':sid,'refs':[]}
    return out

def prepare(a):
    out=Path(a.out);base=Path(a.packages);base=base/'packages' if (base/'packages').is_dir() else base; candidates=sorted(base.glob('*.json'));unique={}
    for p in candidates:
        d=read(p);mid=d['model_id']
        if mid in unique:require(read(unique[mid])==d,'Conflicting duplicate package '+mid)
        else:unique[mid]=p
    packages=list(unique.values());require(packages,'No packages found');summary=[]
    with zipfile.ZipFile(a.graus) as z:
        legal=[n for n in z.namelist() if n.endswith('/raw_legal_data/consolidaties.xml')];require(len(legal)==1,'Missing legal XML');legal_raw=z.read(legal[0]);cat=catalog(legal_raw,legal[0]);dump(out/'source_catalog.json',cat);legal_dest=out/'legal_sources'/'consolidaties.xml';legal_dest.parent.mkdir(parents=True,exist_ok=True);legal_dest.write_bytes(legal_raw)
        for p in packages:
            d=read(p);mid=d['model_id'];raw=z.read(d['provenance']['source_file']);require(sha(raw)==d['provenance']['source_sha256'],'SHA mismatch '+mid);idx=xml_index(raw)
            require({x['id'] for x in idx['inputs']}=={x['input_id'] for x in d['interface_source_metadata']['inputs']},'Input IDs differ '+mid)
            require(len(idx['terminal_ids'])==1 and next(x for x in idx['nodes'] if x['id']==idx['terminal_ids'][0])['name']==d['interface_source_metadata']['output']['name'],'Top mismatch '+mid)
            dest=out/'reference_models'/f'{mid}.xml';dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
            d['schema_version']='2.0';d['audit_only']['reference_model']={'xml_path':str(dest.relative_to(out)),'sha256':sha(raw),'index':idx}
            initial=[x['source']['article_wid'] for x in d['initial_legal_corpus']];require(all(x in cat for x in initial),'Initial article missing from STOP snapshot '+mid)
            d['audit_only']['initial_source_ids']=initial;dump(out/'packages'/f'{mid}.json',d)
            summary.append({'model_id':mid,'nodes':len(idx['nodes']),'rules':sum(len(n['rules']) for n in idx['nodes']),'inputs':len(idx['inputs']),'sha256':sha(raw),'package_sha256':sha((out/'packages'/f'{mid}.json').read_bytes())})
    dump(out/'manifest.json',summary);stats={'models':len(summary),'nodes':sum(x['nodes'] for x in summary),'rules':sum(x['rules'] for x in summary),'inputs':sum(x['inputs'] for x in summary),'catalog_entries':len(cat),'articles':sum(v['kind']=='Artikel' for v in cat.values()),'source_catalog_sha256':sha((out/'source_catalog.json').read_bytes()),'legal_xml_sha256':sha(legal_raw),'status':'PREPARED_NOT_AUDITED'};dump(out/'preparation_summary.json',stats);print(json.dumps(stats,indent=2))

def call_llm(role,payload,a,log):
    return runtime.call(role,payload,a,log,ROOT,dump,read,require)

def metadata_sources(pkg):
    result={}
    for i in pkg['interface_source_metadata']['inputs']:
        for r in i['rules']:
            rid='STTR:'+r['rule_id'];fields=[r.get('question'),r.get('attachment_type'),r.get('explanation'),r.get('long_explanation'),r.get('constant_raw')]+[o.get('text') for o in r.get('options',[])];fields=[x for x in fields if isinstance(x,str) and x];result[rid]={'source_id':rid,'kind':'STTR','origin':pkg['provenance']['source_file'],'version':pkg['provenance']['source_sha256'],'historical_status':'REFERENCE_METADATA','text':'\n'.join(fields),'metadata':r}
    return result

def audit_view(pkg,raw=None):
    # The original XML is stored separately; the default LLM input contains the full indexed graph.
    p={k:pkg[k] for k in ('model_id','provenance','interface_source_metadata','audit_only')}
    p['audit_only']={k:v for k,v in pkg['audit_only'].items() if k!='reference_conditions'}
    if raw is not None:p['original_reference_xml']=raw.decode('utf-8-sig')
    return p

def validate(d,pkg,sources):
    require(d.get('model_id')==pkg['model_id'],'Wrong model_id');idx=pkg['audit_only']['reference_model']['index'];nodes={n['id']:n for n in idx['nodes']};expected={n['id']:{r['id'] for r in n['rules']} for n in idx['nodes']};seen={};valid_status={'LEGAL_SUPPORTED','ADMIN_SUPPORTED','TECHNICAL_CONVENTION','REFERENCE_DERIVED','CONFLICTING','UNRESOLVED'}
    for m in d['node_mappings']:
        nid=m['node_id'];require(nid in nodes and nid not in seen,'Invalid/duplicate node '+nid);seen[nid]=set();require(m['status'] in valid_status,'Invalid status');require(isinstance(m['rationale'],str) and m['rationale'],'Missing rationale');require(m['node_role'] in ('SUBSTANTIVE_LEGAL','ADMINISTRATIVE','APPLICABILITY','TECHNICAL','AGGREGATION','MIXED','UNRESOLVED'),'Invalid node role')
        for r in m['rule_mappings']:
            rid=r['rule_id'];require(rid in expected[nid] and rid not in seen[nid],'Invalid/duplicate rule '+rid);seen[nid].add(rid);require(r['status'] in valid_status,'Invalid rule status');require(isinstance(r.get('rationale'),str) and r['rationale'],'Missing rule rationale')
            ev=r['evidence'];require(isinstance(ev,list),'Invalid evidence')
            if r['status'] in ('LEGAL_SUPPORTED','ADMIN_SUPPORTED'):require(bool(ev),'Supported rule lacks evidence')
            if r['status']=='LEGAL_SUPPORTED':require(any(e['source_id'] in sources and sources[e['source_id']]['kind'] not in ('STTR','official_document') for e in ev),'Legal support needs legal evidence')
            if r['status']=='ADMIN_SUPPORTED':require(any(e['source_id'] in sources and sources[e['source_id']]['kind'] in ('STTR','official_document') for e in ev),'Administrative support needs administrative evidence')
            for e in ev:
                sid=e['source_id'];q=e['quote'];require(sid in sources and isinstance(q,str) and norm(q) and norm(q) in norm(sources[sid]['text']),'Unverified quote '+sid)
    require(seen==expected,'Incomplete node/rule coverage')
    inputs=d['io_specification']['inputs'];orig=pkg['interface_source_metadata']['inputs'];require(len(inputs)==len(orig) and {i['name']:i['type_ref'] for i in inputs}=={i['name']:i['type_ref'] for i in orig},'I/O mismatch');o=d['io_specification']['output'];require(all(o.get(k)==v for k,v in pkg['interface_source_metadata']['output'].items()),'Output mismatch')
    for i in inputs:require(all(k in i for k in ('definition','domain','null_meaning','source_refs')),'Missing I/O field');require(isinstance(i['definition'],str) and i['definition'] and isinstance(i['domain'],dict) and isinstance(i['source_refs'],list),'Invalid I/O field');require(set(i['domain'])<={'kind','values','nullable','fixed_value','unit','constraints','representation','notes'} and isinstance(i['domain'].get('kind'),str),'Invalid domain schema');require(i['domain'].get('values') is None or isinstance(i['domain']['values'],list),'Invalid semantic domain values');require(i['domain'].get('nullable') is None or type(i['domain']['nullable']) is bool,'Invalid nullable flag');require(all(s in sources for s in i['source_refs']),'Unknown I/O source')
    require(isinstance(o.get('definition'),str) and o['definition'],'Missing output definition')
    decisions=d['source_decisions'];require({x['source_id'] for x in decisions}==set(sources) and len(decisions)==len(sources),'Incomplete source decisions');require(all(x['decision'] in ('INCLUDE','EXCLUDE','CONTEXT','COVERED_BY_PARENT','UNRESOLVED') and isinstance(x.get('rationale'),str) and x['rationale'] for x in decisions),'Invalid source decision');selected={x['source_id'] for x in decisions if x['decision'] in ('INCLUDE','CONTEXT')}
    for x in decisions:
        sid=x['source_id']
        if x['decision']=='COVERED_BY_PARENT':require(x.get('covering_source_id') in selected and x.get('covering_source_id') in sources[sid].get('parent_ids',[]) and sources[x['covering_source_id']]['kind']!='lead_in','Invalid covering source '+sid)
        if sid in selected and sources[sid]['kind']!='STTR':require(not any(parent in selected and sources[parent]['kind']!='lead_in' for parent in sources[sid].get('parent_ids',[])),'Overlapping selected legal sources '+sid)
    for x in d['administrative_requirements']:
        require(x['source_type'] in ('official_sttr','official_document','reference_derived','technical_convention'),'Unknown requirement origin');require(isinstance(x.get('text'),str) and x['text'] and isinstance(x.get('source_refs'),list),'Malformed administrative requirement');require(all(s in sources for s in x['source_refs']),'Unknown requirement source');require(x['source_type'] in ('reference_derived','technical_convention') or bool(x['source_refs']),'Official requirement without source')
        if x['source_type']=='official_sttr':require(any(sources[s]['kind']=='STTR' for s in x['source_refs']),'STTR requirement lacks STTR source')
        if x['source_type']=='official_document':require(any(sources[s]['kind']=='official_document' for s in x['source_refs']),'Official requirement lacks document source')
    require(isinstance(d.get('scope_assumptions'),list),'Missing scope assumptions');require(isinstance(d.get('historical_alignment'),str) and d['historical_alignment'] in ('ALIGNED_WITH_REFERENCE_SNAPSHOT','PARTIAL','UNRESOLVED'),'Invalid historical alignment')
    # No status of SUPPORT is sufficient by itself; evidence must survive source selection.
    retained=selected|{x['source_id'] for x in decisions if x['decision']=='COVERED_BY_PARENT'}
    for m in d['node_mappings']:
        for r in m['rule_mappings']:
            if r['status'] in ('LEGAL_SUPPORTED','ADMIN_SUPPORTED'):require(any(e['source_id'] in retained for e in r['evidence']),'Supported rule relies only on excluded sources')
    for x in inputs+d['administrative_requirements']:
        require(set(x['source_refs'])<=retained,'I/O or admin refers to excluded source')
    for x in d['scope_assumptions']:
        require(isinstance(x.get('text'),str) and x['text'] and x.get('source_type') in ('legal_source','official_sttr','official_document','reference_derived','technical_convention') and isinstance(x.get('source_refs'),list) and set(x['source_refs'])<=retained,'Invalid scope assumption')
        require(x['source_type'] in ('reference_derived','technical_convention') or x['source_refs'],'Scope assumption has no evidence')
    require(d['single_du_eligibility'] in ('ELIGIBLE','INELIGIBLE','UNRESOLVED'),'Invalid eligibility');require(isinstance(d.get('single_du_rationale'),str) and d['single_du_rationale'],'Missing eligibility rationale');require(isinstance(d['gaps'],list) and isinstance(d['source_requests'],list),'Missing gaps/requests')
    for req in d['source_requests']:require(isinstance(req.get('source_ids',[]),list) and isinstance(req.get('query'),str) and isinstance(req.get('document'),str) and isinstance(req.get('reason'),str),'Malformed source request')
    # Basic leakage screen on generated prose only; cannot guarantee semantic independence.
    prose=[x['definition'] for x in inputs]+[json.dumps(x['domain'],ensure_ascii=False) for x in inputs]+[str(x['null_meaning']) for x in inputs]+[o['definition']]+[x['text'] for x in d['administrative_requirements']+d['scope_assumptions']]
    internal_ids=set(expected)|{rid for ids in expected.values() for rid in ids};generated='\n'.join(prose)
    require(not any(i in generated for i in internal_ids),'Internal decision/rule ID in proposed prompt')
    require(not re.search(r'\b(?:not|contains)\s*\(\s*(?:null|[\"\'])',generated,re.I),'Executable condition in proposed prompt')
    return True

def write_csv(path, rows, fields):
    with Path(path).open('w', encoding='utf-8-sig', newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)

def mapping_reports(folder,d,pkg,sources):
    nodes={n['id']:n for n in pkg['audit_only']['reference_model']['index']['nodes']}
    rows=[]
    for m in d['node_mappings']:
        for r in m['rule_mappings']:
            for e in r['evidence'] or [{'source_id':'','quote':''}]:
                sid=e['source_id'];rows.append({'model_id':pkg['model_id'],'node_id':m['node_id'],'node_name':nodes[m['node_id']]['name'],'node_role':m['node_role'],'node_status':m['status'],'rule_id':r['rule_id'],'rule_status':r['status'],'source_id':sid,'source_kind':sources[sid]['kind'] if sid else '', 'source_quote':e['quote'],'rationale':r['rationale']})
    fields=['model_id','node_id','node_name','node_role','node_status','rule_id','rule_status','source_id','source_kind','source_quote','rationale']
    write_csv(folder/'node_rule_source_map.csv',rows,fields)
    write_csv(folder/'source_to_rule_map.csv',sorted((x for x in rows if x['source_id']),key=lambda x:(x['source_id'],x['node_id'],x['rule_id'])),fields)
    write_csv(folder/'source_decisions.csv',[{k:x.get(k,'') for k in ('source_id','decision','rationale','covering_source_id')} for x in d['source_decisions']],['source_id','decision','rationale','covering_source_id'])
    dump(folder/'coverage.json',{'nodes':len(d['node_mappings']),'rules':sum(len(m['rule_mappings']) for m in d['node_mappings']),'rule_status_counts':dict(collections.Counter(r['status'] for m in d['node_mappings'] for r in m['rule_mappings'])),'source_decision_counts':dict(collections.Counter(x['decision'] for x in d['source_decisions'])),'reconstructed_requirements':sum(x['source_type']=='reference_derived' for x in d['administrative_requirements']),'unresolved_gaps':len(d['gaps']),'historical_alignment':d['historical_alignment'],'single_du_eligibility':d['single_du_eligibility'],'note':'Coverage of mapped rows is structural, not proof of legal or behavioral correctness.'})

def resolve(requests,cat,current,external):
    found={};missing=[]
    for req in requests:
        ids=req.get('source_ids',[]);q=req.get('query','');matches=[cat[s] for s in ids if s in cat]+[external[s] for s in ids if s in external]
        if not matches and q:
            # Conservative exact article-number matching; no guessed fuzzy matches.
            nums=re.findall(r'(?<!\d)\d+\.\d+(?!\d)',q);matches=[v for v in cat.values() if v['kind']=='Artikel' and any(re.search(r'__art_'+re.escape(n)+r'$',v['source_id']) for n in nums)] if req.get('document')=='local_omgevingsplan' else []
        if not matches:missing.append(req);continue
        for s in matches:
            found[s['source_id']]=s
            if s['source_id'] in cat:
                for k,v in cat.items():
                    if k.startswith(s['source_id']+'__'):found[k]=v
    return {k:v for k,v in found.items() if k not in current},missing

def audit(a):
    base=Path(a.prepared);stats=read(base/'preparation_summary.json');require(sha((base/'source_catalog.json').read_bytes())==stats['source_catalog_sha256'],'Catalog checksum mismatch');require(sha((base/'legal_sources'/'consolidaties.xml').read_bytes())==stats['legal_xml_sha256'],'Legal XML checksum mismatch');cat=read(base/'source_catalog.json');manifest={x['model_id']:x for x in read(base/'manifest.json')};external=read(a.external_sources) if a.external_sources else {};require(isinstance(external,dict),'External source catalog must be object')
    for k,v in external.items():require(k==v['source_id'] and all(v.get(f) for f in ('text','origin','version','historical_status')) and v.get('kind') in ('Artikel','Lid','Li','Begrip','external_legal','official_document') and k not in cat,'Bad external source '+k)
    paths=sorted((base/'packages').glob('*.json'));paths=[p for p in paths if not a.select or p.stem in a.select];require(paths and (not a.select or len(paths)==len(set(a.select))),'Missing selected model');out=Path(a.out);summary=[]
    prices=read(a.prices) if getattr(a,"prices",None) else None
    a.run_id=uuid.uuid4().hex
    a.limiter=runtime.Limiter(getattr(a,"rpm",0),getattr(a,"tpm",0))
    def process(p):
        summary=[]
        pkg=read(p);mid=pkg['model_id'];folder=out/'audit'/mid;folder.mkdir(parents=True,exist_ok=True)
        dump(folder/'status.json',{'status':'RUNNING'});dump(folder/'run_configuration.json',{'auditor_model':a.model,'reviewer_model':a.reviewer_model or a.model,'rounds':a.rounds,'endpoint':a.endpoint,'raw_xml':a.raw_xml,'dry_run':a.dry_run,'prompt_sha256':{role:sha((ROOT/'prompts'/f'{role}.txt').read_bytes()) for role in ('common','auditor','reviewer')},'run_id':a.run_id,'pipeline_sha256':sha(Path(__file__).read_bytes()),'runtime_sha256':sha((ROOT/'runtime.py').read_bytes()),'workers':getattr(a,'workers',1),'rpm':getattr(a,'rpm',0),'tpm':getattr(a,'tpm',0),'service_tier':getattr(a,'service_tier','default'),'cache_mode':getattr(a,'cache_mode','explicit'),'reasoning_effort':getattr(a,'reasoning_effort',None),'max_completion_tokens':a.max_completion_tokens})
        try:
            require(sha(p.read_bytes())==manifest[mid]['package_sha256'],'Prepared package checksum mismatch');raw=(base/pkg['audit_only']['reference_model']['xml_path']).read_bytes();require(sha(raw)==pkg['audit_only']['reference_model']['sha256'],'Reference checksum mismatch');require(xml_index(raw)==pkg['audit_only']['reference_model']['index'],'Stored index differs from XML')
            initial=pkg['audit_only']['initial_source_ids'];sources={k:v for k,v in cat.items() if any(k==s or k.startswith(s+'__') for s in initial)};sources.update(metadata_sources(pkg));initial_source_ids=sorted(sources);history=[];review=None;draft=None;unresolved=[]
            view=audit_view(pkg,raw if a.raw_xml else None)
            # Full local catalog is available for deterministic retrieval. The model sees a compact lookup index.
            catalog_index=[{'source_id':k,'heading':v['heading'],'term_preview':v['text'][:160] if v['kind']=='Begrip' else None} for k,v in cat.items() if v['kind'] in ('Artikel','Begrip')]
            external_index=[{'source_id':k,'origin':v['origin'],'version':v['version']} for k,v in external.items()]
            for roundno in range(a.rounds+1):
                payload={'model':view,'source_records':sources,'catalog_index':catalog_index,'external_index':external_index,'previous_feedback':history[-1:],'previous_candidate':draft,'_initial_source_ids':initial_source_ids}
                if a.dry_run:
                    dump(folder/'dry_run_payload.json',payload);body=runtime.body_for('auditor',payload,a,ROOT);dump(folder/'dry_run_request.json',body);dump(folder/'status.json',{'status':'DRY_RUN_NOT_AUDITED'});summary.append({'model_id':mid,'status':'DRY_RUN_NOT_AUDITED','payload_chars':len(json.dumps(payload,ensure_ascii=False)),'estimated_rate_limit_tokens':runtime.reservation(body,a)});break
                dump(folder/'status.json',{'status':'RUNNING','phase':'AUDIT' if roundno==0 else 'RECONSTRUCT_OR_REPAIR','round':roundno})
                draft=call_llm('auditor',payload,a,folder/f'auditor_{roundno}')
                try:validate(draft,pkg,sources)
                except (ValueError,KeyError,TypeError) as e:
                    history.append({'validation_error':str(e)});dump(folder/'history.json',history)
                    if roundno==a.rounds:raise
                    continue
                dump(folder/'candidate.json',draft)
                added,unresolved=resolve(draft['source_requests'],cat,sources,external)
                if added and roundno<a.rounds:
                    sources.update(added);history.append({'added_sources':list(added),'unresolved_requests':unresolved});dump(folder/'history.json',history);continue
                # Reviewer sees the same evidence and candidate, not prior model-generated reasoning.
                dump(folder/'status.json',{'status':'RUNNING','phase':'REVIEW','round':roundno})
                review=call_llm('reviewer',{'model':view,'source_records':sources,'catalog_index':catalog_index,'external_index':external_index,'_initial_source_ids':initial_source_ids,'candidate':draft,'unresolved_requests':unresolved,'unretrieved_sources':list(added)},a,folder/f'reviewer_{roundno}');require(review.get('verdict') in ('PASS','REVISE','BLOCK') and isinstance(review.get('issues'),list),'Invalid reviewer output');dump(folder/'review.json',review)
                history.append({'review':review,'unresolved_requests':unresolved,'unretrieved_sources':list(added)});dump(folder/'history.json',history)
                if review['verdict']=='PASS' or roundno==a.rounds:break
                sources.update(added)
            if a.dry_run:
                print(json.dumps(summary[-1],ensure_ascii=False),flush=True);return summary[-1]
            dump(folder/'sources.json',sources);dump(folder/'history.json',history);mapping_reports(folder,draft,pkg,sources);dump(folder/'pending_source_requests.json',{'requests':draft['source_requests'],'unresolved':unresolved,'unretrieved_source_ids':list(added)})
            blocked=bool(draft['gaps'] or draft['source_requests'] or unresolved or added or any(r['status'] in ('UNRESOLVED','CONFLICTING') for m in draft['node_mappings'] for r in m['rule_mappings']) or any(m['status'] in ('UNRESOLVED','CONFLICTING') for m in draft['node_mappings']) or any(x['decision']=='UNRESOLVED' for x in draft['source_decisions']) or draft['single_du_eligibility']!='ELIGIBLE' or draft['historical_alignment']!='ALIGNED_WITH_REFERENCE_SNAPSHOT' or review['verdict']!='PASS' or review['issues'])
            status='REVIEW_REQUIRED' if blocked else 'CANDIDATE_READY_FOR_HUMAN_APPROVAL';dump(folder/'status.json',{'status':status,'candidate_sha256':sha((folder/'candidate.json').read_bytes()),'source_sha256':sha((folder/'sources.json').read_bytes()),'reference_sha256':sha(raw),'package_sha256':sha(p.read_bytes()),'review_sha256':sha((folder/'review.json').read_bytes()),'legal_expert_validation':False});summary.append({'model_id':mid,'status':status})
        except Exception as e:
            failure='INTERRUPTED' if isinstance(e,InterruptedError) else 'FAILED'
            dump(folder/'status.json',{'status':failure});dump(folder/'error.json',{'error':str(e)});summary.append({'model_id':mid,'status':failure,'error':str(e)})
        print(json.dumps(summary[-1],ensure_ascii=False),flush=True)
        return summary[-1]
    out.mkdir(parents=True,exist_ok=True)
    with (out/".run.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        interrupted=False
        with ThreadPoolExecutor(max_workers=getattr(a,"workers",1)) as pool:
            futures=[pool.submit(process,p) for p in paths]
            try:
                for future in as_completed(futures):
                    summary.append(future.result());dump(out/'run_summary.json',sorted(summary,key=lambda x:x['model_id']))
            except KeyboardInterrupt:
                interrupted=True;a.limiter.stop()
                for future in futures:future.cancel()
                print('Interrupted: queued work cancelled; active HTTP requests may still finish and save checkpoints.',file=sys.stderr,flush=True)
        if interrupted:
            summary=[f.result() for f in futures if f.done() and not f.cancelled() and f.exception() is None]
        summary.sort(key=lambda x:x['model_id'])
        dump(out/"run_summary.json",summary)
        runtime.summarize(out,dump,read,prices,a.run_id)
    if interrupted:sys.exit(130)
    if any(x['status'] in ('FAILED','INTERRUPTED') for x in summary):sys.exit(1)

def export(a):
    base=Path(a.prepared);require(a.select in {p.stem for p in (base/'packages').glob('*.json')},'Unknown model');folder=Path(a.audit)/'audit'/a.select;pkg=read(base/'packages'/f'{a.select}.json');status=read(folder/'status.json');require(status['status']=='CANDIDATE_READY_FOR_HUMAN_APPROVAL','Not eligible for export');require(a.approve_sha==status['candidate_sha256'],'Explicit candidate hash approval required')
    for file,key in [('candidate.json','candidate_sha256'),('sources.json','source_sha256'),('review.json','review_sha256')]:require(sha((folder/file).read_bytes())==status[key],'Audit file changed: '+file)
    require(sha((base/pkg['audit_only']['reference_model']['xml_path']).read_bytes())==status['reference_sha256'],'Reference changed');require(sha((base/'packages'/f'{a.select}.json').read_bytes())==status['package_sha256'],'Package changed');d=read(folder/'candidate.json');sources=read(folder/'sources.json');validate(d,pkg,sources);out=Path(a.out)/a.select
    selected=[sources[x['source_id']] for x in d['source_decisions'] if x['decision'] in ('INCLUDE','CONTEXT') and sources[x['source_id']]['kind'] not in ('STTR','official_document')]
    # Export only fixed whitelisted fields; no node mappings, test domains, rationale, or reference structure.
    legal=[{k:v[k] for k in ('source_id','kind','text','origin','version','historical_status')} for v in selected]
    aliases={x['source_id']:x['covering_source_id'] for x in d['source_decisions'] if x['decision']=='COVERED_BY_PARENT'}
    admin=[{k:x[k] for k in ('text','source_type','source_refs')} for x in d['administrative_requirements']];scope=[{k:x[k] for k in ('text','source_type','source_refs')} for x in d['scope_assumptions']]
    ios={'inputs':[{k:i[k] for k in ('name','type_ref','definition','domain','null_meaning','source_refs')} for i in d['io_specification']['inputs']],'output':{k:d['io_specification']['output'][k] for k in ('name','type_ref','output_shape','definition')}}
    for x in admin+scope+ios['inputs']:x['source_refs']=list(dict.fromkeys(aliases.get(k,k) for k in x['source_refs']))
    # Keep official source quotes for auditability, not internal metadata trees.
    admin_sources=[{'source_id':k,'text':v['text'],'origin':v['origin'],'version':v['version']} for k,v in sources.items() if v['kind'] in ('STTR','official_document') and (any(k in x['source_refs'] for x in admin+scope+ios['inputs']) or any(x['source_id']==k and x['decision'] in ('INCLUDE','CONTEXT') for x in d['source_decisions']))]
    dump(out/'legal_corpus.json',{'model_id':a.select,'provisions':legal});dump(out/'administrative_context.json',{'model_id':a.select,'requirements':admin,'scope_assumptions':scope,'source_records':admin_sources});dump(out/'io_specification.json',{'model_id':a.select,**ios});print('Exported explicitly approved candidate:',out)

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True);b=sub.add_parser('prepare');b.add_argument('--packages',required=True);b.add_argument('--graus',required=True);b.add_argument('--out',required=True);b.set_defaults(func=prepare)
    b=sub.add_parser('audit');b.add_argument('--prepared',required=True);b.add_argument('--out',required=True);b.add_argument('--select',action='append');b.add_argument('--external-sources');b.add_argument('--model',required=True);b.add_argument('--reviewer-model');b.add_argument('--dry-run',action='store_true');b.add_argument('--raw-xml',action='store_true');b.add_argument('--endpoint',default='https://api.openai.com/v1/chat/completions');b.add_argument('--rounds',type=int,default=2);b.add_argument('--timeout',type=int,default=900);b.add_argument('--max-completion-tokens',type=int);b.add_argument('--workers',type=int,default=8);b.add_argument('--rpm',type=int,default=0);b.add_argument('--tpm',type=int,default=0);b.add_argument('--bytes-per-token',type=float,default=2.5);b.add_argument('--retries',type=int,default=5);b.add_argument('--max-retry-wait',type=float,default=180);b.add_argument('--cache-mode',choices=['explicit','auto'],default='explicit');b.add_argument('--service-tier',choices=['default','flex'],default='default');b.add_argument('--reasoning-effort');b.add_argument('--resume',dest='resume',action='store_true');b.add_argument('--no-resume',dest='resume',action='store_false');b.add_argument('--prices',default=str(ROOT/'prices_2026-11-25.json'));b.set_defaults(func=audit,resume=True)
    b=sub.add_parser('usage');b.add_argument('--out',required=True);b.add_argument('--prices',default=str(ROOT/'prices_2026-11-25.json'));b.set_defaults(func=lambda a:runtime.summarize(a.out,dump,read,read(a.prices)));b=sub.add_parser('export');b.add_argument('--prepared',required=True);b.add_argument('--audit',required=True);b.add_argument('--select',required=True);b.add_argument('--approve-sha',required=True);b.add_argument('--out',required=True);b.set_defaults(func=export);a=p.parse_args();require(getattr(a,'rounds',0)>=0,'rounds must be nonnegative');require(getattr(a,'workers',1)>0 and getattr(a,'bytes_per_token',1)>0 and min(getattr(a,'rpm',0),getattr(a,'tpm',0),getattr(a,'retries',0),getattr(a,'max_retry_wait',0))>=0,'Invalid runtime limits');a.func(a)
if __name__=='__main__':main()
