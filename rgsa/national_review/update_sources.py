#!/usr/bin/env python3
"""Build candidate supplements, never approve sources or change reference models."""
import argparse,csv,json,re,hashlib,sys,shutil
from collections import defaultdict,Counter
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--rgsa',type=Path,required=True);p.add_argument('--previous',type=Path,required=True);p.add_argument('--work',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();out=a.out;out.mkdir(exist_ok=True);sys.path.insert(0,str(a.rgsa));import legal_complexity as lc
read=lc.read;dump=lc.dump
cat=read(a.previous/'candidate_external_catalog.json');seed=read(a.previous/'candidate_model_seed_sources.json');initial=read(a.rgsa/'prepared/source_catalog.json');rows=list(csv.DictReader(open(a.previous/'article_extraction_report.csv',encoding='utf-8-sig')));ev=list(csv.DictReader(open(a.rgsa/'source_inventory/national_reference_occurrences.csv',encoding='utf-8-sig')))
meta={('Bbl','2.15f'):('2020-10-28','publication_date','https://zoek.officielebekendmakingen.nl/stb-2020-400.html'),('Abm','6.43'):('2016-01-01','user_reported_effective_from','https://www.wetten-overheid.nl/wet/BWBR0022762/artikel/6.43'),('Bbk','47'):('2022-05-06','snapshot_start','https://wetten.overheid.nl/BWBR0022929/2022-05-06/0/Hoofdstuk4/Afdeling2/Paragraaf1/Artikel47'),('Bbk','57'):('2022-05-06','snapshot_start','https://wetten.overheid.nl/BWBR0022929/2022-05-06/0/Hoofdstuk4/Afdeling2/Paragraaf2/Artikel57'),('Bal','4.1057'):('','unknown_publication_candidate','https://zoek.officielebekendmakingen.nl/stb-2018-293.html'),('Wm','5.12'):('2023-12-06','snapshot_start','https://wetten.overheid.nl/BWBR0003245/2023-12-06/0/Hoofdstuk5/Titeldeel5.2/Paragraaf5.2.3/Artikel5.12')}
for r in rows:
 k=(r['law'],r['target']);
 if r['kind']!='artikel' or k not in meta:continue
 date,basis,url=meta[k];f=out/'historical'/('_'.join(k)+'.txt');text=f.read_text().strip();sid=f"{r['bwb_id']}@candidate:{date or 'undated'}:article:{k[1]}";digest=hashlib.sha256(f.read_bytes()).hexdigest()
 cat[sid]={'source_id':sid,'kind':'Artikel','text':text,'heading':text.splitlines()[0],'article_number':k[1],'article_id':sid,'parent_ids':[],'document_id':r['bwb_id'],'document_title':r['title'],'document_abbreviation':k[0],'origin':url,'version':sid.split(':article:')[0],'historical_status':'USER_SUPPLIED_TRANSCRIPTION_UNVERIFIED_ALIGNMENT','source_sha256':digest,'raw_file':'historical/'+f.name,'version_date':date or None,'date_basis':basis}
 for m in r['all_models'].split(' | '):
  if m:seed.setdefault(m,[]).append(sid)
 r.update(extraction_status='EXTRACTED_USER_SUPPLIED_HISTORICAL',extracted_file='historical/'+f.name,source_file='user_supplied_text',raw_sha256=digest,source_version_date=date,source_origin=url,review_note='Transcribed user-supplied text; alignment and exact transcription not independently certified.')
