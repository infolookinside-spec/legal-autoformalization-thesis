"""RGSA v2: reference-guided source audit with concurrent, resumable API execution. Linux, Python 3.10+."""

import csv, hashlib, json, re, zipfile
from pathlib import Path
from sttr_metadata_extractor import parse, local, kids, child, val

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


def write_csv(path, rows, fields):
    with Path(path).open('w', encoding='utf-8-sig', newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)


def main():
    import argparse
    p = argparse.ArgumentParser(description="Prepare Graus source and reference packages")
    p.add_argument('--graus', required=True)
    p.add_argument('--packages', required=True)
    p.add_argument('--out', required=True)
    prepare(p.parse_args())

if __name__ == '__main__':
    main()
