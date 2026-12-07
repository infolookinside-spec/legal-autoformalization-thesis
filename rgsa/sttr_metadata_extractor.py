#!/usr/bin/env python3
"""Extract interface metadata, never executable decision rules. Python 3.9+."""
import argparse, csv, hashlib, json, re, zipfile
from pathlib import Path, PurePosixPath
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

def local(e): return e.tag.rsplit('}',1)[-1]
def kids(e,n): return [x for x in e if local(x)==n]
def child(e,n): return next(iter(kids(e,n)),None)
def val(e,n):
    x=child(e,n)
    return ''.join(x.itertext()).strip() if x is not None else None

def tree(e):
    # Preserve all metadata fields, multiplicity, attributes and original text.
    return {'tag':local(e),'attributes':dict(e.attrib),'text':(e.text or '').strip() or None,'children':[tree(x) for x in e]}

def records(path):
    p=Path(path)
    if p.is_dir():
        for x in sorted(p.rglob('*')):
            if x.is_file() and x.suffix.lower()=='.xml': yield str(x.relative_to(p)),x.read_bytes()
    elif zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            for n in sorted(z.namelist()):
                if n.lower().endswith('.xml'): yield n,z.read(n)
    else: yield p.name,p.read_bytes()

def canonical(name):
    name=re.sub(r' gecomprimeerd$','',Path(name).stem,flags=re.I)
    for a,b in [('Conclusie - ','Outcome - '),('IV Vergunning - ','SR Permit - '),('IV Melding - ','SR Notification - '),('IV Ongewoon Voorval - ','SR Notification Ongewoon Voorval - ')]:
        if name.startswith(a): return b+name[len(a):]
    return name

def parse(b):
    # Expat rejects the unresolved OIN namespace template. Replace it ONLY in xmlns declarations.
    b=re.sub(rb'(xmlns(?::[\w.-]+)?\s*=\s*[\"\'])([^\"\']*\$\{oin\}[^\"\']*)([\"\'])',lambda m:m[1]+m[2].replace(b'${oin}',b'OIN_PLACEHOLDER')+m[3],b)
    return ET.fromstring(b)

def extract(n,b):
    r=parse(b)
    if local(r)!='definitions': return None
    rules=defaultdict(list)
    groups=defaultdict(list)
    for e in r.iter():
        if local(e)=='uitvoeringsregel': rules[e.get('id')].append(e)
        elif local(e)=='regelgroep': groups[e.get('id')].append(e)
    inputs=[]
    for i in kids(r,'inputData'):
        v=child(i,'variable'); refs=[e.get('href','') for e in i.iter() if local(e)=='uitvoeringsregelRef']; found=[]; issues=[]
        if not refs: issues.append('NO_RULE_REFERENCE')
        for href in refs:
            rid=href.removeprefix('#')
            matches=rules.get(rid,[])
            if len(matches)!=1: issues.append('UNRESOLVED_OR_AMBIGUOUS_RULE:'+href); continue
            e=matches[0]; q=child(e,'vraag'); a=child(e,'bijlage'); c=child(e,'vasteWaarde'); t=child(e,'uitvoeringsregelToelichting'); gr=child(e,'regelgroepRef'); opts=child(q,'opties') if q is not None else None
            group_id=gr.get('href','').removeprefix('#') if gr is not None else None
            kinds=[local(x) for x in e if local(x) in {'vraag','bijlage','vasteWaarde','vasteWaardeVoorbehoud','implicietAntwoord','geoVerwijzing'}]
            if not kinds: issues.append('UNCLASSIFIED_RULE:'+rid)
            found.append({'rule_id':rid,'kinds':kinds,'question':val(q,'vraagTekst') if q is not None else None,'administrative_type':val(q,'gegevensType') if q is not None else (val(c,'gegevensType') if c is not None else None),'selection_type':val(opts,'optieType') if opts is not None else None,'options':[{'id':val(o,'sequenceId'),'text':val(o,'optieText')} for o in kids(opts,'optie')] if opts is not None else [],'attachment_type':val(a,'bijlageType') if a is not None else None,'constant_raw':val(c,'waarde') if c is not None else None,'explanation':val(t,'toelichting') if t is not None else None,'long_explanation':val(t,'langeToelichting') if t is not None else None,'group_id':group_id,'group_name':val(groups[group_id][0],'naam') if len(groups.get(group_id,[]))==1 else None,'metadata':tree(e)})
        inputs.append({'input_id':i.get('id'),'name':i.get('name'),'variable_name':v.get('name') if v is not None else None,'type_ref':v.get('typeRef') if v is not None else None,'rule_refs':refs,'rules':found,'issues':issues})
    # Identify terminal decisions, not their logic or intermediate nodes.
    decisions=kids(r,'decision'); referenced={e.get('href','').removeprefix('#') for d in decisions for e in d.iter() if local(e)=='requiredDecision'}
    outputs=[]
    for d in decisions:
        if d.get('id') not in referenced:
            v=child(d,'variable'); outputs.append({'name':d.get('name'),'type_ref':v.get('typeRef') if v is not None else None})
    return {'model_id':canonical(PurePosixPath(n).name),'source_file':n,'sha256':hashlib.sha256(b).hexdigest(),'definition_id':r.get('id'),'inputs':inputs,'outputs':outputs}

