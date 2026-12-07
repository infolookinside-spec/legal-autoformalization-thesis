#!/usr/bin/env python3
"""Deterministic legal-source dependency candidate measurement, RGSA v5.0.12.2.
No reference decision graphs, mappings, I/O, adaptations, NUR, or test results read.
Structural metadata from the RGSA source catalogue is restricted to headings and
locations of text actually retained, and one scope evidence statement (Art. 1.1).
"""
import argparse, csv, hashlib, json, math, re, statistics, zipfile
from collections import defaultdict, Counter
from pathlib import Path
from dataclasses import dataclass
import legal_complexity as lc

RULESET = 'nl-address-dependencies-0.2'
MUNI = 'CVDR900076'
OW, BBL, BAL, BKL, OR = 'BWBR0037885', 'BWBR0041297', 'BWBR0041330', 'BWBR0041313', 'BWBR0045528'
DOC_NAMES = {'Omgevingswet':OW,'Besluit bouwwerken leefomgeving':BBL,'Besluit activiteiten leefomgeving':BAL,'Besluit kwaliteit leefomgeving':BKL,'Omgevingsregeling':OR,'Omgevingsbesluit':'BWBR0041278','Algemene wet bestuursrecht':'BWBR0005537','Besluit bodemkwaliteit':'EXTERNAL:Besluit bodemkwaliteit','Wet bodembescherming':'EXTERNAL:Wet bodembescherming','Invoeringswet Omgevingswet':'EXTERNAL:Invoeringswet Omgevingswet','Wet milieubeheer':'EXTERNAL:Wet milieubeheer','Wegenverkeerswet 1994':'EXTERNAL:Wegenverkeerswet 1994','Spoorwegwet':'EXTERNAL:Spoorwegwet','Wet dieren':'BWBR0030250','Besluit genetisch gemodificeerde organismen milieubeheer 2013':'EXTERNAL:Besluit genetisch gemodificeerde organismen milieubeheer 2013','richtlijn industriële emissies':'EXTERNAL:industrial-emissions-directive'}
# Only titles observed in the corpus / explicit known instruments; unmatched legal titles remain unresolved.
ALIASES = re.compile(r'^\s*,?\s*(?:(?:van|bij|uit)\s+)(?:(?:de|het)\s+)?(?P<name>'+ '|'.join(re.escape(x) for x in sorted(DOC_NAMES,key=len,reverse=True))+r')\b',re.I)
NAME_LOOKUP={k.casefold():v for k,v in DOC_NAMES.items()}
QUAL = re.compile(r'^\s*,?\s*(?:van|bij|uit)\s+(?P<name>de wet|deze wet|dit besluit|deze regeling|dit omgevingsplan|dat besluit|die wet|die regeling)\b',re.I)
UNKNOWN_QUAL = re.compile(r'^\s*,?\s*(?:van|bij|uit)\s+(?:(?:de|het)\s+)?(?:Wet\b|Besluit\b|Richtlijn\b|Verordening\b|Regeling\b|richtlijn\b|verordening\b)')
ORDS = {s:i+1 for i,s in enumerate('eerste tweede derde vierde vijfde zesde zevende achtste negende tiende elfde twaalfde'.split())}
LABEL = r'(?:\d+°?|[a-z]{1,3})'
SEP = r'(?:\s*,\s*(?:(?:en|of)\s+)?|\s+(?:en|of|tot en met)\s+)'
LISTPAT = rf'{LABEL}(?:{SEP}{LABEL})*'
# labels need a boundary; otherwise "a" in "artikel" may be accepted as a list item.
PIN = re.compile(rf'\s*(?:,\s*|\s+(?:en|of)\s+)?(?:(?P<ord>(?:{lc.ORD_LIST})\s+(?:lid|leden)\b)|(?P<num>lid\s+\d+\b)|(?P<lead>aanhef\b)|(?:onder(?:deel|delen)?\s+)(?P<labels>{LISTPAT})(?!\w))',re.I)
HEAD = re.compile(r'^\s*Artikel\s+[\d.:]+[a-z]?(?:\.\s*\([^\n]*?\))?(?=\s|$)',re.I)
MARKER = re.compile(r'(?m)^[ \t]*(?:(?P<label>\d+°?|[a-z]{1,3})\.(?=\s|$)|(?P<bare>\d+)[ \t]{2,}(?=\S))',re.I)


