#!/usr/bin/env python3
"""Source-only complexity candidate counts (RGSA). No LLM, DMN, or gold outputs used.
All offsets are into the exact provision text. Review/freeze counting rules on dev first.
"""
import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

RULESET = 'nl-source-complexity-candidates-0.1'
NUMBER = r'\d+(?:[.:]\d+)*[a-z]?(?:\.\d+)*'
ROMAN = r'[IVXLCDM]+'
STRUCTURE = r'artikel(?:en)?|paragra(?:af|fen)|hoofdstuk(?:ken)?|bijlage(?:n)?|tabel(?:len)?|afdeling(?:en)?|§'
ORDINAL = r'eerste|tweede|derde|vierde|vijfde|zesde|zevende|achtste|negende|tiende|elfde|twaalfde|vorige|volgende|laatste|voorafgaande|bovenstaande|onderstaande'
ORD_LIST = rf'(?:{ORDINAL})(?:\s*(?:,|en|of|tot en met)\s*(?:{ORDINAL}))*'
PIN = rf'(?:(?:het\s+|de\s+)?{ORD_LIST}\s+(?:lid|leden)|aanhef|(?:onder(?:deel|delen)?|onder)\s+(?:[a-z]|\d+°?)(?=\s|[,.;)]|$)(?:\s*(?:,|en|of|tot en met)\s*(?:[a-z]|\d+°?)(?=\s|[,.;)]|$))*)'
# Case insensitive for Dutch labels; roman targets accepted only for non-article kinds.
START = re.compile(rf'(?<!\w)(?P<kind>{STRUCTURE})\s+(?P<number>{NUMBER}|{ROMAN})(?![\w.](?=\w))',re.I)
MORE = re.compile(rf'\s*(?P<sep>,\s*(?:(?:en|of)\s+)?|\s+(?:en|of|tot en met|in samenhang met|jo\.)\s+)(?:(?P<kind>{STRUCTURE})\s+)?(?P<number>{NUMBER}|{ROMAN})(?![\w.](?=\w))',re.I)
PIN_RE = re.compile(rf'\s*(?:,\s*|\s+en\s+|\s+of\s+)?{PIN}',re.I)
CTX = re.compile(rf'\b(?:(?:het|de)\s+)?(?P<ords>{ORD_LIST})\s+(?P<kind>lid|leden|artikel|artikelen|paragraaf|afdeling|hoofdstuk|bijlage|onderdeel|onderdelen)\b|\b(?:het|de|dit|deze|dat|die)\s+(?:(?:bedoelde|genoemde|betreffende|desbetreffende|vorige|volgende)\s+)?(?:lid|leden|artikel|artikelen|paragraaf|afdeling|hoofdstuk|bijlage|onderdeel|onderdelen)\b',re.I)
COND = re.compile(r'\b(?:op voorwaarde dat|op voorwaarde van|in het geval dat|in het geval van|voor zover|voorzover|met uitzondering van|in afwijking van|behalve als|ongeacht of|tenzij|indien|wanneer|mits|als|zodra|zolang|voordat|nadat|zodanig dat|afhankelijk van)\b',re.I)
NONCOND = re.compile(r'\s+(?:bedoeld\b|volgt\b|zodanig\b|hierna\b|hiervoor\b|voorbeeld\b)',re.I)
TOKEN = re.compile(r"[^\W_]+(?:[.\-‐‑’'][^\W_]+)*", re.UNICODE)

def sha(s): return hashlib.sha256(s.encode('utf-8')).hexdigest()
def read(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def dump(p,obj): Path(p).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def csvout(path, rows, fields):
    with Path(path).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); w.writeheader(); w.writerows(rows)

def valid_number(kind,n):
    if n[0].isdigit():return True
    return kind.lower().startswith(('bijlage','hoofdstuk','afdeling')) and n==n.upper()
def canonical_kind(kind):
    k=kind.lower();return next((a for a in ('artikel','paragraaf','hoofdstuk','bijlage','tabel','afdeling') if k.startswith(a[:5])), 'paragraaf' if k=='§' else k)

