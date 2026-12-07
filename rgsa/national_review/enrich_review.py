#!/usr/bin/env python3
"""Prepare traceable evidence contexts and next-hop candidate references; no automatic expansion."""
import argparse,csv,json,re,sys
from pathlib import Path
from collections import Counter,defaultdict
ap=argparse.ArgumentParser();ap.add_argument('--rgsa',type=Path,required=True);ap.add_argument('--review',type=Path,required=True);a=ap.parse_args();p=a.review;sys.path.insert(0,str(a.rgsa));import legal_complexity as lc;import source_inventory as si
cat=lc.read(p/'candidate_external_catalog.json');seed=lc.read(p/'candidate_model_seed_sources.json');local=lc.read(a.rgsa/'prepared/source_catalog.json');ev=list(csv.DictReader(open(a.rgsa/'source_inventory/national_reference_occurrences.csv',encoding='utf-8-sig')));models=defaultdict(list)
for m,ids in seed.items():
 for sid in ids:models[sid].append(m)
# Preserve local evidence context independently of DMN evidence.
context=[]
for e in ev:
 t=local.get(e['evidence_id'],{}).get('text','');raw=e['evidence'];pos=t.lower().find(raw.lower()) if t else -1
 snippet=t[max(0,pos-180):pos+len(raw)+180] if pos>=0 else (t if len(t)<800 else t[:800]+' […]') if t else raw
 context.append({**e,'source_context':snippet,'context_exact_match':pos>=0,'evidence_usable_for_independent_scope_review':e['evidence_origin'] in ('INITIAL_LEGAL_TEXT','STTR_INPUT_METADATA')})
lc.csvout(p/'reference_evidence_context.csv',context,list(context[0]))
# Distinguish references explicitly tied to a known act from unqualified citations.
bykey={(v['document_abbreviation'],v['article_number']):sid for sid,v in cat.items()};links=[]
for sid,v in sorted(cat.items()):
 text=v['text'];off=lc.header_end(v,cat);body=text[off:];law=v['document_abbreviation'];num=v['article_number'];covered=[];seen=set()
 for code,k,n,ev,st in si.national_refs(body):
  if k=='document':continue
  target=bykey.get((code,n)) if k=='artikel' else None;key=(code,k,n,ev)
  if key in seen:continue
  seen.add(key);links.append({'source_id':sid,'source_law':law,'source_article':num,'target_law_candidate':code,'target_kind':k,'target_number':n,'matched_text':ev,'target_catalog_id':target or '', 'status':'EXPLICIT_KNOWN_AUTHORITY_REVIEW','resolution':'IN_ARTICLE_CATALOG' if target else 'NOT_IN_ARTICLE_CATALOG_OR_STRUCTURAL','affected_models':' | '.join(models[sid]),'target_url_candidate':si.target_info(code,k,n)['dated_document_url']})
  for hit in re.finditer(re.escape(ev),body,re.I):covered.append((hit.start(),hit.end()))
 for g in lc.reference_groups(body):
  if any(s<=g['start'] and e>=g['end'] for s,e in covered):continue
  for k,n in g['targets']:
   target=bykey.get((law,n)) if k=='artikel' else None;links.append({'source_id':sid,'source_law':law,'source_article':num,'target_law_candidate':law,'target_kind':k,'target_number':n,'matched_text':g['matched'],'target_catalog_id':target or '', 'status':'UNQUALIFIED_AUTHORITY_REVIEW','resolution':'POSSIBLE_SAME_ACT_ARTICLE' if target else 'UNRESOLVED_AUTHORITY_OR_TARGET','affected_models':' | '.join(models[sid]),'target_url_candidate':''})
lc.csvout(p/'next_hop_reference_candidates.csv',links,list(links[0]))
# Specific documented source gaps and observed successor mappings.
missing=[{'law':'Ob','target':'Bijlage V','status':'SOURCE_LOCATED_NOT_DOWNLOADED','url':'https://iplo.nl/publish/pages/191119/omgevingsbesluit-tekst-bij-inwerkingtreding-.pdf','note':'Official IPLO consolidated text for 2024-01-01. Container download failed. Select relevant project rows for SR Permit - BouwwerkGebruiken.'},{'law':'Or','target':'Bijlage XXV → IVi','status':'SUCCESSOR_EXTRACTED_NOT_EQUIVALENCE_VERIFIED','url':'https://zoek.officielebekendmakingen.nl/stcrt-2021-15868.html','note':'Original number retained as reference; successor extracted from user RTF.'},{'law':'Or','target':'Bijlage XXVII → XVIIIc','status':'SUCCESSOR_EXTRACTED_NOT_EQUIVALENCE_VERIFIED','url':'https://zoek.officielebekendmakingen.nl/stcrt-2021-34636.html','note':'Original number retained as reference; successor extracted from user RTF.'},{'law':'Bbl','target':'Artikel 2.15f → 2.29','status':'BOTH_TEXTS_RETAINED_NOT_EQUIVALENCE_VERIFIED','url':'https://zoek.officielebekendmakingen.nl/stb-2022-145.html','note':'Do not count both alternatives as if independent applicable law.'}]
lc.csvout(p/'remaining_source_checks.csv',missing,list(missing[0]));summary=lc.read(p/'summary.json');summary['next_hop_candidate_rows']=len(links);summary['reference_evidence_context_rows']=len(context);summary['structural_catalog_records']=len(lc.read(p/'structural_candidate_catalog.json'));lc.dump(p/'summary.json',summary);print(summary)
