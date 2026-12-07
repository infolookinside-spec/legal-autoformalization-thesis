#!/usr/bin/env python3
"""Build the historical curated graph and apply the document-boundary scope. No LLM calls.
Do not rerun on a later verified release unless deliberately regenerating all source evidence.
Inputs: archived audit evidence, official snapshots converted to TXT and HTML, KOOP ZIP.
Text extraction is verified separately from historical applicability and layout. Unknowns fail closed.
"""
import argparse, csv, re, json, hashlib, collections, copy, zipfile, datetime
from pathlib import Path
from lxml import etree, html
import upgrade_v31, rgsa_legacy as legacy
from structural_scope_v362 import classify
ROOT=Path(__file__).resolve().parent; E=ROOT/'verification_v362'; DATE='2024-01-01'
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def dump(p,x):Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def rows(p):return list(csv.DictReader(Path(p).open(encoding='utf-8-sig')))
def sha(b):return hashlib.sha256(b).hexdigest()
def ts(t):return sha(t.encode())
def norm(t):return ' '.join(t.split())
def keynorm(t):return re.sub(r'^(Artikel\s+[\w.:]+?)\.(?=\s|$)',r'\1',norm(t))
HEAD=re.compile(r'^Artikel\s+(\d+[a-z]?(?:[.:]\d+[a-z]?)*)(?:\.(?=\s|$))?(?=\s|$)')
SECTION=re.compile(r'^(?:Hoofdstuk|Afdeling|Titel|Paragraaf|Bijlage|Slotbepaling)\s+(?:[\dIVXLC]+|[A-Z])(?:[.\s]|$)|^§\s*\d')
REPEAL=re.compile(r'^\s*(?:\[?Vervallen\b|\[?Dit artikel treedt niet meer in werking\b|\[?Vervalt\b)',re.I)
LAW={'Abm':'BWBR0022762','Bal':'BWBR0041330','Bbk':'BWBR0022929','Bbl':'BWBR0041297','Bkl':'BWBR0041313','Ggo':'BWBR0035090','IwOw':'BWBR0043660','Or':'BWBR0045528','Ow':'BWBR0037885','Wbb':'BWBR0003994','Wd':'BWBR0030250','Wm':'BWBR0003245'}
REN={('Bbl','2.15f'):('Bbl','2.29'),('Bbl','2.15g'):('Bbl','2.30'),('Bal','4.1057'):('Bal','4.1058')}
STRUCTREN={'BWBR0045528@structural-candidate:2024-01-01:bijlage:XXV':'BWBR0045528@structural-candidate:2024-01-01:bijlage:IVi','BWBR0045528@structural-candidate:2024-01-01:bijlage:XXVII':'BWBR0045528@structural-candidate:2024-01-01:bijlage:XVIIIc'}
def dmy(x):return datetime.date.fromisoformat(x).isoformat() if re.fullmatch(r'\d{4}-\d\d-\d\d',x) else datetime.datetime.strptime(x,'%d-%m-%Y').date().isoformat()
def dates(name):
 m=re.search(r'geldend_van_(\d\d-\d\d-\d{4})_tm_(\d{4}-\d\d-\d\d|\d\d-\d\d-\d{4}|heden)',name)
 return (dmy(m[1]),dmy(m[2]) if m[2]!='heden' else '9999-12-31') if m else (None,None)
def active(a,b):return bool(a and a<=DATE<=b)
def clean_pdf_lines(lines):
 # Filter only identifiable printed page headers/footers. No legal sentence rewriting.
 return [x for x in lines if not re.fullmatch(r'\s*(?:\d+\s*(?:van|/)\s*\d+|\d+|Pagina\s+\d+.*|Omgevingswet\s*\|\s*\d+|https?://wetten\.overheid\.nl/\S+|\d\d-\d\d-\d{4}\s+\d\d:\d\d)\s*',x,re.I)]