def reference_groups(text):
    """Explicit citation expressions, including enumerated targets and pinpoints.
    Ranges kept as endpoint pairs and flagged, never silently expanded into unknown articles.
    """
    last=0
    for m in START.finditer(text):
        if m.start()<last or not valid_number(m['kind'],m['number']):continue
        k=canonical_kind(m['kind']);p=m.end();targets=[(k,m['number'])];range_flag=False
        while True:
            # Pinpoint of the current target (not a new reference to its containing provision).
            q=PIN_RE.match(text,p)
            if q:
                p=q.end();continue
            q=MORE.match(text,p)
            if not q:break
            k2=canonical_kind(q['kind']) if q['kind'] else k
            n=q['number']
            if not valid_number(q['kind'] or k,n):break
            # Avoid taking a numbered list item after a sentence as an article.
            if q['kind'] is None and not q['number'][0].isdigit() and k2=='artikel':break
            if 'tot en met' in q['sep'].lower():range_flag=True
            targets.append((k2,n));k=k2;p=q.end()
        last=p
        yield {'start':m.start(),'end':p,'targets':targets,'range_review':range_flag,'matched':text[m.start():p]}

def header_end(record, catalogue=None):
    text=record['text'];heading=record.get('heading')
    if not heading and catalogue:
        item=catalogue.get(record['source_id'])
        if item and item.get('text')==text:heading=item.get('heading')
    if heading and text.startswith(heading):return len(heading)
    if record.get('kind')=='Artikel':
        m=re.match(rf'^\s*Artikel\s+{NUMBER}(?:\.(?=\s))?',text,re.I)
        if m:return m.end()
    return 0

def word_count(text):
    count=0
    for m in TOKEN.finditer(text):
        s=m.group()
        if not any(c.isalpha() for c in s) or any(c.isdigit() for c in s):continue
        # Letter/roman list labels and identifiers following explicit appendix/chapter markers.
        if re.fullmatch(r'[a-z]|[ivxlcdm]+',s,re.I) and re.match(r'\s*[.)°](?:\s|$)',text[m.end():]):continue
        if re.fullmatch(ROMAN,s) and re.search(r'\b(?:bijlage|hoofdstuk|afdeling)\s+$',text[max(0,m.start()-20):m.start()],re.I):continue
        count+=1
    return count

def measure_record(record,catalogue=None):
    text=record['text'];sid=record['source_id'];off=header_end(record,catalogue);body=text[off:];digest=sha(text);rows=[]
    def add(metric,a,b,matched,target='',count=1,status='REVIEW_CANDIDATE'):
        idx=len(rows);rows.append({'source_id':sid,'source_text_sha256':digest,'metric':metric,'start':a+off,'end':b+off,'matched':matched,'target':target,'candidate_count':count,'status':status,'occurrence_id':sha(f'{sid}\n{digest}\n{metric}\n{a+off}\n{b+off}\n{target}\n{idx}')[:24]})
    for m in COND.finditer(body):
        if m.group().lower()=='als' and NONCOND.match(body,m.end()):continue
        add('CC',m.start(),m.end(),m.group(),status='AMBIGUOUS_ALS_REVIEW' if m.group().lower()=='als' else 'REVIEW_CANDIDATE')
    groups=list(reference_groups(body))
    for g in groups:
        if g['range_review']:
            # Range expresses one citation; reviewer can alter count under frozen rules.
            add('RC',g['start'],g['end'],g['matched'],'; '.join(k+' '+n for k,n in g['targets']),status='RANGE_REVIEW')
        else:
            for k,n in g['targets']:add('RC',g['start'],g['end'],g['matched'],k+' '+n)
    for m in CTX.finditer(body):
        if any(g['start']<m.end() and m.start()<g['end'] for g in groups):continue
        if m['ords']:
            ords=re.findall(ORDINAL,m['ords'],re.I);c=1 if 'tot en met' in m['ords'].lower() else len(ords)
        else:c=1
        add('RC',m.start(),m.end(),m.group(),count=c,status='CONTEXT_REVIEW')
    return word_count(body),rows

