"""Conservative 2023-12-31 definition-only discovery in the existing FTS catalogue.

The raw RTF, paragraph addresses and scope are retained. The extraction is not
an independent verification or a legal temporal-applicability decision.
"""
import source_paths
import collections, datetime, hashlib, json, re, sqlite3
from pathlib import Path
from urllib.parse import quote

DATE='2023-12-31'
KIND='historical_definition'
USE='DEFINITION_ONLY'
LAWS={
 'BWBR0003227':'Wet geluidhinder','BWBR0003245':'Wet milieubeheer',
 'BWBR0003994':'Wet bodembescherming','BWBR0005181':'Woningwet',
 'BWBR0020396':'Wet geurhinder en veehouderij','BWBR0020449':'Wet ruimtelijke ordening',
 'BWBR0020711':'Regeling geurhinder en veehouderij','BWBR0022762':'Activiteitenbesluit milieubeheer',
 'BWBR0022830':'Activiteitenregeling milieubeheer','BWBR0022929':'Besluit bodemkwaliteit',
 'BWBR0023798':'Besluit ruimtelijke ordening','BWBR0024779':'Wet algemene bepalingen omgevingsrecht',
 'BWBR0025458':'Waterwet','BWBR0027464':'Besluit omgevingsrecht','BWBR0030461':'Bouwbesluit 2012',
 'BWBR0031022':'Regeling Bouwbesluit 2012','BWBR0037521':'Erfgoedwet','BWBR0037552':'Wet natuurbescherming'}
SEARCH_LAWS=tuple('HIST:'+k for k in LAWS)
PAR=re.compile(r'\\pard\\plain\s+\\s(\d+)([^\s]*)(?: |\s)')
ART=re.compile(r'^Artikel\s+(\d+[a-z]?(?:[.:]\d+[a-z]?)*)(?:\.(?=\s|$)|\s|$)',re.I)
# Explicit glossary introductions, not generic uses of the words 'verstaan onder'.
SCOPE=re.compile(r'^(?:\d+\.\s+)?(?:In |Voor de toepassing van ).{1,250}?\bword(?:t|en)\b.{0,100}?\bverstaan onder:\s*(.*)$',re.I)
TERM=re.compile(r'^(?:(?:[a-z]{1,2}\.|[–—-])\s+)?([\w][\w \-/().,–’\'«»+%]{0,179}):\s*(.*)$',re.UNICODE)
# A positive, explicit one-term definition; never import a negative exception.
SINGLE=re.compile(r'^((?:\d+\.\s+)?(?:In |Voor de toepassing van ).{1,250}?\bwordt\s+onder\s+)([^:]{1,180}?)\s+verstaan:\s*(.+)$',re.I)
DATE_HINT=re.compile(r'(?:zoals\s+.{0,90}?\s+luidde\s+(?:onmiddellijk\s+)?(?:voor|vóór)\s+(?:de\s+)?inwerkingtreding\s+van\s+(?:de\s+)?Omgevingswet|(?:31\s+december\s+2023|31[.-]12[.-]2023|2023-12-31))',re.I)

def sha(raw):return hashlib.sha256(raw).hexdigest()
def normalize(s):return ' '.join(s.split())
def is_historical(v):return v.get('permitted_use')==USE and v.get('version_date')==DATE

def term_match(s):
    m=TERM.fullmatch(s)
    if not m:return None
    t=m[1].strip()
    # Reject paragraph prose and nested continuation labels mistaken for terms.
    if re.match(r'^(?:\d+\.\s|In |Voor de toepassing |Onder |Indien |Wanneer |Het bepaalde |Dit |Deze |De volgende )',t):return None
    return t.strip('«»'),m[2]