def load(path,graus=False):
    models=defaultdict(list); errors=[]
    for n,b in records(path):
        if graus and zipfile.is_zipfile(path) and 'source_models' not in PurePosixPath(n).parts: continue
        if not re.match(r'^(Outcome|SR |Conclusie|IV )',PurePosixPath(n).name,re.I): continue
        try:
            m=extract(n,b)
            if m is not None: models[m['model_id']].append(m)
        except Exception as e: errors.append({'source_file':n,'error':str(e)})
    return models,errors

def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('--graus',required=True,help='Graus ZIP or source_models directory'); ap.add_argument('--sttr',help='Optional official STTR ZIP or extracted directory'); ap.add_argument('--models',help='Optional models_81.csv with model_id column'); ap.add_argument('--out',default='sttr_metadata'); args=ap.parse_args()
    g,errors=load(args.graus,True); s,se=load(args.sttr) if args.sttr else ({},[])
    wanted=sorted(g) if not args.models else [r['model_id'] for r in csv.DictReader(open(args.models,encoding='utf-8-sig'))]
    out=Path(args.out); out.mkdir(parents=True,exist_ok=True); report=[]; result=[]; flat=[]
    for name in wanted:
        candidates=g.get(name,[])
        if len(candidates)!=1: report.append({'model_id':name,'status':'MISSING_OR_AMBIGUOUS_GRAUS','inputs':0,'linked':0,'official_status':'NOT_CHECKED'}); continue
        m=candidates[0]; official=s.get(name,[]); linked=sum(bool(i['rules']) and not i['issues'] for i in m['inputs']); total=len(m['inputs'])
        official_status='NOT_REQUESTED' if not args.sttr else 'MISSING_OR_AMBIGUOUS'
        if len(official)==1:
            # Exact match of input identity, type, and extracted metadata; NOT behavioral equivalence.
            def sig(x): return sorted([(i['name'],json.dumps(i,sort_keys=True,ensure_ascii=False)) for i in x['inputs']])
            official_status='METADATA_MATCH' if sig(m)==sig(official[0]) else 'METADATA_DIFFERS'
            m['official_source_file']=official[0]['source_file']; m['official_sha256']=official[0]['sha256']
        m['official_status']=official_status
        report.append({'model_id':name,'status':'ALL_LINKED' if linked==total else 'PARTIAL','inputs':total,'linked':linked,'official_status':official_status})
        result.append(m)
        for i in m['inputs']:
            for rule in i['rules'] or [{}]:
                flat.append({'model_id':name,'input_name':i['name'],'type_ref':i['type_ref'],'rule_id':rule.get('rule_id'),'kinds':';'.join(rule.get('kinds',[])),'question':rule.get('question'),'administrative_type':rule.get('administrative_type'),'selection_type':rule.get('selection_type'),'options_json':json.dumps(rule.get('options',[]),ensure_ascii=False),'attachment_type':rule.get('attachment_type'),'constant_raw':rule.get('constant_raw'),'explanation':rule.get('explanation'),'long_explanation':rule.get('long_explanation'),'issues':';'.join(i['issues'])})
    def dump(n,x): (out/n).write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')
    def write(n,rows):
        if rows:
            with (out/n).open('w',encoding='utf-8-sig',newline='') as f: w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    dump('metadata.json',result); write('inputs.csv',flat); write('coverage.csv',report)
    summary={'requested_models':len(wanted),'extracted_models':len(result),'status_counts':dict(Counter(r['status'] for r in report)),'inputs':sum(r['inputs'] for r in report),'linked_inputs':sum(r['linked'] for r in report),'official_status_counts':dict(Counter(r['official_status'] for r in report)),'parse_errors':errors+se}
    dump('summary.json',summary); print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__': main()
