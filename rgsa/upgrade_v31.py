"""Conservative lossless external indexing. No inferred table cell boundaries."""
import json,re,copy
from pathlib import Path
ROOT=Path(__file__).parent

def split_article(rec):
    root=rec['source_id']; text=rec['text']; out={root:rec}
    # Preserve exact substrings, including indentation and labels. Only explicit line markers.
    pattern=re.compile(r'(?m)^([ \t]*)([0-9]+[°˚][.]?|[0-9]+[.]?|[a-z][.]|[ivxlcdm]+[.]|[–-])(?:[ \t]+)(?=\S)')
    matches=list(pattern.finditer(text)); stack=[]; nodes=[]
    def level(label):
        if label.rstrip('.').endswith(('°','˚')):return 3
        if label in ('–','-'):return 5
        if label.rstrip('.').isdigit():return 1
        if len(label.rstrip('.'))==1:return 2
        return 4
    for m in matches:
        lab=m[2];lv=level(lab)
        # roman i, v, x after numbered subitem are nested, not letter siblings
        if lab in ('i.','v.','x.') and stack and stack[-1]['level'] in (3,4) and (lab=='i.' or stack[-1]['level']==4):lv=4
        # For explicitly indented transcriptions, distinguish nested roman labels from outer letters.
        if m[1] and any(x['indent']<len(m[1].expandtabs(4)) for x in stack):
            if lab in ('i.','v.','x.') and len(m[1].expandtabs(4))>=4:lv=4
        if not m[1] and text.startswith('Artikel 2.15f') and lab in ('i.','v.','x.'):lv=2
        while stack and stack[-1]['level']>=lv:stack.pop()['end']=m.start()
        parent=stack[-1]['id'] if stack else root
        sid=f'{parent}/item-{lab.rstrip(".")}-{m.start()}'
        n={'id':sid,'start':m.start(),'end':len(text),'level':lv,'indent':len(m[1].expandtabs(4)),'parents':[x['id'] for x in reversed(stack)]+[root]};nodes.append(n);stack.append(n)
    def add(sid,start,end,parents,kind):
        if not text[start:end].strip():return
        out[sid]={**rec,'source_id':sid,'article_id':root,'parent_ids':parents,'kind':kind,'text':text[start:end],'heading':rec.get('heading') if start==0 else None,'span_start':start,'span_end':end,'verification_status':'UNVERIFIED','alignment_status':'UNVERIFIED'}
    for n in nodes:
        add(n['id'],n['start'],n['end'],n['parents'],'Li')
    for n in [{'id':root,'start':0,'end':len(text),'parents':[]}]+nodes:
        children=[c for c in nodes if c['parents'][0]==n['id']]
        if children:add(n['id']+'/lead_in',n['start'],children[0]['start'],[n['id']]+n['parents'],'lead_in')
    return out

def build():
    p=ROOT/'national_review'; art=json.loads((p/'candidate_external_catalog.json').read_text());struct=json.loads((p/'structural_candidate_catalog.json').read_text());out={}
    for k,v in art.items():out.update(split_article(v))
    # Structural records discoverable by exact ID; do not seed huge annexes/chapters automatically.
    out.update(struct)
    for v in out.values():
        v.setdefault('verification_status','UNVERIFIED');v.setdefault('alignment_status','UNVERIFIED')
    ren=json.loads((p/'structural_renumbering.json').read_text());ren.append({'law':'Bbl','old':'2.15f','new':'2.29','evidence_url':'https://zoek.officielebekendmakingen.nl/stb-2022-145.html','alignment_status':'NUMBER_MAPPING_ONLY'})
    for r in ren:
        family=r['law']+':'+r['old']+'->'+r['new']
        for k,v in out.items():
            base=v.get('article_id') or k
            if v.get('document_abbreviation')==r['law'] and base.rsplit(':',1)[-1] in (r['old'],r['new']):
                v.update(historical_family=family,historical_variant=base,renumbering_evidence_url=r['evidence_url'])
    (p/'external_catalog_v31.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
    (p/'historical_registry_v31.json').write_text(json.dumps(ren,indent=2))
    print(len(out),'records')
if __name__=='__main__':build()