def extract(path):
    # Reuse the RTF literal decoder already used for national source comparison;
    # unlike unrtf's plain-text conversion it preserves escaped en dashes.
    from rtf_decoder import decode
    raw=path.read_bytes();s=raw.decode('latin1');ms=list(PAR.finditer(s));did=path.name[:11]
    if did not in LAWS:raise ValueError('Unexpected historical act: '+path.name)
    def data(i):
        m=ms[i];end=ms[i+1].start() if i+1<len(ms) else len(s)
        return {'start':m.start(),'end':end,'style':int(m[1]),'controls':m[2],'raw':s[m.start():end]}
    head=decode(s[:ms[min(4,len(ms)-1)].start()]);valid=re.search(r'Geldend van (\d{2}-\d{2}-\d{4}) t/m (\d{2}-\d{2}-\d{4})',head)
    if not valid or LAWS[did] not in head:raise ValueError('No matching RTF title/validity: '+path.name)
    start,end=[datetime.datetime.strptime(x,'%d-%m-%Y').date() for x in valid.groups()]
    if not start<=datetime.date.fromisoformat(DATE)<=end:raise ValueError('Wrong historical validity: '+path.name)
    ps=[]
    for i in range(len(ms)):
        p=data(i);p['text']=decode(p['raw']);p['table']='\\trowd' in p['raw'] or '\\intbl' in p['raw'];ps.append(p)
    report={'document_id':did,'title':LAWS[did],'file':path.name,'sha256':sha(raw),'url':f'https://wetten.overheid.nl/{did}/{DATE}','valid_from':start.isoformat(),'valid_to':end.isoformat(),'scopes':0,'skipped_scopes':[],'skipped_entries':[],'entries':0}
    rows=[];appendix='';article='';article_no=None;section='';seen=set()
    def add(term,scope,scope_p,fragments):
        if not fragments:return
        body='\n'.join(p['text'] for p in fragments).strip()
        if (not body or not body.endswith((';','.')) or '?' in term or '\ufffd' in body or len(body)>30000 or any(p['table'] for p in fragments)):
            report['skipped_entries'].append({'term':term,'article':article,'offset':fragments[0]['start'],'reason':'Incomplete, ambiguous or non-text entry'});return
        address=' / '.join(x for x in (appendix,article or section) if x)
        if not address:
            report['skipped_entries'].append({'term':term,'offset':fragments[0]['start'],'reason':'No addressable legal heading'});return
        ref=f"{path.name} | {address} | scope bytes {scope_p['start']}:{scope_p['end']} | entry bytes {fragments[0]['start']}:{fragments[-1]['end']}"
        key=(address,scope_p['start'],fragments[0]['start'],term.casefold())
        if key in seen:raise ValueError('Duplicate historical definition: '+str(key))
        seen.add(key)
        rows.append((f'HIST:{did}',did,KIND,article_no,term,address+' / '+scope,body,ref,report['sha256'],valid[0],'DISCOVERY_ONLY_RTF_HISTORICAL'))
    for i,p in enumerate(ps):
        t=p['text'];style=p['style']
        if style in (44,45):
            if t.startswith('Bijlage'):
                appendix=t;article='';article_no=None;section=''
            elif (a:=ART.match(t)):
                article=t;article_no=a[1]
            elif t.startswith(('Hoofdstuk','Afdeling','Paragraaf','§','Titel')):
                section=t;article='';article_no=None
            continue
        if p['table'] or not (article or appendix or section):continue
        scope=SCOPE.fullmatch(t)
        if scope and not re.search(r'\b(?:niet|symbolen|tabel)\b',t[:t.lower().find('verstaan onder:')],re.I):
            report['scopes']+=1
            inline=scope[1].strip();intro=t[:len(t)-len(inline)].strip() if inline else t
            if inline:
                tm=term_match(inline)
                if tm:add(tm[0],intro,p,[p]) # exact full paragraph contains scope + inline definition
                else:report['skipped_scopes'].append({'article':article,'offset':p['start'],'reason':'No identifiable inline term','text':t[:300]})
                continue
            if i+1>=len(ps):continue
            j=i+1
            while j<len(ps) and not ps[j]['text'] and not ps[j]['table'] and ps[j]['style'] not in (29,44,45):j+=1
            if j>=len(ps):continue
            base=ps[j]['style'];first=term_match(ps[j]['text'])
            if base not in (31,39,40,41) or not first:
                report['skipped_scopes'].append({'article':article,'offset':p['start'],'reason':'No identifiable colon-delimited definition list','text':t[:300]});continue
            entries=[];active=None
            while j<len(ps):
                q=ps[j];qtext=q['text'];qstyle=q['style']
                if qstyle in (29,44,45) or q['table'] or re.match(r'^\d+\.\s',qtext) or SCOPE.fullmatch(qtext) or SINGLE.fullmatch(qtext):break
                if not qtext:
                    j+=1;continue
                tm=term_match(qtext) if qstyle==base else None
                if tm:
                    if active:entries.append(active)
                    active=(tm[0],[q])
                elif active and qstyle>base and qstyle in (39,40,41,42,43):
                    active[1].append(q)
                elif active and qstyle==base and re.match(r'^[a-z]',qtext) and len(active[1])>1 and not active[1][-1]['text'].endswith('.'):
                    # RTF's return to the term's indentation after a nested list,
                    # e.g. 'die een afvalstof is ...;' in the autowrak definition.
                    active[1].append(q)
                else:
                    report['skipped_scopes'].append({'article':article,'offset':q['start'],'reason':'Unrecognized continuation or end of glossary','text':qtext[:300]});break
                j+=1
            if active:entries.append(active)
            # Refuse the last entry when the following paragraph is deeper but
            # unsupported: it might contain an omitted qualification.
            if j<len(ps) and ps[j]['style']>base and ps[j]['style'] not in (29,44,45) and entries:
                report['skipped_entries'].append({'article':article,'term':entries[-1][0],'offset':entries[-1][1][0]['start'],'reason':'Unsupported continuation'});entries.pop()
            for term,fragments in entries:add(term,intro,p,fragments)
        elif (single:=SINGLE.fullmatch(t)) and not re.search(r'\b(?:niet|mede|tabel|symbolen)\b',t[:t.lower().find('verstaan:')],re.I):
            # This standalone paragraph is a complete explicitly scoped definition.
            if t.endswith('.') and (i+1==len(ps) or ps[i+1]['style'] in (29,44,45)):
                term=single[2].strip(' «»')
                if len(term.split())<=20 and not re.search(r'\b(?:worden|wordt|als bedoeld)\b',term):
                    report['scopes']+=1;add(term,single[1]+term+' verstaan:',p,[p])
    report['entries']=len(rows)
    return rows,report