def digest(x):return hashlib.sha256(x if isinstance(x,bytes) else x.encode()).hexdigest()
def jsonout(p,x):Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def csvout(p, rows, fields=None):
    fields=fields or list(dict.fromkeys(k for r in rows for k in r))
    with open(p,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(rows)
def readzip(path):
    with zipfile.ZipFile(path) as z:
        return [json.loads(z.read(n)) for n in sorted(z.namelist()) if n.endswith('/legal_corpus.json')]

def doc(p):return p.get('document_id') or (MUNI if MUNI in p['version'] else p['version'].split('@')[0])

def anumber(p):
    if p.get('article_number'):return str(p['article_number'])
    a=p['article_id'];m=re.search(r'__art_([0-9][0-9.:]*[a-z]?)(?:__|$)',a)
    if m:return m[1]
    m=re.search(r':article:([0-9][0-9.:]*[a-z]?)(?:/|$)',a)
    return m[1] if m else None

@dataclass(frozen=True,order=True)
class Addr:
    doc: str
    version: str
    kind: str
    number: str
    path: tuple=()
    def key(self):return f'{self.doc}@{self.version}:{self.kind}:{self.number}'+(':'+'/'.join(self.path) if self.path else '')
    def article(self):return Addr(self.doc,self.version,self.kind,self.number) if self.kind=='article' else self

def rec_addr(p):
    d=doc(p);v=p['version'].rsplit('@',1)[-1];s=p['source_id'];n=anumber(p)
    if p.get('definition_term'):return Addr(d,v,'definition',p['definition_term'].casefold())
    if not n:raise ValueError('unsupported retained structure '+s)
    path=[]
    if '__art_' in s:
        tail=s.split('__art_',1)[1]
        for kind,l in re.findall(r'__(para|item)_([a-z0-9°]+)',tail,re.I):path.append(('p' if kind=='para' else 'i')+l.casefold())
    else:
        for i,l in enumerate(re.findall(r'/item-([^/]+?)-\d+(?=/|$)',s)):
            path.append(('p' if i==0 and l.isdigit() else 'i')+l.casefold())
    return Addr(d,v,'article',n,tuple(path))

def samebase(a,b):return (a.doc,a.version,a.kind,a.number)==(b.doc,b.version,b.kind,b.number)
def under(a,b):return samebase(a,b) and a.path[:len(b.path)]==b.path

def addr_from_meta(a,path):return Addr(a.doc,a.version,a.kind,a.number,tuple(path))

def infer_positions(p,a,offset):
    """For national texts: parse observed line-start legal labels, not arbitrary numbers."""
    if a.kind!='article' or doc(p)==MUNI:return []
    marks=[];cur=list(a.path);base=list(a.path)
    for m in MARKER.finditer(p['text'],offset):
        l=(m['label'] or m['bare']).lower()
        if m.start()==offset or not p['text'][offset:m.start()].strip():
            if base and base[-1][1:]==l:continue
        if l.isdigit():
            if not base:cur=['p'+l]
            else:continue # ambiguous numbering nested in a retained paragraph
        elif l.endswith('°'):
            if not cur or not cur[-1].startswith('i'):continue
            cur=[x for x in cur if not (x.startswith('i') and x.endswith('°'))]+['i'+l]
        elif re.fullmatch('[a-z]',l):
            if any(x.endswith('°') for x in cur) and l in ('i','v','x'):
                cur=cur[:next(i for i,x in enumerate(cur) if x.endswith('°'))+1]+['i'+l]
            else:cur=[x for x in cur if x.startswith('p')]+['i'+l]
        elif re.fullmatch('[ivx]{2,3}',l) and any(x.endswith('°') for x in cur):
            cur=cur[:next(i for i,x in enumerate(cur) if x.endswith('°'))+1]+['i'+l]
        else:continue
        if tuple(cur[:len(base)])!=tuple(base) or len(cur)<=len(base):continue
        marks.append((m.start(),tuple(cur)))
    return [[start,marks[i+1][0] if i+1<len(marks) else len(p['text']),list(path)] for i,(start,path) in enumerate(marks)]


def national_scope_index(sources):
    """Version-aligned structural headings only. Stop before appendices.
    Repeated or conflicting article locations are not used.
    """
    verification = Path(sources) / 'verification'
    idx={}; provenance={}
    for d in (BBL,BAL,BKL,OR,OW):
        if d==OW:
            paths=list(verification.glob('**/group_a/extracted/omgevingswet-tekst-bij-inwerkingtreding-1.txt'))
        else:
            paths=list(verification.glob(f'**/converted/txt/*{d}-geldend_van_01-01-2024*.txt'))
        if len(paths)!=1:
            raise ValueError(f'Expected exactly one historical heading source for {d}, found {len(paths)}')
        raw=paths[0].read_bytes();text=raw.decode('utf-8-sig');scope=[];matches=defaultdict(set);started=False
        for line in text.splitlines():
            line=line.strip()
            if re.search(r'\.{5,}\s*\d+\s*$',line):continue # table of contents
            if re.match(r'^Bijlage(?:\s+[IVXLCDM]+\.?)?\s+(?:bij\s+artikel|begripsbepalingen)',line,re.I) and started:break
            m=re.match(r'^(Hoofdstuk|Afdeling|§|Paragraaf|Artikel)\s+(\d+(?:[.:]\d+)*[a-z]?)(?:\.|\s|$)',line,re.I)
            if not m:continue
            k,n=m[1].lower(),m[2].lower()
            if k=='hoofdstuk':scope=[('chp',n)]
            elif k=='afdeling':scope=[x for x in scope if x[0]=='chp']+[('subchp',n)]
            elif k in ('§','paragraaf'):
                # Preserve actual ancestor paragraphs if nested.
                scope=[x for x in scope if x[0]!='subsec' or n.startswith(x[1]+'.')]+[('subsec',n)]
            elif k=='artikel' and scope:
                if scope[0][1]!=n.split('.')[0]:continue
                started=True;matches[n].add(tuple(scope))
        idx[d]={a:[list(x) for x in next(iter(s))] for a,s in matches.items() if len(s)==1}
        provenance[d]={'source_path':'rgsa_v512/verification_v362/'+paths[0].relative_to(verification).as_posix(),'sha256':digest(raw),'indexed_article_locations':len(idx[d]),'version':'2024-01-01','use':'structural headings only'}
    return idx,provenance


def build_metadata(corpora, sources, out):
    """Extract exact matched headings and child locations from municipal source catalogue.
    No unretained legal text is included except scope-import evidence, not used as a graph node.
    """
    raw=(Path(sources)/'graus/source_catalog.json').read_bytes()
    cat=json.loads(raw); national_scopes,scope_provenance=national_scope_index(sources)
    unique={p['source_id']:p for c in corpora for p in c['provisions']+c.get('contextual_provisions',[])}
    byart=defaultdict(list)
    for sid,p in cat.items():
        if p.get('article_id'):byart[p['article_id']].append(p)
    metadata={}
    for sid,p in unique.items():
        a=rec_addr(p);t=p['text'];r=cat.get(sid,{});r=r if r.get('text')==t else {}
        h=r.get('heading','');off=len(h) if h and t.startswith(h) else 0
        if not off and a.kind=='article' and not a.path:
            m=HEAD.match(t);off=m.end() if m else 0
        spans=[]
        if r:
            for child in byart[p['article_id']]:
                if child['source_id']==sid or not child.get('text'):continue
                if sid not in child.get('parent_ids',[]):continue
                ca=rec_addr(child)
                if not under(ca,a) or ca==a:continue
                sub=child['text'];k=t.find(sub,off)
                if k>=0 and t.find(sub,k+1)<0:spans.append([k,k+len(sub),list(ca.path)])
        else:spans=infer_positions(p,a,off)
        # Structural container identity from STOP IDs (national section IDs are often unavailable).
        scopes=[]
        if a.kind=='article':
            if doc(p)==MUNI:
                for k,n in re.findall(r'__(chp|subchp|subsec)_([\d.]+)',p['article_id']):scopes.append([k,n])
            elif a.version=='2024-01-01' and a.number in national_scopes.get(doc(p),{}):scopes=national_scopes[doc(p)][a.number]
        metadata[sid]={'text_sha256':digest(t),'heading_end':off,'positions':sorted(spans),'scopes':scopes,'metadata_source':'STOP source catalogue (exact text)' if r else 'retained national text / identifier'}
    imp=next(p for p in cat.values() if p.get('source_id')=='gm0384_1-0__chp_1__art_1.1')
    assert 'zijn van toepassing op hoofdstuk 22 van dit omgevingsplan' in imp['text']
    meta={'ruleset':RULESET,'catalog_sha256':digest(raw),'national_scope_provenance':scope_provenance,'retained_records':metadata,'definition_scope_evidence':{'source_id':imp['source_id'],'version':imp['version'],'text':imp['text'],'text_sha256':digest(imp['text']),'use':'scope verification only; not part of graph or counted corpus'}}
    jsonout(out,meta);return meta


def expand_label_list(s):
    # split on separators and expand simple inclusive ranges
    parts=re.split(r'\s*(,|\ben\b|\bof\b|\btot en met\b)\s*',s,flags=re.I)
    # put longest separator first: regex matches "tot en met" at start of the phrase
    if not parts or not re.fullmatch(LABEL,parts[0],re.I):return None
    res=[parts[0].lower()]
    for sep,l in zip(parts[1::2],parts[2::2]):
        if not re.fullmatch(LABEL,l,re.I):return None
        l=l.lower()
        if sep.lower()=='tot en met':
            prev=res[-1]
            if len(prev)==len(l)==1 and prev.isalpha() and l.isalpha() and ord(prev)<=ord(l):res.extend(chr(i) for i in range(ord(prev)+1,ord(l)+1))
            elif re.fullmatch(r'\d+°?',prev) and re.fullmatch(r'\d+°?',l) and prev.endswith('°')==l.endswith('°'):
                lo,hi=int(prev.rstrip('°')),int(l.rstrip('°'))
                if hi<lo or hi-lo>100:return None
                res.extend(str(i)+('°' if l.endswith('°') else '') for i in range(lo+1,hi+1))
            else:return None
        else:res.append(l)
    return res


def parse_pins(text,start,end):
    """Return normalized pinpoint target paths. No fallback to a whole article when unsupported."""
    raw=text[start:end];p=0;ordpaths=[()];targets=[];lead=False;last_label_path=None
    while p<len(raw):
        m=PIN.match(raw,p)
        if not m:
            if not raw[p:].strip(' ,;'):break
            return None
        if m['ord'] or m['num']:
            if m['num']:nums=[int(re.search(r'\d+',m['num'])[0])]
            else:
                ss=re.findall(lc.ORDINAL,m['ord'],re.I)
                if any(x.lower() not in ORDS for x in ss):return None
                nums=[ORDS[x.lower()] for x in ss]
                if 'tot en met' in m['ord'].lower():nums=list(range(nums[0],nums[-1]+1))
            ordpaths=[('p'+str(n),) for n in nums]
        elif m['lead']:lead=True
        elif m['labels']:
            ls=expand_label_list(m['labels']);
            if not ls:return None
            # A second 'onder' qualifies the last named item. Letter labels following
            # numbered subitems resume the enclosing list (e.g. p, onder 2°..8°, q en r).
            prefix=last_label_path
            if prefix is not None:
                if prefix in targets and not lead:targets.remove(prefix)
            for root in ordpaths:
                for l in ls:
                    use=prefix
                    # Explicit change back to an alphabetic sibling after a numeric subitem list.
                    if use is not None and l.isalpha() and len(l)==1 and use[-1][1:].isalpha() and any(t[:len(use)]==use and len(t)>len(use) and t[-1][1:].endswith('°') for t in targets):use=None
                    path=(use if use is not None else root)+('i'+l,)
                    targets.append(path);last_label_path=path
        p=m.end()
    if targets:
        if lead:targets=list(ordpaths)+targets
        return list(dict.fromkeys(targets))
    return ordpaths


def parse_groups(text,offset):
    """Use RGSA candidate lexer, retaining a per-target pinpoint span rather than sharing it."""
    last=offset
    for m in lc.START.finditer(text,offset):
        if m.start()<last or not lc.valid_number(m['kind'],m['number']):continue
        k=lc.canonical_kind(m['kind']);p=m.end();targets=[];n=m['number'];s=m.start();pin_start=p
        while True:
            # Detect pinpoints before bare enumerated article numbers.
            q=lc.PIN_RE.match(text,p)
            if not q:q=PIN.match(text,p)
            if q:
                p=q.end();continue
            q=lc.MORE.match(text,p)
            pins=parse_pins(text,pin_start,p)
            targets.append({'kind':k,'number':n,'pins':pins,'range_from_prev':False})
            if not q:break
            k2=lc.canonical_kind(q['kind']) if q['kind'] else k;n2=q['number']
            if not lc.valid_number(q['kind'] or k,n2) or (q['kind'] is None and not n2[0].isdigit() and k2=='artikel'):break
            isrange='tot en met' in q['sep'].lower()
            if isrange:targets[-1]['range_to_next']=True
            p=q.end();pin_start=p;k=k2;n=n2
        last=p
        expanded=[];i=0
        while i<len(targets):
            a=targets[i]
            if a.get('range_to_next') and i+1<len(targets):
                b=targets[i+1];x,y=a['number'].split('.'),b['number'].split('.')
                if a['kind']==b['kind'] and x[:-1]==y[:-1] and x[-1].isdigit() and y[-1].isdigit() and 0<=int(y[-1])-int(x[-1])<=100:
                    for v in range(int(x[-1]),int(y[-1])+1):expanded.append(dict(a,number='.'.join(x[:-1]+[str(v)]),pins=a['pins']))
                else:expanded.append(dict(a,unsupported_range=True,number=a['number']+'..'+b['number']))
                i+=2
            else:expanded.append(a);i+=1
        yield {'start':s,'end':p,'targets':expanded,'matched':text[s:p]}


def qualify(t,end,origin,last_doc=None):
    after=t[end:];m=ALIASES.match(after)
    if m:return NAME_LOOKUP[m['name'].casefold()],end+m.end(),'named instrument'
    m=QUAL.match(after)
    if m:
        x=m['name'].lower()
        if x=='de wet' and origin in {BBL,BAL,BKL,OR,'BWBR0041278',OW,MUNI}:return OW,end+m.end(),'statutory shorthand'
        if x in {'deze wet','dit besluit','deze regeling','dit omgevingsplan'}:return origin,end+m.end(),'same instrument'
        if x in {'dat besluit','die wet','die regeling'} and last_doc:return last_doc,end+m.end(),'preceding instrument in same text'
        return None,end+m.end(),'unresolved instrument shorthand'
    if UNKNOWN_QUAL.match(after):return None,end+UNKNOWN_QUAL.match(after).end(),'unrecognized instrument qualifier'
    # An article within a named appendix is not an article of the source instrument.
    if re.match(r'^\s*,?\s*van\s+(?:de\s+)?bijlage\b',after,re.I):return None,end,'appendix qualification unresolved'
    return origin,end,'same instrument by citation convention'


class Model:
    def __init__(self,c,meta):
        self.id=c['model_id'];self.ps=c['provisions']+c.get('contextual_provisions',[]);self.meta=meta;self.addr={p['source_id']:rec_addr(p) for p in self.ps};self.records={p['source_id']:p for p in self.ps};self.bybase=defaultdict(list);self.by_doc=defaultdict(set);self.occ=[];self.edges=defaultdict(list);self.defs=[]
        assert len(self.records)==len(self.ps)
        for p in self.ps:
            s=p['source_id'];a=self.addr[s];assert meta['retained_records'][s]['text_sha256']==digest(p['text']);self.bybase[a.article()].append(p);self.by_doc[a.doc].add(a.version)
    def pos(self,p,offset):
        a=self.addr[p['source_id']];spans=self.meta['retained_records'][p['source_id']]['positions'];found=[path for l,r,path in spans if l<=offset<r]
        return addr_from_meta(a,max(found,key=len)) if found else a
    def metadata(self,p):return self.meta['retained_records'][p['source_id']]
    def coverage(self,target):
        ps=self.bybase.get(target.article(),[]);full=[];partial=[]
        for p in ps:
            a=self.addr[p['source_id']];s=p['source_id'];kind=p['kind']
            if target==a:
                (partial if kind=='lead_in' else full).append(s)
            elif under(a,target):partial.append(s)
            elif under(target,a):
                # retained ancestor only counts when requested address is evidenced by its text.
                if any(tuple(path)==target.path or tuple(path)[:len(target.path)]==target.path for _,_,path in self.metadata(p)['positions']):
                    (full if kind!='lead_in' else partial).append(s)
        return ('FULL_OR_EXACT',sorted(set(full+partial))) if full else ('PARTIAL_RETAINED',sorted(set(partial))) if partial else (('UNRESOLVED_PINPOINT_IN_RETAINED_ANCESTOR' if any(under(target,self.addr[p['source_id']]) and p['kind']!='lead_in' for p in ps) else 'OUTSIDE_CORPUS_PINPOINT'),[])
    def resolve(self,d,kind,num,path):
        if not d:return None,'UNRESOLVED_INSTRUMENT',[]
        k={'artikel':'article','paragraaf':'section','hoofdstuk':'chapter','afdeling':'division','bijlage':'appendix','tabel':'table'}.get(kind,kind)
        vs=self.by_doc.get(d,set())
        if not vs:return Addr(d,'UNSPECIFIED',k,num,tuple(path)),'OUTSIDE_CORPUS_DOCUMENT',[]
        if len(vs)!=1:return None,'UNRESOLVED_VERSION',[]
        v=next(iter(vs))
        a=Addr(d,v,k,num,tuple(path))
        if k=='article':
            if a.article() not in self.bybase:return a,'OUTSIDE_CORPUS_ARTICLE',[]
            status,ids=self.coverage(a)
            if not ids:return a,status,[]
            return a,status,ids
        # Numbered structural references only when hierarchy is evidenced. Broad scope is one node.
        scope_k={'chapter':'chp','section':'subsec','division':'subchp'}.get(k)
        ids=[]
        if scope_k:
            for p in self.ps:
                if doc(p)!=d:continue
                if [scope_k,num] in self.metadata(p)['scopes']:ids.append(p['source_id'])
        if ids:return a,'PARTIAL_RETAINED_SCOPE',sorted(ids)
        if k in ('appendix','table'):
            return a,'OUTSIDE_OR_UNPROVEN_STRUCTURE',[]
        if scope_k and all(self.metadata(p)['scopes'] for p in self.ps if doc(p)==d and self.addr[p['source_id']].kind=='article'):
            return a,'OUTSIDE_CORPUS_SCOPE',[]
        return a,'UNRESOLVED_OR_OUTSIDE_STRUCTURE',[]
    def record(self,p,origin,a,b,kind,target,status,ids,basis,matched=None,edge=True):
        text=p['text'];s=p['source_id'];r={'model_id':self.id,'source_id':s,'source_text_sha256':digest(text),'start':a,'end':b,'matched':text[a:b] if matched is None else matched,'origin':origin.key(),'relation_type':kind,'target':target.key() if target else '', 'status':status,'target_source_ids':'|'.join(ids),'resolution_basis':basis}
        if status.startswith(('FULL_OR_EXACT','PARTIAL_RETAINED')) and target==origin: r['status']='SELF_REFERENCE';edge=False
        r['occurrence_id']=digest(json.dumps([self.id,s,a,b,kind,r['target'],r['status']],ensure_ascii=False))[:24];self.occ.append(r)
        if edge and target and r['status'].startswith(('FULL_OR_EXACT','PARTIAL_RETAINED')):self.edges[(origin,target)].append(r)
        return r
    def preceding_sibling_doc(self,p):
        origin=self.addr[p['source_id']]
        if not origin.path or not origin.path[-1].startswith('i'):return None
        label=origin.path[-1][1:]
        if len(label)==1 and label.isalpha() and label!='a':prev=chr(ord(label)-1)
        elif label.isdigit() and int(label)>1:prev=str(int(label)-1)
        else:return None
        prior=Addr(origin.doc,origin.version,origin.kind,origin.number,origin.path[:-1]+('i'+prev,))
        docs=set()
        for q in self.bybase.get(prior.article(),[]):
            if self.addr[q['source_id']]!=prior:continue
            t=q['text'];off=self.metadata(q)['heading_end']
            for g in parse_groups(t,off):
                d,_,basis=qualify(t,g['end'],origin.doc)
                if d and basis=='named instrument':docs.add(d)
        return next(iter(docs)) if len(docs)==1 else None
    def explicit(self,p):
        text=p['text'];off=self.metadata(p)['heading_end'];orig=self.addr[p['source_id']];groups=list(parse_groups(text,off));last_doc=self.preceding_sibling_doc(p);records=[]
        for g in groups:
            start,end=g['start'],g['end'];d,endq,basis=qualify(text,end,orig.doc,last_doc)
            if d and basis!='same instrument by citation convention':last_doc=d
            origin=self.pos(p,start);rr=[]
            for t in g['targets']:
                if t.get('unsupported_range') or t['pins'] is None:
                    rr.append(self.record(p,origin,start,endq,'EXPLICIT',None,'UNRESOLVED_PINPOINT_OR_RANGE',[],basis+'; target '+t['number']));continue
                for path in t['pins']:
                    target,status,ids=self.resolve(d,t['kind'],t['number'],path)
                    rr.append(self.record(p,origin,start,endq,'EXPLICIT',target,status,ids,basis))
            records.append((start,endq,rr))
        return records
    def contextual(self,p,groups):
        text=p['text'];off=self.metadata(p)['heading_end'];orig=self.addr[p['source_id']]
        # ordinal paragraph references, including bare 'lid 1'; anaphora; scope expressions.
        for m in lc.CTX.finditer(text,off):
            a,b=m.span()
            if any(a<e and s<b for s,e,_ in groups):continue
            origin=self.pos(p,a);word=m.group().lower();ords=m['ords'] or '';kind=m['kind'] or ''
            if 'onderdeel' in word and re.match(r'die onderdeel\s+is\b',text[a:],re.I):
                self.record(p,origin,a,b,'CONTEXTUAL',None,'NON_REFERENCE_GRAMMATICAL',[],'relative pronoun, not legal citation',edge=False);continue
            if word=='de volgende onderdelen':
                self.record(p,origin,a,b,'SCOPE_CONTEXT',None,'CONTEXT_SCOPE_NOT_EDGE',[],'list introduction, not a reference target',edge=False);continue
            if 'lid' in kind or kind=='leden':
                ordlist=re.findall(lc.ORDINAL,ords,re.I);nums=[]
                for o in ordlist:
                    if o.lower() in ORDS:nums.append(ORDS[o.lower()])
                    elif o.lower() in {'vorige','voorafgaande','volgende'} and origin.path and origin.path[0].startswith('p'):
                        n=int(origin.path[0][1:])+(-1 if o.lower()!='volgende' else 1);nums.append(n)
                if nums and origin.kind=='article':
                    if 'tot en met' in ords.lower():nums=list(range(nums[0],nums[-1]+1))
                    # Optional following pinpoint on the same relative paragraph.
                    pm=PIN.match(text,b);paths=[()]
                    if pm and pm['labels']:
                        paths=parse_pins(text,b,pm.end());b=pm.end()
                    if paths is None:
                        self.record(p,origin,a,b,'CONTEXTUAL',None,'UNRESOLVED_PINPOINT_OR_RANGE',[],'ordinal paragraph plus pinpoint');continue
                    for n in nums:
                        for path in paths:
                            target,status,ids=self.resolve(origin.doc,'artikel',origin.number,('p'+str(n),)+path)
                            self.record(p,origin,a,b,'CONTEXTUAL',target,status,ids,'ordinal paragraph in containing article')
                    continue
            if re.fullmatch(r'(?:dit|deze)\s+(?:artikel|paragraaf|afdeling|hoofdstuk|bijlage)',word):
                self.record(p,origin,a,b,'SCOPE_CONTEXT',None,'CONTEXT_SCOPE_NOT_EDGE',[],'self-scope/applicability; no individual dependency inferred',edge=False);continue
            if re.fullmatch(r'(?:dat|het|de)\s+(?:(?:bedoelde|genoemde|betreffende|desbetreffende)\s+)?artikel',word) and word!='het artikel':
                prev=[(s,e,rr) for s,e,rr in groups if e<=a and a-e<=220]
                if prev:
                    s,e,rr=prev[-1]
                    # one unique article target, including an explicit pinpoint; same sentence only
                    if not re.search(r'[.;!?]\s+(?:[A-Z]|\d+\.)',text[e:a]) and len({r['target'] for r in rr if r['target']})==1 and len(rr)==1:
                        r=rr[0]
                        candidates=[(x,y) for x,y in self.edges if y.key()==r['target']]
                        target=candidates[0][1] if candidates else None
                        if target:
                            self.record(p,origin,a,b,'CONTEXTUAL',target,r['status'],r['target_source_ids'].split('|') if r['target_source_ids'] else [],'single preceding citation in same sentence');continue
                        # Anaphora to an external reference is not promoted into the graph.
                        if r['status'].startswith('OUTSIDE'):
                            self.record(p,origin,a,b,'CONTEXTUAL',None,'OUTSIDE_CORPUS_ANAPHORA',[],'single preceding external citation');continue
            self.record(p,origin,a,b,'CONTEXTUAL',None,'UNRESOLVED_CONTEXT',[],'no unambiguous address')
        # Contextual list-item references: resolve structural level before checking presence.
        for m in re.finditer(r'\b(?:bedoeld|genoemd|omschreven)\s+(?:in\s+)?(?=onder\s+'+LABEL+r'(?!\w))',text[off:],re.I):
            a=m.start()+off;pinstart=m.end()+off;b=pinstart
            while True:
                q=lc.PIN_RE.match(text,b) or PIN.match(text,b)
                if not q:break
                b=q.end()
            if b==pinstart or any(a<e and s<b for s,e,_ in groups):continue
            # Avoid duplicate interpretation of the subordinate pinpoint of an ordinal citation.
            if any(r['source_id']==p['source_id'] and r['relation_type']=='CONTEXTUAL' and int(r['start'])<=a<int(r['end']) for r in self.occ):continue
            origin=self.pos(p,a);paths=parse_pins(text,pinstart,b)
            if not paths or paths==[()] or origin.kind!='article':
                self.record(p,origin,a,b,'CONTEXTUAL',None,'UNRESOLVED_CONTEXT',[],'relative list-item pinpoint not recognized');continue
            for rel in paths:
                if not rel or not rel[0].startswith('i'):continue
                label=rel[0][1:]
                def family(l):return 'degree' if l.endswith('°') else 'numeric' if l.isdigit() else 'letter'
                # Select same list level from structural origin, independent of which targets were retained.
                levels=[i for i,tok in enumerate(origin.path) if tok.startswith('i') and family(tok[1:])==family(label)]
                prefix=origin.path[:levels[-1]] if levels else origin.path
                path=prefix+rel
                target,st,ids=self.resolve(origin.doc,'artikel',origin.number,path)
                self.record(p,origin,a,b,'CONTEXTUAL',target,st,ids,'relative item at matching enclosing structural level')
    def collect_defs(self):
        for p in self.ps:
            s=p['source_id'];text=p['text'];a=self.addr[s]
            if p.get('definition_term'):
                self.defs.append({'model_id':self.id,'term':p['definition_term'],'address':a,'source_id':s,'scope':p.get('definition_scope',''),'basis':'indexed definition','declaration_start':0,'declaration_end':text.find(':')+1})
            else:
                # Explicit embedded definitional forms; deliberately narrow, not all "X is Y" clauses.
                for pat in [r'\bwordt\s+onder\s+(?P<term>[^:\n]{3,160}?)\s+(?:ook\s+)?verstaan\s*:',r'\b(?:Een|Het)\s+(?P<term>[a-z][a-z-]+(?:\s+[a-z-]+){0,3})\s+is\s+de\s+locatie\s+begrensd\b']:
                    for m in re.finditer(pat,text,re.I):
                        aa=self.pos(p,m.start());self.defs.append({'model_id':self.id,'term':m['term'].strip(),'address':aa,'source_id':s,'scope':'embedded provision; local or expressly cited scope','basis':'explicit definitional construction','declaration_start':m.start('term'),'declaration_end':m.end('term')})
    def scope(self,p,definition,origin):
        a=definition['address'];basis=definition['basis'];d=origin.doc
        if basis=='indexed definition':
            if d==a.doc:return 'same instrument; indexed definition scope'
            if d==MUNI and origin.kind=='article' and origin.number.startswith('22.') and a.doc in {OW,BBL,BAL,BKL,OR,'BWBR0041278'}:
                return 'municipal definition import: article 1.1 (catalogue metadata)'
            if a.doc==OW and 'daarop berustende bepalingen' in definition['scope'] and d in {BBL,BAL,BKL,OR,'BWBR0041278'}:
                return 'Omgevingswet scope expressly includes subordinate instruments'
        # Explicit citation from this originating provision to definition address or ancestor.
        for x,y in self.edges:
            if under(origin,x) and y.kind=='article' and under(a,y):return 'explicit citation to defining provision in same structural context'
        if basis!='indexed definition' and a.article()==origin.article():return 'within defining article'
        return None
    def term_pattern(self,term):
        # Only bounded exact forms and finite inflections, not arbitrary stemming.
        t=term.lower();variants={t}
        if t.endswith(('gebied','bouwwerk','hoofdgebouw')):variants.add(t+'en')
        if t.endswith('hoofdgebouw'):variants.add(t+'en')
        if t.endswith('gebouwerf'):variants.add(t[:-3]+'erven')
        # Dutch plural gebied -> gebieden, bouwwerk -> bouwwerken, gebouw -> gebouwen.
        pattern=r'(?<![\w-])(?:'+'|'.join(re.escape(x).replace(r'\ ',r'\s+') for x in sorted(variants,key=lambda x:(-len(x),x)))+r')(?![\w-])'
        if t=='brandaandachtsgebied':pattern+=r'|\bbrand-(?=\s+en\s+explosieaandachtsgebied(?:en)?\b)'
        return re.compile(pattern,re.I)
    def definition_edges(self):
        self.collect_defs()
        for d in self.defs:
            target=d['address'];pat=self.term_pattern(d['term'])
            for p in self.ps:
                text=p['text'];off=self.metadata(p)['heading_end']
                for m in pat.finditer(text,off):
                    origin=self.pos(p,m.start())
                    if origin==target:continue
                    if p['source_id']==d['source_id'] and d['declaration_start']<=m.start()<d['declaration_end']:continue
                    basis=self.scope(p,d,origin)
                    if basis:
                        self.record(p,origin,m.start(),m.end(),'DEFINITION',target,'FULL_OR_EXACT',[d['source_id']],basis)
                    else:self.record(p,origin,m.start(),m.end(),'DEFINITION',target,'UNRESOLVED_DEFINITION_SCOPE',[d['source_id']],'lexical match only; applicability not established',edge=False)
    def run(self):
        for p in self.ps:
            groups=self.explicit(p);self.contextual(p,groups)
        self.definition_edges()
        return self


def rank(xs):
    order=sorted(range(len(xs)),key=lambda i:xs[i]);r=[0.]*len(xs);i=0
    while i<len(order):
        j=i+1
        while j<len(order) and xs[order[j]]==xs[order[i]]:j+=1
        for k in order[i:j]:r[k]=(i+1+j)/2
        i=j
    return r

def corr(a,b):
    if len(a)<2 or len(set(a))<2 or len(set(b))<2:return None
    return round(statistics.correlation(a,b),6)
def quantile(a,p):
    a=sorted(a);i=(len(a)-1)*p;l=math.floor(i);h=math.ceil(i);return a[l]+(a[h]-a[l])*(i-l)
def stats(a):return {'n':len(a),'min':min(a),'q1':quantile(a,.25),'median':statistics.median(a),'mean':statistics.mean(a),'q3':quantile(a,.75),'max':max(a),'sum':sum(a),'zero':sum(x==0 for x in a)}

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--corpus',required=True);ap.add_argument('--complexity',required=True);ap.add_argument('--metadata');ap.add_argument('--sources',type=Path,default=Path(__file__).resolve().parents[1]/'sources');ap.add_argument('--out',required=True);args=ap.parse_args();out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    cs=readzip(args.corpus);assert len(cs)==len({c['model_id'] for c in cs});meta=json.loads(Path(args.metadata).read_text()) if args.metadata else build_metadata(cs,args.sources,out/'metadata.json')
    prior={r['model_id']:r for r in csv.DictReader(open(args.complexity,encoding='utf-8-sig'))};assert set(prior)=={c['model_id'] for c in cs}
    rows=[];edges=[];occ=[];nodes=[];defs=[]
    for c in cs:
        m=Model(c,meta).run();pr=prior[m.id];material=sorted((p['source_id'],digest(p['text'])) for p in m.ps);ch=digest(json.dumps(material,ensure_ascii=False,separators=(',',':')));assert ch==pr['corpus_sha256'],m.id
        bykind={k:{pair for pair,rr in m.edges.items() if any(r['relation_type']==k for r in rr)} for k in ('EXPLICIT','CONTEXTUAL','DEFINITION')};count=len(m.edges);assert count==len(set.union(*bykind.values()))
        assert all(x!=y for x,y in m.edges);artpairs={(x.article(),y.article()) for x,y in m.edges if x.article()!=y.article()};inside={pair for pair in m.edges if pair[0].article()==pair[1].article()}
        ndc_scope=sum(y.kind in {'chapter','section','division','appendix','table'} for x,y in m.edges)
        unresolved=sum(r['status'].startswith('UNRESOLVED') or r['status'].startswith('OUTSIDE_OR_UNPROVEN') for r in m.occ if r['relation_type']!='DEFINITION');external=sum(r['status'].startswith('OUTSIDE_CORPUS') for r in m.occ)
        ds=sum(r['status']=='UNRESOLVED_DEFINITION_SCOPE' for r in m.occ); stl=int(pr['STL']);
        row=dict(model_id=m.id,split=pr['split'],subset=pr['subset'],source_count=len(m.ps),CC=int(pr['CC']),RC=int(pr['RC']),STL=stl,CD=float(pr['CD']),RD=float(pr['RD']),ERC=len(bykind['EXPLICIT']),CRC=len(bykind['CONTEXTUAL']),DDC=len(bykind['DEFINITION']),NDC=count,NDC_article=len(artpairs),NDC_intra_article=len(inside),NDC_scope=ndc_scope,NDD=round(count/stl*100,6) if stl else None,XRC=external,XRC_unique=len({(r['origin'],r['target']) for r in m.occ if r['status'].startswith('OUTSIDE_CORPUS') and r['target']}),unresolved_references=unresolved,definition_count=len(m.defs),definition_scope_unresolved=ds,partial_edges=sum(all(r['status'].startswith('PARTIAL_RETAINED') for r in rr) for rr in m.edges.values()),adaptation_count=int(pr['adaptation_count']),corpus_sha256=ch,ruleset=RULESET,status='DETERMINISTIC_CANDIDATE_MEASUREMENT')
        rows.append(row);occ.extend(m.occ)
        deg=defaultdict(lambda:[0,0]);
        for (x,y),rr in sorted(m.edges.items()):
            deg[x][0]+=1;deg[y][1]+=1
            edges.append({'model_id':m.id,'source_node':x.key(),'target_node':y.key(),'types':'|'.join(sorted({r['relation_type'] for r in rr})),'occurrences':len(rr),'coverage':'|'.join(sorted({r['status'] for r in rr})),'source_ids':'|'.join(sorted({r['source_id'] for r in rr})),'target_source_ids':'|'.join(sorted({sid for r in rr for sid in r['target_source_ids'].split('|') if sid})),'occurrence_ids':'|'.join(r['occurrence_id'] for r in rr)})
        for a in m.addr.values():deg[a] # include isolated retained nodes
        for a,(outd,ind) in sorted(deg.items()):nodes.append({'model_id':m.id,'node':a.key(),'outgoing':outd,'incoming':ind})
        assert sum(d[0] for d in deg.values())==sum(d[1] for d in deg.values())==count
        for d in m.defs:defs.append(dict(d,address=d['address'].key()))
    for name,r in [('model_metrics',rows),('dependency_edges',edges),('reference_occurrences',occ),('node_degrees',nodes),('definitions',defs)]:csvout(out/(name+'.csv'),r)
    cols=['CC','RC','STL','CD','RD','ERC','CRC','DDC','NDC','NDC_article','NDC_intra_article','NDC_scope','NDD','XRC','XRC_unique','unresolved_references','definition_count','definition_scope_unresolved','partial_edges','adaptation_count']
    summary={'ruleset':RULESET,'corpus_zip_sha256':digest(Path(args.corpus).read_bytes()),'models':len(rows),'source_inclusions':sum(r['source_count'] for r in rows),'edges':len(edges),'occurrences':len(occ),'occurrence_statuses':dict(Counter(r['status'] for r in occ)),'definition_records':len(defs),'stats':{},'correlations':{}}
    for split,rs in [('all',rows),('development',[r for r in rows if r['split']=='development']),('held-out',[r for r in rows if r['split']=='held-out'])]:
        if not rs:continue
        summary['stats'][split]={k:stats([r[k] for r in rs]) for k in cols};keys=['CC','RC','STL','CD','RD','NDC','NDC_article','NDD','DDC','adaptation_count'];summary['correlations'][split]={mode:{k:{j:corr(rank([r[k] for r in rs]),rank([r[j] for r in rs])) if mode=='spearman' else corr([r[k] for r in rs],[r[j] for r in rs]) for j in keys} for k in keys} for mode in ('pearson','spearman')}
    summary['top_ndc']=[{k:r[k] for k in ('model_id','NDC','ERC','CRC','DDC','STL','RC','NDC_article')} for r in sorted(rows,key=lambda x:(-x['NDC'],x['model_id']))[:12]];jsonout(out/'summary.json',summary);print(json.dumps({k:v for k,v in summary.items() if k not in ('stats','correlations')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