# Structural targets: retain exact local excerpts separately, with boundaries and provenance.
struct=[];structcat={};structmap=defaultdict(list); (out/'structural').mkdir(exist_ok=True)
for r in rows:
 if r['kind']=='artikel':continue
 law,kind,num=r['law'],r['kind'],r['target'];status='DOCUMENT_SCOPE_REVIEW' if kind=='document' else 'NOT_IN_LOCAL_FILES';heading='';text='';origin=r['dated_document_url'];f=None;lines=[];i=j=None
 if kind!='document':
  fs=list((a.work/'text').glob(r['bwb_id']+'*.txt'))
  if law=='Ggo':fs=list((a.work/'text').glob('Staatsblad 2014*'));origin='https://zoek.officielebekendmakingen.nl/stb-2014-157.html'
  if len(fs)==1:
   f=fs[0];lines=f.read_text().splitlines();prefix={'bijlage':'Bijlage','hoofdstuk':'Hoofdstuk','paragraaf':'§','tabel':'Tabel'}[kind];pat=rf'^\s*{prefix}\s+{re.escape(num)}(?=[\s.,:]|$)';hits=[n for n,l in enumerate(lines) if re.match(pat,l,re.I)]
   if law=='Ggo':hits=[n for n in hits if 'behorende bij artikel 2.2' in lines[n]]
   if len(hits)==1:
    i=hits[0];heading=lines[i].strip();endpat={'bijlage':r'^\s*Bijlage\s+(?:[IVXLCDM]+[a-z]?|\d+)(?=[\s.,:]|$)','hoofdstuk':r'^\s*Hoofdstuk\s+\d+\b','paragraaf':r'^\s*(?:§\s*\d|Hoofdstuk\s+\d|Afdeling\s+\d)','tabel':r'^\s*2\.\s+Geluidwerende maatregelen'}[kind];j=next((n for n in range(i+1,len(lines)) if re.match(endpat,lines[n])),len(lines));text='\n'.join(lines[i:j]).strip();status='LOCATED_SCOPE_REVIEW'
    if re.match(r'^\s*\[?Vervallen\b','\n'.join(text.splitlines()[1:]).strip(),re.I):status='REPEALED_HISTORICAL_TEXT_REQUIRED'
    elif kind=='hoofdstuk':status='BROAD_SCOPE_NO_AUTO_INCLUDE'
    elif law=='Bal' and kind=='paragraaf':status='NUMBERING_OR_SCOPE_REVIEW'
    elif law=='Ggo':status='ORIGINAL_PUBLICATION_ALIGNMENT_REVIEW'
    elif kind in ('bijlage','tabel'):status='TABLE_OR_LAYOUT_REVIEW'
   elif hits:status='AMBIGUOUS_HEADINGS'
 if text:
  fn=f'{law}_{kind}_{num}.txt';(out/'structural'/fn).write_text(text+'\n');sid=f"{r['bwb_id']}@structural-candidate:{'2014-publication' if law=='Ggo' else '2024-01-01'}:{kind}:{num}"; rec={'source_id':sid,'kind':{'bijlage':'Bijlage','tabel':'Tabel'}.get(kind,'external_legal'),'text':text,'heading':heading,'origin':origin,'version':sid.split(':'+kind+':')[0],'historical_status':status,'source_sha256':hashlib.sha256(f.read_bytes()).hexdigest(),'source_file':f.name,'line_start':i+1,'line_end':j,'document_id':r['bwb_id'],'document_title':r['title'],'document_abbreviation':law,'parent_ids':[]};structcat[sid]=rec
  for m in r['all_models'].split(' | '):
   if m:structmap[m].append(sid)
 else:fn=''
 struct.append({**r,'structural_status':status,'heading':heading,'structural_file':('structural/'+fn if fn else ''),'source_origin':origin,'local_source':f.name if f else '', 'line_start':i+1 if i is not None else '', 'line_end':j if j is not None else ''})