def build(root):
    root=Path(root);raw=source_paths.historical(root);dbpath=source_paths.keyword_index(root)/'legal_search.sqlite';mp=dbpath.with_suffix('.manifest.json');manifest=json.loads(mp.read_text());files=sorted(raw.glob('*.rtf'))
    if len(files)!=len(LAWS) or {p.name[:11] for p in files}!=set(LAWS):raise ValueError('Incomplete or ambiguous historical source set')
    rows=[];reports=[]
    for p in files:
        entries,report=extract(p);rows.extend(entries);reports.append(report)
    if not all(r['entries'] for r in reports):raise ValueError('No definitions for: '+str([r['title'] for r in reports if not r['entries']]))
    with sqlite3.connect(dbpath) as db:
        if db.execute('SELECT count(*) FROM records WHERE kind=?',(KIND,)).fetchone()[0]:raise ValueError('Historical definitions already indexed; rebuild from active catalogue')
        db.executemany('INSERT INTO records(law,document_id,kind,article,heading,context,body,source_ref,raw_sha256,validity,status) VALUES (?,?,?,?,?,?,?,?,?,?,?)',rows)
        db.execute("INSERT INTO search(search) VALUES('rebuild')")
    manifest['historical_definition_date']=DATE;manifest['historical_sources']={r['document_id']:{k:r[k] for k in ('title','file','sha256','url','valid_from','valid_to')} for r in reports}
    manifest['historical_definition_policy']='Explicit definition entries only; RTF-normalized text, original scope and byte address. Discovery only until verification and explicit historical applicability.'
    for r in reports:manifest['counts']['HIST:'+r['document_id']+':'+KIND]=r['entries']
    manifest['records']+=len(rows);mp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    (source_paths.verification(root)/'historical_definition_extraction.private.json').write_text(json.dumps({'date':DATE,'total':len(rows),'sources':reports},ensure_ascii=False,indent=2)+'\n')
    return reports

def make_record(row,manifest):
    src=manifest['historical_sources'][row['document_id']];assert row['kind']==KIND and row['raw_sha256']==src['sha256']
    address,scope=row['context'].rsplit(' / ',1)
    # Include the exact paragraph/entry address, not SQLite IDs, in identity.
    address_id=sha(row['source_ref'].encode())[:20]
    sid=f"KW:{row['document_id']}@{DATE}:definition:{address_id}:{quote(row['heading'],safe='')}"
    return sid,{'source_id':sid,'kind':'Begrip','article_id':sid,'parent_ids':[],
        'text':row['body'],'heading':address+' / '+row['heading'],'definition_scope':scope,'definition_term':row['heading'],
        'article_number':row['article'],'document_id':row['document_id'],'document_abbreviation':row['law'],'document_title':src['title'],
        'origin':src['url'],'official_url':src['url'],'version':row['document_id']+'@'+DATE,'version_date':DATE,'permitted_use':USE,
        'historical_status':'HISTORICAL_DEFINITION_DISCOVERY_ONLY','verification_status':'UNVERIFIED','alignment_status':'UNVERIFIED',
        'source_sha256':row['raw_sha256'],'raw_file':src['file'],
        'verification_evidence':{'source_ref':row['source_ref'],'validity':row['validity'],'index_record_id':row['id'],'scope_text':scope,
          'note':'Historical definition only; independently verify exact text, structure, and applicability of the explicit reference before approval.'}}