def unique_records(records,catalogue=None):
    """Reject parent/descendant overlap rather than silently count it twice."""
    seen={};order=[]
    for r in records:
        s=r['source_id'];t=r['text']
        if s in seen:
            if seen[s]['text']!=t:raise ValueError('Conflicting duplicate source: '+s)
            continue
        seen[s]=r;order.append(r)
    for r in order:
        s=r['source_id'];parents=r.get('parent_ids',[]) or (catalogue or {}).get(s,{}).get('parent_ids',[])
        if any(p in seen for p in parents):raise ValueError('Overlapping parent/child in corpus: '+s)
    return order

def measure_model(model,records,catalogue=None,scope='INITIAL_UNREVIEWED',decisions=None):
    records=unique_records(records,catalogue);stl=0;rows=[];material=[]
    for r in records:
        n,rr=measure_record(r,catalogue);stl+=n;material.append((r['source_id'],sha(r['text'])))
        for x in rr:x['model_id']=model;rows.append(x)
    corpus_hash=sha(json.dumps(sorted(material),ensure_ascii=False,separators=(',',':')))
    for x in rows:x['corpus_sha256']=corpus_hash
    cc=sum(x['candidate_count'] for x in rows if x['metric']=='CC');rc=sum(x['candidate_count'] for x in rows if x['metric']=='RC')
    return {'model_id':model,'source_count':len(records),'CC':cc,'RC':rc,'STL':stl,'CD':round(cc/stl*100,6) if stl else None,'RD':round(rc/stl*100,6) if stl else None,'corpus_sha256':corpus_hash,'ruleset':RULESET,'corpus_scope':scope,'status':'DRAFT_CANDIDATE_COUNTS_NOT_FINAL'},rows

METRIC_FIELDS=['model_id','source_count','CC','RC','STL','CD','RD','corpus_sha256','ruleset','corpus_scope','status']
OCC_FIELDS=['model_id','source_id','source_text_sha256','corpus_sha256','occurrence_id','metric','start','end','matched','target','candidate_count','status','accepted_count','review_note']

def main():
    p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group(required=True);g.add_argument('--prepared');g.add_argument('--approved');p.add_argument('--catalog');p.add_argument('--external-catalog');p.add_argument('--out',required=True);a=p.parse_args();out=Path(a.out);out.mkdir(parents=True,exist_ok=True);cat={};data=[]
    if a.prepared:
        base=Path(a.prepared);cat=read(base/'source_catalog.json')
        for pp in sorted((base/'packages').glob('*.json')):
            pkg=read(pp);data.append((pkg['model_id'],[cat[s] for s in dict.fromkeys(pkg['audit_only']['initial_source_ids'])]))
        scope='INITIAL_UNREVIEWED'
    else:
        if a.catalog:cat.update(read(a.catalog))
        if a.external_catalog:
            ext=read(a.external_catalog)
            if set(cat)&set(ext):raise ValueError('Source ID collision')
            cat.update(ext)
        base=Path(a.approved);paths=[base] if base.is_file() else sorted(base.glob('*/legal_corpus.json'))
        if not paths and (base/'legal_corpus.json').is_file():paths=[base/'legal_corpus.json']
        for pp in paths:
            pkg=read(pp);data.append((pkg['model_id'],pkg['provisions']))
        scope='EXPORTED_LEGAL_CORPUS_OPERATOR_SUPPLIED'
    if not data:raise ValueError('No legal corpora found')
    metrics=[];rows=[]
    for m,rs in data:
        x,y=measure_model(m,rs,cat,scope);metrics.append(x);rows.extend(y)
    csvout(out/'complexity_metrics.csv',metrics,METRIC_FIELDS);csvout(out/'complexity_occurrences.csv',rows,OCC_FIELDS);dump(out/'summary.json',{'models':len(metrics),'occurrences':len(rows),'ruleset':RULESET,'scope':scope,'status':'NOT_FINAL'});print(json.dumps({'models':len(metrics),'occurrences':len(rows),'scope':scope}))
if __name__=='__main__':main()