# Verified numbering correspondences, not automatic legal equivalence.
renumber=[]
for old,new,url in [('XXV','IVi','https://zoek.officielebekendmakingen.nl/stcrt-2021-15868.html'),('XXVII','XVIIIc','https://zoek.officielebekendmakingen.nl/stcrt-2021-34636.html')]:
 r=next(r for r in struct if r['law']=='Or' and r['target']==old); f=next((a.work/'text').glob('BWBR0045528*.txt')); lines=f.read_text().splitlines();i=next(i for i,l in enumerate(lines) if re.match(r'^Bijlage '+new+r'(?=[ .:]|$)',l));j=next((n for n in range(i+1,len(lines)) if re.match(r'^Bijlage [IVXLCDM]+[a-z]?(?=[ .:]|$)',lines[n])),len(lines));text='\n'.join(lines[i:j]).strip();fn=f'Or_bijlage_{new}.txt';(out/'structural'/fn).write_text(text+'\n');sid=f'BWBR0045528@structural-candidate:2024-01-01:bijlage:{new}';structcat[sid]={'source_id':sid,'kind':'Bijlage','text':text,'heading':lines[i],'origin':'https://wetten.overheid.nl/BWBR0045528/2024-01-01','version':'BWBR0045528@structural-candidate:2024-01-01','historical_status':'RENUMBERED_SUCCESSOR_SCOPE_AND_VERSION_REVIEW','source_sha256':hashlib.sha256(f.read_bytes()).hexdigest(),'source_file':f.name,'line_start':i+1,'line_end':j,'document_id':'BWBR0045528','document_title':'Omgevingsregeling','document_abbreviation':'Or','parent_ids':[],'old_number':old,'renumbering_evidence_url':url}
 for m in r['all_models'].split(' | '):structmap[m].append(sid)
 r['structural_status']='RENUMBERED_SUCCESSOR_EXTRACTED_REVIEW';r['review_note']=f'Successor {new} extracted; numbering evidence {url}; historic content equivalence and table/formula completeness pending.'
 renumber.append({'law':'Or','old':old,'new':new,'source_id':sid,'evidence_url':url,'models':r['all_models']})
dump(out/'structural_renumbering.json',renumber)
# Per-model review: no automatic approval. Direct DMN evidence is diagnostic only, never prompt material.
index=defaultdict(list)
for e in ev:index[e['model_id'],e['law'],e['kind'],e['target']].append(e)
byid={(v['document_abbreviation'],v['article_number']):s for s,v in cat.items()};review=[];metrics=[];occ=[];scoped_metrics=[];scoped_occ=[]; (out/'model_supplements').mkdir(exist_ok=True);(out/'prepared_review_packages').mkdir(exist_ok=True)
scopes={'AfscheidingDakterras':'g','AnderBouwwerkBouwen':'r','Dakkapel':'b','DakraamAndereLichtvoorz':'c','Erfafscheiding':'j','GewoonOnderhoud':'a','KozijnBouwen':'e','SportSpeeltBouwen':'i','TuinmeubilairBouwen':'h','VlaggenmastBouwen':'l','Zonnecollector':'d','ZonweringBouwen':'f'}
for pp in sorted((a.rgsa/'prepared/packages').glob('*.json')):
 pkg=read(pp);m=pkg['model_id'];base=[initial[s] for s in dict.fromkeys(pkg['audit_only']['initial_source_ids'])];ids=list(dict.fromkeys(seed.get(m,[])));records=[cat[s] for s in ids];scoped=[];rr=[]
 for r in rows:
  if m not in r['all_models'].split(' | '):continue
  k=(r['law'],r['kind'],r['target']);ee=index[m,*k];orig=sorted({x['evidence_origin'] for x in ee});sid=byid.get((k[0],k[2])) if k[1]=='artikel' else None;action='REVIEW_EXPLICIT_REFERENCE' if ee else 'REVIEW_INHERITED_ACTIVITY_REFERENCE';reason='Reference evidence is not proof of normative necessity.'
  if k[1]=='document':action='NO_AUTOMATIC_EXPANSION';reason='Document-only citation; determine required provision.'
  elif k[1]!='artikel':action='STRUCTURAL_SCOPE_REVIEW';reason='Check section boundaries, date and actual relevant rows.'
  elif (k[0],k[2])==('Abm','6.43'):action='HISTORICAL_CONTEXT_CANDIDATE';reason='Repeal list; review transitional applicability before inclusion.'
  elif k[0]=='Bbl' and k[2] in ('2.15f','2.29'):action='VERSION_AND_SUBDIVISION_REVIEW';reason='Do not double-count alternative versions; compare referenced subparagraphs.'
  elif (k[0],k[2])==('Bal','16.4'):action='AUTHORITY_SCOPE_REVIEW';reason='Check water abstraction relevance against source citation.'
  elif 'DMN_NODE_LABEL' in orig:action='DIRECT_AUTHORITY_EVIDENCE_REVIEW'
  q={'model_id':m,'law':k[0],'kind':k[1],'target':k[2],'source_id':sid or '', 'action':action,'reason':reason,'evidence_origins':' | '.join(orig),'evidence':' | '.join(dict.fromkeys(x['evidence'] for x in ee)), 'source_url':r['source_origin'] or r['dated_document_url']};rr.append(q);review.append(q)
 # Sensitivity scenario: historical repeal list omitted, old Bbl targeted spans instead of both versions.
 old=next((v for v in records if v['document_abbreviation']=='Bbl' and v['article_number']=='2.15f'),None)
 for v in records:
  k=(v['document_abbreviation'],v['article_number']);
  if k==('Abm','6.43'):continue
  if k==('Bbl','2.29') and old:continue
  if k==('Bbl','2.15f') and m.split(' - ',1)[-1] in scopes:
   letter=scopes[m.split(' - ',1)[-1]];t=v['text'];hits=list(re.finditer(r'(?m)^([a-r])\. ',t));h=next(x for x in hits if x.group(1)==letter);end=next((x.start() for x in hits if x.start()>h.start()),len(t));span=t[:hits[0].start()]+t[h.start():end];v={**v,'source_id':v['source_id']+':candidate-scope:'+letter,'text':span,'parent_ids':[v['source_id']],'derived_from':v['source_id'],'selected_subdivision':letter}
  scoped.append(v)
 x,y=lc.measure_model(m,base+records,{**initial,**cat},'INITIAL_PLUS_ALL_ARTICLE_CANDIDATES');metrics.append(x);occ.extend(y)
 x2,y2=lc.measure_model(m,base+scoped,{**initial,**cat},'SENSITIVITY_SCOPED_BBL_EXCLUDE_ABM643');scoped_metrics.append(x2);scoped_occ.extend(y2)
 supp={'model_id':m,'status':'UNREVIEWED_NOT_PROMPT_READY','national_article_source_ids':ids,'national_article_candidates':records,'structural_candidate_ids':structmap.get(m,[]),'review_items':rr,'draft_metrics_all_articles':x,'draft_metrics_sensitivity':x2,'sensitivity_source_records':scoped};dump(out/'model_supplements'/pp.name,supp)
 # Keep candidates inside audit_only, not the initial legal corpus / formalization prompt.
 pkg['audit_only']['national_source_candidate_review']={'article_source_ids':ids,'structural_source_ids':structmap.get(m,[]),'supplement':'national_review/model_supplements/'+pp.name,'status':'UNAPPROVED'};dump(out/'prepared_review_packages'/pp.name,pkg)
