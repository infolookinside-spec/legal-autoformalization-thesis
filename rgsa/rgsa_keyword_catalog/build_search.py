#!/usr/bin/env python3
"""Build a discovery-only, article-level SQLite FTS5 index. Requires unrtf."""
import argparse, hashlib, json, re, sqlite3, subprocess, tempfile, zipfile
from pathlib import Path
from collections import Counter
LAWS={'BWBR0005537':'Awb','BWBR0037885':'Ow','BWBR0041278':'Ob','BWBR0041297':'Bbl','BWBR0041313':'Bkl','BWBR0041330':'Bal','BWBR0045528':'Or'}
DATE='2024-01-01'
HEAD=re.compile(rb"(\\pard\\plain\s+\\s(?:44|45)[^\s]* )(?=(?:Artikel\s+\d|Bijlage\b|Hoofdstuk\b|Afdeling\b|Paragraaf\b|Titel\b|Subparagraaf\b|\\'a7))")
MARK='RGSAHEADINGMARKER9876'
DEFINITION_MARK='RGSADEFINITIONSTART9876'
# The two RTF templates use different styles for top-level glossary terms.
# A nested list item or nested italic concept is not a new glossary entry.
GLOSSARY_STYLE={'BWBR0041313':31,'BWBR0041330':31}
ART=re.compile(r'^Artikel\s+(\d+[a-zA-Z0-9]*(?:[.:]\d+[a-zA-Z0-9]*)*)(?:\.(?=\s|$)|\s|$)')
def sha(b):return hashlib.sha256(b).hexdigest()
def parse(raw,name,full=False,glossary=False):
    marked,n=HEAD.subn(lambda m:m[1]+MARK.encode()+b' ',raw)
    terms=0
    if glossary:
        style=GLOSSARY_STYLE.get(Path(name).name[:11],39)
        top=re.compile(rb'(\\pard\\plain\s+\\s'+str(style).encode()+rb'(?=[\\ ])[^\s]* )(?=(?:(?:\{\\cs23\\tab \}\s*)?\{\s*\\cs9\\i |(?!(?:Voor de toepassing|In )\b)[A-Za-z0-9][A-Za-z0-9 \-/().,]{0,149}:))')
        marked,terms=top.subn(lambda m:m[1]+DEFINITION_MARK.encode()+b' ',marked)
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'marked.rtf';p.write_bytes(marked)
        out=subprocess.run(['unrtf','--text','--nopict',str(p)],check=True,capture_output=True).stdout.decode('cp1252',errors='replace')
    assert out.count(MARK)==n,(name,n,out.count(MARK))
    if glossary:assert out.count(DEFINITION_MARK)==terms,(name,terms,out.count(DEFINITION_MARK))
    assert "'geldig op' 01-01-2024" in out,name
    header=out.split(MARK,1)[0]; valid=re.search(r'Geldend van [^\n]+',header).group(0)
    context=[]; app=None
    for part in out.split(MARK)[1:]:
        part=part.strip(); heading,_,body=part.partition('\n'); heading=heading.strip(); body=body.strip()
        if heading.startswith('Bijlage'):
            app=heading;context=[heading]; kind='appendix'; number=None
        elif (m:=ART.match(heading)):
            kind='appendix_article' if app else 'article';number=m[1]
        else:
            if heading.startswith('Hoofdstuk'):context=[heading]
            elif heading.startswith(('Afdeling','Titel')):context=context[:1]+[heading]
            elif heading.startswith('§'):
                depth=3 if not heading.startswith('§§') else 4
                context=context[:depth-1]+[heading]
            else:context=context[:2]+[heading]
            kind='section';number=None
        # Keep large appendix / section text discoverable in bounded blocks; not evidence spans.
        text=body
        if not text and kind=='section':continue
        blocks=[text] if full or kind in ('article','appendix_article') else [text[i:i+6000] for i in range(0,max(1,len(text)),5500)]
        for j,block in enumerate(blocks):yield kind,number,heading, ' / '.join(context),block,valid,j