def source_anchor(source,definition):
    """Recognize a narrow, explicit dated reference to the same act/article/term.
    No fuzzy temporal equivalence or implicit borrowing. Do not treat parent text
    containing unrelated definitions as an anchor if the date occurs elsewhere.
    """
    if is_historical(source) or source.get('kind') in ('STTR','official_document') or not definition.get('article_number') or definition.get('heading','').startswith('Bijlage'):return False
    if (source.get('version_date')!='2024-01-01' and '2024-01-01' not in source.get('version','')) or source.get('alignment_status') not in ('ALIGNED','UNVERIFIED',None):return False
    title=re.escape(definition['document_title']);number=re.escape(definition['article_number']);term=re.escape(normalize(definition['definition_term']))
    # Keep the term, citation and date in the same semicolon-delimited clause.
    citation=re.compile(r'\b(?:artikel|art\.)\s+'+number+r'(?![\w.:])(?:\s*,\s*[^;]{0,70}?)?\s+van\s+(?:de |het )?'+title+r'(?!\w)',re.I)
    for clause in re.split(r'[;\n]',normalize(source.get('text',''))):
        for m in citation.finditer(clause):
            before=clause[max(0,m.start()-220):m.start()];after=clause[m.end():m.end()+220]
            if re.search(r'(?<!\w)'+term+r'(?!\w)',before,re.I) and re.search(r'\b(?:als bedoeld in|zoals bedoeld in|in de zin van|omschreven in|gedefinieerd in)\s*$',before,re.I) and DATE_HINT.search(after):return True
    return False

def anchors(definition,sources):return sorted(k for k,v in sources.items() if source_anchor(v,definition))

def requested_document(doc):
    d=normalize(doc).casefold()
    for k,title in LAWS.items():
        if d in (k.casefold(),('HIST:'+k).casefold(),title.casefold()):return k
    return None

def explicit_matches(request,records,sources):
    """Existing DIRECT_LOOKUP, with no arbitrary historical article retrieval.
    A concrete current source anchor determines the historical term(s).
    """
    if request.get('request_type') not in ('DIRECT_LOOKUP','DEFINITION_LOOKUP'):return None
    did=requested_document(request.get('document',''));q=request.get('query','');doc=request.get('document','')
    # Do not silently fall back to active law for an explicitly historical lookup.
    qualified=doc.upper().startswith('HIST:') or bool(DATE_HINT.search(q))
    if not did or request.get('source_ids'):return [] if qualified else None
    # Explicit qualified form or a direct article reference backed by active law.
    date_tokens=re.findall(r'\b(?:\d{4}-\d{2}-\d{2}|\d{2}[.-]\d{2}[.-]\d{4})\b',q)
    if any(d not in (DATE,'31-12-2023','31.12.2023') for d in date_tokens):return [] if qualified else None
    m=re.match(r'^\s*(?:artikel|article|art\.?)?\s*(\d+[a-z]?(?:[.:]\d+[a-z]?)*)(?=\s|;|,|$)',q,re.I)
    if not m:return [] if qualified else None
    num=m[1];requested_term=None
    rest=q[m.end():].strip()
    if rest and not (rest.startswith(';') or DATE_HINT.search(rest)):
        return [] if qualified else None
    # Exact named term is optional; the current provision must still establish it.
    termq=re.search(r'[;,]\s*(?:definition|definitie|begrip)(?:\s+van|\s+of)?\s+(.+?)(?=\s+zoals\b|\s+as\b|[;,]|$)',q,re.I)
    if termq:requested_term=normalize(termq[1]).strip('\"«»‘’').casefold()
    result=[]
    for sid,v in records.items():
        if not is_historical(v) or v['document_id']!=did or v.get('article_number')!=num:continue
        if requested_term and normalize(v['definition_term']).casefold()!=requested_term:continue
        if anchors(v,sources):result.append(sid)
    return sorted(result) if result or qualified else None

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).parent);a=p.parse_args()
    rr=build(a.root);print(json.dumps({r['title']:r['entries'] for r in rr},ensure_ascii=False,indent=2));print('Total',sum(r['entries'] for r in rr))