def txt_index(p):
 lines=p.read_text(encoding='utf-8-sig').replace('\f','\n').splitlines(); breaks=[i for i,l in enumerate(lines) if HEAD.match(l.strip()) or SECTION.match(l.strip())]; res=collections.defaultdict(list)
 for a,b in zip(breaks,breaks[1:]+[len(lines)]):
  m=HEAD.match(lines[a].strip());
  if m:res[m[1]].append((a+1,b,'\n'.join(lines[a:b]).strip()))
 return res
def html_index(p):
 doc=html.parse(str(p)); body=doc.find('body'); nodes=list(body); res=collections.defaultdict(list)
 # LibreOffice HTML has the original heading as a bold paragraph, and explicit indentation.
 heading=lambda n: norm(n.text_content()) if n.tag in ('p','h1','h2','h3','h4','h5','h6') else ''
 breaks=[i for i,n in enumerate(nodes) if HEAD.match(heading(n)) or SECTION.match(heading(n))]
 for a,b in zip(breaks,breaks[1:]+[len(nodes)]):
  m=HEAD.match(heading(nodes[a]));
  if not m:continue
  ns=nodes[a:b]; txt='\n'.join(norm(n.text_content()) for n in ns if norm(n.text_content())); markup=''.join(etree.tostring(n,encoding='unicode',method='html',with_tail=False) for n in ns)
  risk=any(n.tag in ('table','img','ol','ul','dl','object','math') or n.xpath('.//table|.//img|.//sup|.//sub|.//ol|.//ul|.//dl|.//object|.//math') for n in ns)
  res[m[1]].append((a,b,txt,markup,risk))
 return res

