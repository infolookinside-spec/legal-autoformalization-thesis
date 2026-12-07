import re, json,sys
from pathlib import Path
from lxml import html
R=Path(__file__).parent;sys.path.insert(0,str(R));import build_sources_v362 as b
TOKEN=re.compile(r"\\'(?:[0-9a-fA-F]{2})|\\[A-Za-z]+-?\d* ?|\\[^A-Za-z]|[{}]|[^\\{}]+")
def decode(s):
 out=[]; skip=0
 for m in TOKEN.finditer(s):
  t=m.group()
  if t in '{}':continue
  if t.startswith("\\'"):
   if skip:skip-=1;continue
   out.append(bytes([int(t[2:],16)]).decode('cp1252'));continue
  if t.startswith('\\'):
   w=re.fullmatch(r'\\([a-zA-Z]+)(-?\d+)? ?',t)
   if w:
    k,n=w.groups()
    if k=='u':out.append(chr(int(n)%65536));skip=1
    elif k in ('par','line','tab','row','cell'):out.append(' ')
    elif k=='endash':out.append('–')
    elif k=='emdash':out.append('—')
   elif t in ('\\~','\\-','\\_','\\{','\\}','\\\\'):
    out.append({'\\~':'\xa0','\\-':'\u00ad','\\_':'\u2011'}.get(t,t[1:]))
   continue
  if skip:t=t[skip:];skip=0
  out.append(t.encode('latin1').decode('cp1252'))
 return b.norm(''.join(out))
def segment(raw,n):
 heads=list(re.finditer(r'\\pard\\plain \\s45[^{}]*? Artikel (\d+[a-z]?(?:\.\d+[a-z]?)*)(?=[. }\\])',raw)); i,=[i for i,h in enumerate(heads) if h[1]==n];return raw[heads[i].start():heads[i+1].start() if i+1<len(heads) else len(raw)]
if __name__=='__main__':
 import difflib
 c=b.read(R/'national_review/external_catalog_v362_verified.json');r=b.read(R/'verification_v362/article_verification_report.json')
 for x in r:
  if not (x['text_verified'] and not x['structure_verified']):continue
  z=c[x['source_id']]; raw=(Path('/mnt/data/verify362/raw')/x['raw_file']).read_bytes().decode('latin1');s=segment(raw,x['article']);d=html.fragment_fromstring((R/z['structured_evidence']).read_text(),create_parent=True); rt=decode(s); tt=b.norm(z['text']); print(x['law'],x['article'],'exact raw decode',rt==tt)
  if rt!=tt: print('differences',[(tag,rt[i:j],tt[k:l]) for tag,i,j,k,l in difflib.SequenceMatcher(a=rt,b=tt,autojunk=False).get_opcodes() if tag!='equal'][:10])
  rr=[]
  for row in re.findall(r'\\trowd.*?\\row(?![a-z])',s,re.S):
   rr.append([decode(cell) for cell in re.split(r'\\cell(?![a-z])',row.split('\\intbl',1)[1])[:-1]])
  hr=[[b.norm(td.text_content()) for td in tr.xpath('./td|./th')] for tr in d.xpath('.//tr')]
  if rr:print('cells match',rr==hr,[(i,a,b_) for i,(a,b_) in enumerate(zip(rr,hr)) if a!=b_][:3])
  for rawtag,htmltag in [('sub','sub'),('super','sup')]:
   a=[decode(g) for g in re.findall(r'\\'+rawtag+r' (.*?)(?=})',s)];bb=[b.norm(e.text_content()) for e in d.xpath('.//'+htmltag)];
   if a!=bb:print('script mismatch',rawtag,a,bb)