def csvout(path,rs):
 with open(path,'w',encoding='utf-8-sig',newline='') as f:w=csv.DictWriter(f,fieldnames=list(rs[0]));w.writeheader();w.writerows(rs)
csvout(out/'article_extraction_report.csv',rows);csvout(out/'structural_review.csv',struct);csvout(out/'model_source_review.csv',review)
for name,ms,os in [('all_articles',metrics,occ),('sensitivity',scoped_metrics,scoped_occ)]:lc.csvout(out/f'complexity_metrics_{name}.csv',ms,lc.METRIC_FIELDS);lc.csvout(out/f'complexity_occurrences_{name}.csv',os,lc.OCC_FIELDS)
dump(out/'candidate_external_catalog.json',cat);dump(out/'candidate_model_seed_sources.json',seed);dump(out/'structural_candidate_catalog.json',structcat);dump(out/'structural_model_map.json',dict(structmap));summary={'models':len(metrics),'article_catalog_count':len(cat),'models_with_article_candidates':sum(bool(seed.get(x['model_id'])) for x in metrics),'structural_statuses':dict(Counter(r['structural_status'] for r in struct)),'model_review_rows':len(review),'structural_targets':sum(r['kind']!='document' for r in struct),'document_targets':sum(r['kind']=='document' for r in struct),'status':'UNREVIEWED_NOT_PROMPT_READY'};dump(out/'summary.json',summary);print(summary)