def main(a):
 out=E; raw=Path(a.raw); text=Path(a.text); htmlroot=Path(a.html); rawfiles={p.stem:p for p in raw.iterdir() if p.is_file()}; indexes={}; hindexes={}
 for p in sorted(text.glob('*.txt')):indexes[p.stem]=txt_index(p)
 for p in sorted(htmlroot.glob('*.html')):hindexes[p.stem]=html_index(p)
 old=read(ROOT/'national_review/external_catalog_v312_verified.json'); local=read(ROOT/'prepared/source_catalog.json'); pkg={p.stem:read(p) for p in (ROOT/'prepared/packages').glob('*.json')}; registry=read(E/'stage4_registry.json'); prior={r['source_id']:r for r in registry['records']}; temporal={r['source_id']:r for r in rows(E/'source_temporal_review.csv')}; inv=rows(E/'inventory_164_updated.csv'); links=rows(E/'curated_model_target_links.csv'); eu={(r['law'],r['article']):r for r in rows(E/'new_article_extracts.csv')};
 assert len(pkg)==81 and len(inv)==164 and len(links)==467
 assert registry['national_catalog_sha256']==sha((ROOT/'national_review/external_catalog_v312_verified.json').read_bytes()) and registry['local_catalog_sha256']==sha((ROOT/'prepared/source_catalog.json').read_bytes())
 raw_xml=(ROOT/'prepared/legal_sources/consolidaties.xml').read_bytes(); koop=zipfile.ZipFile(a.koop).read('consolidaties.xml'); x=etree.fromstring(raw_xml); y=etree.fromstring(koop)
 def signature(el):return [(n.tag,tuple(sorted(n.attrib.items())),len(n),norm(n.text or ''),norm(n.tail or '')) for n in el.iter() if isinstance(n.tag,str)]
 assert signature(x)==signature(y), 'KOOP comparison failed'; assert legacy.catalog(raw_xml,next(iter(local.values()))['origin'])==local
 xml_by={n.get('wId'):n for n in x.iter() if n.get('wId')}; kinds={'Artikel','Lid','Li','Begrip','Divisietekst','Divisie'}
 # Local text with table/sup/sub must not be certified as flat text. Exact XML retained in prepared.
 locchecks={}; layout_risk=set()
 for sid,v in local.items():
  base=v.get('derived_from',sid); el=xml_by[base]
  def risk(n):
   if not isinstance(n.tag,str):return False
   if etree.QName(n).localname in ('table','sup','sub','Noot'):return True
   return any(risk(c) for c in n if not(v['kind']=='lead_in' and c.get('wId') and etree.QName(c).localname in kinds))
  flagged=risk(el)
  if flagged:layout_risk.add(sid)
  locchecks[sid]={'text_sha256':ts(v['text']),'verification_status':'UNVERIFIED' if flagged else 'VERIFIED','alignment_status':'ALIGNED','text_verified':True,'structure_verified':not flagged,'evidence':'Reproduced from Graus XML; ordered tree equal to supplied KOOP XML; formatting risk in flat projection' if flagged else 'Reproduced from Graus XML; ordered tree equal to supplied KOOP XML','reference_date':DATE}
 roots={}; catalogue={}; report=[]; mapping={}; evidence_dir=E/'structured_evidence';evidence_dir.mkdir(exist_ok=True)
 oldroots={k:v for k,v in old.items() if not v.get('parent_ids')}
 old_article={(v['document_abbreviation'],v['article_number']):k for k,v in oldroots.items() if v['kind']=='Artikel'}
 for law,n in old_article:LAW.setdefault(law,oldroots[old_article[(law,n)]]['document_id'])
 for r in eu.values():LAW.setdefault(r['law'],r['document_id'])
 # Index only article identities in the frozen inventory + Level-0 records + explicit successor candidates.
 keys=set(old_article)|{(r['target_law'],r['target_article']) for r in inv if r['target_law']!='Op'}|set(REN.values())
 def get_sources(law,n):
  did=LAW.get(law); results=[]
  for stem,idx in indexes.items():
   if law=='Ow':match=stem.startswith('omgevingswet-tekst-bij-inwerkingtreding') or 'BWBR0037885' in stem
   else:match=did and did in stem
   if not match or stem not in rawfiles:continue
   p=rawfiles[stem]; start,end=dates(stem)
   if law=='Ow' or law=='Wd' and p.suffix=='.pdf':start,end=DATE,DATE
   for a1,b,t in idx.get(n,[]):
    body=t.split('\n',1)[-1] if '\n' in t else ''
    if REPEAL.match(body):continue
    hs=hindexes.get(stem,{}).get(n,[]); hmatch=[z for z in hs if norm(z[2])==norm(t)];
    results.append({'raw':p,'start':start,'end':end,'active':active(start,end),'lines':[a1,b],'text':t,'html':hmatch[0] if len(hmatch)==1 else None,'html_candidates':len(hs),'stem':stem})
  return results
 for law,n in sorted(keys):
  orig_id=old_article.get((law,n));orig=oldroots.get(orig_id,{}); choices=get_sources(law,n); activec=[z for z in choices if z['active']]; historical=[z for z in choices if not z['active']]; status='UNVERIFIED'; align='UNVERIFIED'; text_ok=False; layout_ok=False; rawhash=None; source_note=[]; extra={}; version_start=None; version_end=None
  # For explicitly historical primary sources choose last official pre-commencement edition, not arbitrary 2024 repeal.
  tc=temporal.get(orig_id,{}).get('temporal_class',''); old_historical=tc in ('EXPLICIT_HISTORICAL_DEPENDENCY','REPEALED_REFERENCE_REVIEW','REMAP_TO_2024','REMAP_CHANGED_NORM_REVIEW')
  preferred=activec if activec and not old_historical else historical or activec
  chosen=None
  if preferred:
   # Prefer matched text/HTML and most recent historical interval. For Ow prefer the original supplied dated IPLO PDF.
   preferred=sorted(preferred,key=lambda z:(z['end'] or '',z['start'] or '',bool(z['html']),z['stem'].startswith('omgevingswet-tekst'),bool(orig and keynorm(orig['text'])==keynorm(z['text']))),reverse=True)
   chosen=preferred[0]; p=chosen['raw']; t=chosen['text']; version_start=chosen['start'];version_end=chosen['end'];rawhash=sha(p.read_bytes()); did=LAW[law];
   if chosen['html']:
    text_ok=True; layout_ok=not chosen['html'][4]; markup=chosen['html'][3]; fn=sha((law+':'+n+':'+p.name).encode())[:20]+'.html';(evidence_dir/fn).write_text(markup);extra['structured_evidence']='verification_v362/structured_evidence/'+fn;extra['structured_evidence_sha256']=ts(markup); source_note.append('TXT/HTML exact normalized text agreement, same supplied RTF; explicit list labels and indentation retained in HTML.');
    if not layout_ok:source_note.append('Table, formula, list container or special-format layout needs separate verification.')
   elif p.suffix=='.pdf':
    # Use previously compared text when hash-pinned and independently corroborated. Do not certify a new PDF extraction solely from its heading.
    if orig and prior.get(orig_id,{}).get('text_sha256')==ts(orig['text']) and prior[orig_id].get('text_comparison') in ('EXACT_NORMALIZED','FORMATTING_DIFFERENCE_REVIEWED') and law=='Ow':
     # IPLO PDF uses punctuation after lid numbers, whereas wetten.nl PDF uses aligned numbers. Compare normalized text after only heading/label punctuation normalization.
     def pn(z):return re.sub(r'(?m)^\s*(\d+)\.?(?=\s)',r'\1 ',z) # layout-only labels
     compare=lambda z:keynorm(pn(z))
     matches=[w for w in choices if compare(w['text'])==compare(orig['text'])];
     if matches or compare(t)==compare(orig['text']):
      t=orig['text'];text_ok=True;layout_ok=not re.search(r'\b(?:tabel|formule)\s+\d',t,re.I);source_note.append('Hash-pinned Stage 2/4 comparison to two official Ow PDFs; normalized label formatting only.')
   else:source_note.append('No exact HTML/TXT match; extraction remains candidate.')
   # Do not silently choose conflicting effective extracts of the same article.
   variants={keynorm(z['text']) for z in preferred if z['start']==chosen['start'] and z['stem']==chosen['stem']}
   if len(variants)>1:text_ok=False;layout_ok=False;source_note.append('Multiple non-identical heading candidates in the same file.')
   origin='https://wetten.overheid.nl/'+did+'/'+(DATE if chosen['active'] else (version_end if version_end and version_end!='9999-12-31' else version_start or ''))
   if chosen['active']:align='ALIGNED';
   source_note.append('Supplied official dated document; file SHA-256 recorded. No online signature/authentication claimed.')
   extra.update(raw_file=p.name,source_sha256=rawhash,source_line_range=chosen['lines'],official_url=origin)
  elif (law,n) in eu and not eu[(law,n)]['document_id'].startswith('BWBR'):
   e=eu[(law,n)];p=raw/e['source'];assert sha(p.read_bytes())==e['source_sha256'];ep=E/'laws4_articles'/Path(e['extract']).name;assert sha(ep.read_bytes())==e['extract_sha256'];t=ep.read_text().strip();did=e['document_id']; origin=next((r['official_url'] for r in inv if (r['target_law'],r['target_article'])==(law,n)), 'https://eur-lex.europa.eu/');rawhash=e['source_sha256'];extra.update(raw_file=p.name,source_sha256=rawhash,source_locator=e['locator'],official_url=origin);source_note.append('EU article candidate pinned to supplied HTML; consolidation and target identity pending.');version_start=e['version'];
  elif orig:
   t=orig['text'];did=orig['document_id'];origin=orig['origin'];version_start=orig.get('version_date') or 'historical';source_note.append('Archived historical text only; not reapproved against base date.');rawhash=orig.get('source_sha256');
  else:
   report.append({'law':law,'article':n,'status':'MISSING_EXACT_EXTRACT','source_id':None});continue
  # All text stays literal. Replace old record with a fresh date-qualified root when actual edition differs.
  sid=orig_id or f'{did}@v362:{version_start}:article:{n}'
  if orig_id and (law,n) in REN:align='UNVERIFIED' # legacy retained privately, excluded by scope mapping
  if text_ok and layout_ok:status='VERIFIED'
  if status!='VERIFIED':align='UNVERIFIED'
  v={**{k:val for k,val in orig.items() if k not in ('verification_evidence','alignment_model_id','derived_from','span_start','span_end')},**extra,'source_id':sid,'kind':'Artikel','article_id':sid,'parent_ids':[],'text':t,'heading':t.splitlines()[0],'article_number':n,'document_id':did,'document_title':orig.get('document_title') or law,'document_abbreviation':law,'origin':origin,'version':did+'@'+str(version_start),'version_date':version_start,'valid_to':version_end,'historical_status':'SUPPLIED_SNAPSHOT_V362','verification_status':status,'alignment_status':align,'verification_evidence':{'text_sha256':ts(t),'text_verified':text_ok,'structure_verified':layout_ok,'raw_sha256':rawhash,'reference_date':DATE,'notes':source_note}}
  # Preserve only known family annotations from original, not earlier model-scoped approvals.
  fragments=upgrade_v31.split_article(v)
  for k,w in fragments.items():
   if k!=sid:
    assert w['text']==t[w['span_start']:w['span_end']]
    if w['kind']=='Li' and re.match(r'^\s*\d+\.?\s',w['text']) and len(w['parent_ids'])==1:w['kind']='Lid'
    # With no proven layout, no descendant is promoted merely for matching a character span.
    w.update(verification_status=status,alignment_status=align)
   catalogue[k]=w
  roots[(law,n)]=sid
  report.append({'law':law,'article':n,'source_id':sid,'text_sha256':ts(t),'text_verified':text_ok,'structure_verified':layout_ok,'verification_status':status,'alignment_status':align,'valid_from':version_start,'valid_to':version_end,'raw_file':extra.get('raw_file'),'raw_sha256':rawhash,'notes':source_note,'fragments':len(fragments)})
 # Preserve structural candidates as lookup material only; never mark flat tables/formulae verified.
 for sid,v in oldroots.items():
  if v['kind']!='Artikel':catalogue[sid]={**v,'verification_status':'UNVERIFIED','alignment_status':'UNVERIFIED','verification_evidence':{'text_sha256':ts(v['text']),'reference_date':DATE,'notes':['Prior source comparison retained; structural or temporal verification pending.']}}
 # Build the scope from frozen evidence. Exact root identity rather than arbitrary document access.
 oldseed=read(ROOT/'national_review/candidate_model_seed_sources_v311.json'); oldstruct=read(ROOT/'national_review/structural_model_map.json'); lookup={('Op',k.rsplit('__art_',1)[-1]):k for k,v in local.items() if v['kind']=='Artikel'};lookup.update(roots)
 for oldkey,newkey in REN.items():
  if newkey in roots:lookup[oldkey]=roots[newkey]
 for (law,n),sid in lookup.items():mapping[f'{law}|{n}']=sid
 old_to_new={k:lookup.get((v['document_abbreviation'],v['article_number']),k) for k,v in oldroots.items() if v['kind']=='Artikel'};old_to_new.update(STRUCTREN)
 model_scopes={}; seedmap={}; resolved_links=[]; structural_provenance=[]
 structural_occurrences=rows(ROOT/'source_inventory/national_reference_occurrences.csv'); structural_renumbering=read(ROOT/'national_review/structural_renumbering.json')
 for mid,p in sorted(pkg.items()):
  local0=set(p['audit_only']['initial_source_ids']); raw0=set(oldseed.get(mid,[])); ext0={old_to_new.get(k,k) for k in raw0}; structs={old_to_new.get(k,k) for k in oldstruct.get(mid,[])}; missing=[]; edges=[]; lv1=set();
  for r in links:
   if r['model_id']!=mid:continue
   evidence_roots=set(r['source_ids'].split(' | ')); assert {old_to_new.get(k,k) for k in evidence_roots}<=local0|ext0, (mid,evidence_roots)
   target=lookup.get((r['target_law'],r['target_article']));
   edge={'source_roots':sorted(evidence_roots),'effective_source_roots':sorted(old_to_new.get(k,k) for k in evidence_roots),'law':r['target_law'],'article':r['target_article'],'target_id':target,'level':0 if target in local0|ext0 else 1}
   if target:lv1.add(target)
   else:missing.append(edge)
   edges.append(edge);resolved_links.append({'model_id':mid,**edge})
  # Reclassify the already-curated structural roots; retain original article edges.
  st0,st1,st_edges,st_evidence=classify(mid,structs,local0|ext0,catalogue,structural_occurrences,structural_renumbering);structural_provenance.extend(st_evidence)
  model_scopes[mid]={'level0_article_ids':sorted(local0|ext0),'level0_structural_ids':st0,'level1_article_ids':sorted(lv1-local0-ext0-structs),'level1_structural_ids':st1,'reference_edges':edges,'structural_reference_edges':st_edges,'unresolved_targets':missing}
  seedmap[mid]=sorted(ext0)
 # Fix scope and provenance hashes; local overlay is private and not part of original prepared data.
 dump(E/'local_verification.json',locchecks);dump(E/'article_verification_report.json',report);dump(E/'model_reference_edges.json',resolved_links);dump(E/'historical_id_resolution.json',old_to_new);dump(E/'structural_scope_provenance.json',structural_provenance)
 cp=ROOT/'national_review/external_catalog_v362_verified.json';dump(cp,catalogue);dump(ROOT/'national_review/candidate_model_seed_sources_v362.json',seedmap)
 policy={'schema':'rgsa-one-hop-v362','legal_reference_date':DATE,'max_reference_depth':1,'prepared_catalog_sha256':sha((ROOT/'prepared/source_catalog.json').read_bytes()),'prepared_manifest_sha256':sha((ROOT/'prepared/manifest.json').read_bytes()),'external_catalog_sha256':sha(cp.read_bytes()),'local_verification_sha256':sha((E/'local_verification.json').read_bytes()),'models':model_scopes,'limitations':['Explicit article references from the frozen curated audit; no exhaustive implicit or structural Level-1 claim.','Historical-only sources need model-specific alignment approval; complex layout not certified; EU consolidation pending.','Old Bbl numbers resolved to 2024 counterpart; changed Bal/Or successors require substantive review, not assumed equivalence.']}
 dump(ROOT/'source_policy_v362.json',policy)
 c=collections.Counter((r.get('verification_status','MISSING'),r.get('alignment_status','MISSING')) for r in report);summary={'models':len(pkg),'inventory_targets':len(inv),'model_edges':len(resolved_links),'unresolved_edges':sum(not r['target_id'] for r in resolved_links),'external_article_roots':len(roots),'external_records':len(catalogue),'article_status_counts':{'/'.join(k):v for k,v in c.items()},'local_records':len(local),'local_flat_layout_risk_records':len(layout_risk),'target_texts_present':sum((r['target_law'],r['target_article']) in lookup for r in inv),'reference_date':DATE};dump(E/'summary.json',summary);print(json.dumps(summary,indent=2))
 # Reclassify the generated reviewed graph; do not leave the obsolete scope active.
 import scope_boundary_v362 as boundary
 boundary.E.mkdir(exist_ok=True);dump(boundary.E/'previous_policy.json',policy);boundary.main()
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--raw',required=True);p.add_argument('--text',required=True);p.add_argument('--html',required=True);p.add_argument('--koop',required=True);main(p.parse_args())