# Recognize only explicitly headed glossary sections in full (not overlapping)
# appendix extracts. Preserve the whole definition, including nested list items.
# Require a real uppercase, titled section followed by its own scope sentence.
# Do not mistake lowercase list items (notably Seveso-inrichting b.) for headings.
SECTION=re.compile(r'^([A-Z]\.[ \t]+\S[^\n]*)\n((?i:(?:Voor de toepassing van |In )[^\n]*verstaan onder:))[ \t]*$',re.M)
TERM=re.compile(r'^ *([\w][\w \-/().,–’\']{0,149}):[ \t]*',re.M)
MARKED_TERM=re.compile(r'^ *'+DEFINITION_MARK+r'[ \t]*(?:\n[ \t]*)?([^:\n]{1,250}):[ \t]*',re.M)

def glossary_entries(body,marked=False):
    sections=list(SECTION.finditer(body))
    for i,sec in enumerate(sections):
        section,scope=sec.group(1).strip(),sec.group(2).strip()
        if 'tabel' in scope.casefold() or 'symbolen' in section.casefold():continue
        end=sections[i+1].start() if i+1<len(sections) else len(body)
        content=body[sec.end():end]
        if marked:
            entries=list(MARKED_TERM.finditer(content))
        else:
            entries=[m for m in TERM.finditer(content) if not re.match(r'^[a-zA-Z]\.\s',m.group(1)) and not re.search(r'(?:^|\n)\s*(?:[a-zA-Z]|\d+)[.°)]\s*\n$',content[:m.start()])]
        for j,m in enumerate(entries):
            text=content[m.start():entries[j+1].start() if j+1<len(entries) else len(content)]
            # Preserve the original unrtf spelling and list structure. The marker
            # is a temporary extraction aid, never part of an indexed source.
            text=re.sub(r'^ *'+DEFINITION_MARK+r'[ \t]*\n','',text,flags=re.M).replace(DEFINITION_MARK+' ','').strip()
            term=m.group(1).strip()
            # Even an unreadable top-level term ends the preceding definition.
            # Keep the unreadable entry out rather than merging it into a different concept.
            if not TERM.fullmatch(term+':') or re.match(r'^[a-zA-Z]\.\s',term):continue
            if not text.endswith((';','.')) or '\ufffd' in text or len(text)>30000:continue
            yield section,scope,term,text

def append_definitions(archive,out,*,refresh=False,report_path=None):
    # Rebuild only the national glossary partition. Preserve existing SQLite IDs
    # for unchanged addresses, and for uniquely identifiable relocated entries.
    # No historical, article, municipal or verification records are modified.
    manifest_path=out.with_suffix('.manifest.json');manifest=json.loads(manifest_path.read_text())
    db=sqlite3.connect(out);db.row_factory=sqlite3.Row;counts=Counter();new={};report={'updated':[],'added':[],'removed':[]}
    columns=('law','document_id','kind','article','heading','context','body','source_ref','raw_sha256','validity','status')
    def key(row):return (row['document_id'],*row['context'].split(' / ',2)[:2],row['heading'].casefold())
    try:
        existing={key(row):dict(row) for row in db.execute("SELECT * FROM records WHERE kind='national_definition'")}
        with zipfile.ZipFile(archive) as z:
            for did,law in LAWS.items():
                name=manifest['sources'][did]['file'];raw=z.read(name);digest=sha(raw)
                assert digest==manifest['sources'][did]['sha256']
                for kind,no,heading,context,body,valid,j in parse(raw,name,full=True,glossary=True):
                    if kind!='appendix':continue
                    for section,scope,term,text in glossary_entries(body,marked=True):
                        ref=f'{name} | {heading} | {section} | {term}'
                        ctx=heading+' / '+section+' / '+scope
                        row=dict(zip(columns,(law,did,'national_definition',None,term,ctx,text,ref,digest,valid,'DISCOVERY_ONLY_RTF')))
                        k=key(row);assert k not in new,k;new[k]=row;counts[law]+=1
        assert all(counts[law] for law in LAWS.values() if law!='Awb'),'Missing national glossary extraction'
        pairs={k:k for k in new.keys()&existing.keys()}
        # A false section boundary can relocate a term. Only preserve an old ID
        # where the same document, appendix and term identify a unique pair.
        for k in sorted(new.keys()-pairs.keys()):
            old=[x for x in existing.keys()-pairs.values() if (x[0],x[1],x[3])==(k[0],k[1],k[3])]
            other=[x for x in new.keys()-pairs.keys() if (x[0],x[1],x[3])==(k[0],k[1],k[3])]
            if len(old)==len(other)==1:pairs[k]=old[0]
        for k,row in new.items():
            if k in pairs:
                before=existing[pairs[k]];after={**row,'id':before['id']}
                if before!=after:
                    assert refresh,('Existing glossary extraction changed',k)
                    db.execute('UPDATE records SET '+','.join(c+'=?' for c in columns)+' WHERE id=?',tuple(row[c] for c in columns)+(before['id'],))
                    report['updated'].append({'before':before,'after':after})
            else:
                rid=db.execute('INSERT INTO records('+','.join(columns)+') VALUES ('+','.join('?' for _ in columns)+')',tuple(row[c] for c in columns)).lastrowid
                report['added'].append({**row,'id':rid})
        for k in sorted(existing.keys()-pairs.values()):
            assert refresh,('Previously indexed definition missing from source extraction',k)
            row=existing[k];db.execute('DELETE FROM records WHERE id=?',(row['id'],));report['removed'].append(row)
        if any(report.values()):db.execute("INSERT INTO search(search) VALUES('rebuild')")
        db.commit()
    finally:db.close()
    for law,n in counts.items():manifest['counts'][law+':national_definition']=n
    manifest['records']+=len(report['added'])-len(report['removed']);manifest['definition_index_policy']='RTF top-level glossary term styles and explicitly titled scoped sections; preserve nested definition text in its parent; provisional only.'
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    if report_path:Path(report_path).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    return dict(counts)

