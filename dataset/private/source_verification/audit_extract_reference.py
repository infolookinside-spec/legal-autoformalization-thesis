import json,re,hashlib, pathlib,zipfile
from bs4 import BeautifulSoup
from lxml import etree
root=pathlib.Path('/mnt/data/work512/rgsa_v512'); work=pathlib.Path('/mnt/data/verification512_work'); out=pathlib.Path('/mnt/data/source_verification_v512');out.mkdir(exist_ok=True)
q=json.load(open('/tmp/queue512.json')); d=json.load(open('/tmp/source512.json'))
norm=lambda s:re.sub(r'\s+',' ',s).strip()
sha=lambda b:hashlib.sha256(b).hexdigest()
results=[]
for doc in sorted({v['document_id'] for v in d.values() if 'raw_file' in v}):
 p=next((work/'converted').glob(doc+'*')); soup=BeautifulSoup(p.read_bytes(),'lxml'); ps=soup.find_all('p'); texts=[norm(t.get_text()) for t in ps];
 for e in q:
  v=d[e['source_id']];
  if v.get('document_id')!=doc:continue
  heading=v.get('definition_term',v.get('heading')); term=v.get('definition_term'); text=norm(v['text']); matches=[i for i,t in enumerate(texts) if (t.startswith(term+':') if term else t==norm(heading))]; candidates=[]
  for i in matches:
   for j in range(i+1,min(i+100,len(ps))+1):
    joined=norm(' '.join(texts[i:j]));
    if joined==text:
     candidates.append((i,j));break
    if not text.startswith(joined):break
  print(doc,heading,'matches',matches,'exact',candidates)
  if not candidates:
   for i in matches[:2]:print('ACTUAL',texts[i:i+8]);print('EXPECTED',text)
  for i,j in candidates:
   print('  context',texts[max(0,i-2):i], 'NEXT',texts[j:j+2]);print('  styles',[(texts[k][:55],ps[k].get('style')) for k in range(i,j) if texts[k]])
  raw=work/'raw'/v['raw_file'];
  results.append(dict(source_id=e['source_id'],source_fingerprint=e['source_fingerprint'],text_sha256=e['text_sha256'],structure_sha256=e['structure_sha256'],heading=heading,raw_file=raw.name,raw_sha256=sha(raw.read_bytes()),raw_hash_matches=sha(raw.read_bytes())==v['source_sha256'],validity_header=texts[:6],scope_found=norm(v.get('definition_scope','')) in norm(' '.join(texts)) if term else None,exact_matches=[dict(start=i,end=j,paragraphs=[dict(text=texts[k],style=ps[k].get('style')) for k in range(i,j)],next=texts[j:j+3]) for i,j in candidates],frozen_text=v['text'],text_hash_matches=sha(v['text'].encode())==e['text_sha256']))
json.dump(results,open(out/'national_comparison.json','w'),indent=2,ensure_ascii=False)
