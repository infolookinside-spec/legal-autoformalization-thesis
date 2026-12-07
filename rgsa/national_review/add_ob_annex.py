import csv,json,hashlib,subprocess,sys
from pathlib import Path
import fitz
root=Path(__file__).resolve().parent.parent; p=root/'national_review'; src=Path(sys.argv[1]); model='SR Permit - BouwwerkGebruiken'; sid='BWBR0041278@structural-candidate:2024-01-01:bijlage:V'; status='TABLE_OR_LAYOUT_REVIEW'; url='https://iplo.nl/publish/pages/191119/omgevingsbesluit-tekst-bij-inwerkingtreding-.pdf'
def read(f):return json.loads(f.read_text())
def write(f,x):f.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def csvupdate(f,fn):
 with f.open(encoding='utf-8-sig',newline='') as h:r=csv.DictReader(h); fields=r.fieldnames; rows=list(r)
 for x in rows:fn(x)
 with f.open('w',encoding='utf-8-sig',newline='') as h:w=csv.DictWriter(h,fieldnames=fields);w.writeheader();w.writerows(rows)
doc=fitz.open(src); assert len(doc)==121; assert 'BIJLAGE V BIJ DE ARTIKELEN' in doc[99].get_text(); assert 'BIJLAGE VI' in doc[117].get_text(); out=fitz.open();out.insert_pdf(doc,from_page=99,to_page=116); pdf=p/'structural/Ob_bijlage_V.pdf';out.save(pdf);out.close()
text=subprocess.check_output(['pdftotext','-layout',str(pdf),'-']).decode(); txt=p/'structural/Ob_bijlage_V.txt';txt.write_text(text); heading='Bijlage V bij de artikelen 11.6, 11.7 en 11.8 (mer-(beoordelings)plicht)'; reason='STTR input explanation points applicant to MER classification table; no specific project row selected. Retain as lookup candidate, not automatic corpus expansion.'
f=p/'structural_candidate_catalog.json';d=read(f);d[sid]={'source_id':sid,'kind':'Bijlage','text':text,'heading':heading,'origin':url,'version':'BWBR0041278@structural-candidate:2024-01-01','historical_status':status,'source_sha256':sha(src),'source_file':src.name,'page_start':100,'page_end':117,'extract_pdf':'structural/Ob_bijlage_V.pdf','extract_sha256':sha(pdf),'document_id':'BWBR0041278','document_title':'Omgevingsbesluit','document_abbreviation':'Ob','parent_ids':[]};write(f,d)
f=p/'structural_model_map.json';d=read(f);d[model]=list(dict.fromkeys(d.get(model,[])+[sid]));write(f,d)
def review(x):
 if x.get('law')=='Ob' and x.get('target')=='V':x.update(source_id=sid,reason=reason)
csvupdate(p/'model_source_review.csv',review)
def structural(x):
 if x.get('law')=='Ob' and x.get('target')=='V':x.update(text_status='EXTRACTED',structural_status=status,heading=heading,structural_file='structural/Ob_bijlage_V.txt',local_source=src.name,review_note=reason)
csvupdate(p/'structural_review.csv',structural)
def remaining(x):
 if x['law']=='Ob':x.update(status='EXTRACTED_SCOPE_REVIEW',note=reason+' Pages 100–117; PDF retained.')
csvupdate(p/'remaining_source_checks.csv',remaining)
f=p/'model_supplements'/f'{model}.json';d=read(f);d['structural_candidate_ids']=list(dict.fromkeys(d['structural_candidate_ids']+[sid]));[review(x) for x in d['review_items']];write(f,d)
f=root/'prepared/packages'/f'{model}.json';d=read(f);r=d['audit_only']['national_source_candidate_review'];r['structural_source_ids']=list(dict.fromkeys(r['structural_source_ids']+[sid]));write(f,d)
m=root/'prepared/manifest.json';d=read(m);next(x for x in d if x['model_id']==model)['package_sha256']=sha(f);write(m,d)
f=p/'summary.json';d=read(f);d['structural_catalog_records']=len(read(p/'structural_candidate_catalog.json'));d['structural_statuses'].pop('NOT_IN_LOCAL_FILES',None);d['structural_statuses'][status]=sum(x['structural_status']==status for x in csv.DictReader(open(p/'structural_review.csv',encoding='utf-8-sig')));write(f,d)
f=p/'README.md';s=f.read_text();s=s.replace('The remaining unavailable target is Ob Bijlage V (source URL in `remaining_source_checks.csv`).','Ob Bijlage V is now extracted from the user-supplied consolidated PDF (pages 100–117), with original table layout preserved in a separate PDF. All 12 structural targets have source material or successor candidates.');s+='\n## Ob annex follow-up\nRun `python national_review/add_ob_annex.py /path/to/omgevingsbesluit-tekst-bij-inwerkingtreding-.pdf` after the original reproduction steps. The annex remains lookup-only; candidate complexity values intentionally unchanged.\n';f.write_text(s)
assert all(sha(root/'prepared/packages'/f"{x['model_id']}.json")==x['package_sha256'] for x in read(m));print('81 package digests verified; annex pages:',len(fitz.open(pdf)))