def build(archive,local,out):
    if out.exists():raise FileExistsError(out)
    db=sqlite3.connect(out);db.execute('CREATE TABLE records (id INTEGER PRIMARY KEY, law TEXT, document_id TEXT, kind TEXT, article TEXT, heading TEXT, context TEXT, body TEXT, source_ref TEXT, raw_sha256 TEXT, validity TEXT, status TEXT)')
    db.execute("CREATE VIRTUAL TABLE search USING fts5(heading, context, body, content='records', content_rowid='id', tokenize='unicode61 remove_diacritics 2')")
    def add(*row):db.execute('INSERT INTO records(law,document_id,kind,article,heading,context,body,source_ref,raw_sha256,validity,status) VALUES (?,?,?,?,?,?,?,?,?,?,?)',row)
    manifest={}; counts=Counter()
    with zipfile.ZipFile(archive) as z:
        files={Path(n).name[:11]:n for n in z.namelist() if n.endswith('.rtf')};assert set(files)==set(LAWS)
        for did,law in LAWS.items():
            name=files[did];raw=z.read(name); digest=sha(raw);manifest[did]={'file':name,'sha256':digest,'url':f'https://wetten.overheid.nl/{did}/{DATE}'}
            for k,no,h,c,b,v,j in parse(raw,name):
                add(law,did,k,no,h,c,b,f'{name} | {h} | block {j}',digest,v,'DISCOVERY_ONLY_RTF');counts[(law,k)]+=1
    cat=json.loads(local.read_text());manifest['OP']={'file':local.name,'sha256':sha(local.read_bytes())}
    for sid,v in cat.items():
        if v['kind'] not in ('Artikel','Begrip'):continue
        h=v.get('heading','');m=ART.match(h); k='article' if v['kind']=='Artikel' else 'definition'
        add('OP','CVDR900076',k,m[1] if m else None,h,' / '.join(v.get('parent_ids',[])),v['text'],sid,v.get('source_sha256',''),v.get('version',''),'EXISTING_CATALOG_DISCOVERY');counts[('OP',k)]+=1
    db.execute("INSERT INTO search(search) VALUES('rebuild')");db.commit();db.close()
    summary={'date':DATE,'sources':manifest,'counts':{f'{law}:{k}':v for (law,k),v in sorted(counts.items())},'records':sum(counts.values()),'policy':'Discovery only. Resolve/verify exact legal provisions before adding to RGSA scope.'}
    out.with_suffix('.manifest.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print(json.dumps(summary['counts'],indent=2));print('Total base records',summary['records']);print('National definitions',append_definitions(archive,out))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('archive',type=Path);p.add_argument('local_catalog',type=Path);p.add_argument('output',type=Path);a=p.parse_args();build(a.archive,a.local_catalog,a.output)
