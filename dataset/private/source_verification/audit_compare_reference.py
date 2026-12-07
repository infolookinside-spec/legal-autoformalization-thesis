import json,re,hashlib, pathlib,zipfile,sys,collections
from bs4 import BeautifulSoup
from lxml import etree
root=pathlib.Path('/mnt/data/work512/rgsa_v512'); work=pathlib.Path('/mnt/data/verification512_work'); out=pathlib.Path('/mnt/data/source_verification_v512');sys.path.insert(0,str(root));import runtime,source_verification as sv
read=lambda p:json.loads(p.read_text()); dump=lambda p,x:p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n');norm=lambda s:re.sub(r'\s+',' ',s).strip();sha=lambda b:hashlib.sha256(b).hexdigest()
q=read(pathlib.Path('/tmp/queue512.json'));d=read(pathlib.Path('/tmp/source512.json'));rs=read(out/'national_comparison.json');by={r['source_id']:r for r in rs}
for r in rs:
 v=d[r['source_id']];assert r['raw_hash_matches'] and r['text_hash_matches'];assert '01-01-2024' in r['validity_header'][1];
 if not r['exact_matches']:
  assert v['article_number']=='3.148';p=next((work/'converted').glob(v['document_id']+'*'));ps=BeautifulSoup(p.read_bytes(),'lxml').find_all('p');ts=[norm(t.get_text()) for t in ps];i=ts.index(v['heading']);j=next(k for k in range(i+1,len(ts)) if ts[k].startswith('Artikel '));actual=norm(' '.join(ts[i:j]));expected=norm(v['text']);assert expected.replace('400kW','400 kW').replace('300kg','300 kg')==actual;r['unit_spacing_comparison']={'start':i,'end':j,'paragraphs':[{'text':ts[k],'style':ps[k].get('style')} for k in range(i,j)],'next':ts[j],'differences':['400kW -> 400 kW','300kg -> 300 kg']};r['conclusion']='MATCH_WITH_TWO_UNIT_SPACING_DIFFERENCES'
 else:
  assert len(r['exact_matches'])==1;r['conclusion']='MATCH_AFTER_WHITESPACE_NORMALIZATION';
 if v.get('definition_term'):
  p=next((work/'converted').glob(v['document_id']+'*'));ts=[norm(t.get_text()) for t in BeautifulSoup(p.read_bytes(),'lxml').find_all('p')];i=r['exact_matches'][0]['start'];heads=v['heading'].split(' / ')[:2];first=next(k for k in range(i-1,-1,-1) if ts[k]==norm(v['definition_scope']));assert ts[first-1]==norm(heads[1]);assert ts[first-2].replace('artikel1.1','artikel 1.1')==norm(heads[0]).replace('artikel1.1','artikel 1.1');r['definition_scope_evidence']=ts[first-2:first+1]
# municipal evidence
sid=next(k for k in d if k.startswith('gm'));v=d[sid];p=root/'prepared/legal_sources/consolidaties.xml';x=etree.parse(str(p)).xpath('//*[@wId=$s]',s=sid)[0];assert norm(''.join(x.itertext()))==norm(v['text']);assert sha(p.read_bytes())==v['source_sha256'];koop=read(root/'verification_v362/koop_comparison.json');assert koop['graus_xml_sha256']==sha(p.read_bytes()) and koop['differences']==[]
ls=x.xpath('.//*[local-name()="Lijst"]'); assert len(ls)==2;labels=lambda el:[norm(' '.join(t.xpath('./*[local-name()="LiNummer"]/text()'))) for t in el];assert labels(ls[0])==[f'{c}.' for c in 'abcdefghi'];assert labels(ls[1])==['1.','2.'];assert ls[1].getparent()==ls[0][1]; (out/'municipal_fragment.xml').write_bytes(etree.tostring(x,encoding='utf-8',pretty_print=True));dump(out/'municipal_comparison.json',{'source_id':sid,'text_match':True,'xml_sha256':sha(p.read_bytes()),'outer_labels':labels(ls[0]),'nested_under':'b.','inner_labels':labels(ls[1]),'koop_prior_comparison':koop,'limitation':'KOOP XML not independently reopened; prior comparison is linked by Graus XML hash. Flat text preserves markers, ordering, punctuation and conditional phrases, but not explicit XML nesting.'})
dump(out/'national_comparison.json',rs)
# all model dependencies, fingerprint and public text match, hash of original status queue and projection
runs={}
for zn in ('v511_full.zip','v512_non_normative_patch.zip'):
 z=zipfile.ZipFile('/mnt/data/'+zn)
 for n in z.namelist():
  if n.endswith('/source_verification_queue.private.json') and '/audit/' in n:
   obj=json.loads(z.read(n));runs[obj['model_id']]=(z,n,obj)
qs=[];dep=[];errors=[]
for m,(z,n,obj) in sorted(runs.items()):
 if not obj['entries']:continue
 folder=n.rsplit('/',1)[0];st=json.loads(z.read(folder+'/status.json'));src=json.loads(z.read(folder+'/sources.json'));pub=json.loads(z.read(folder+'/projection/legal_corpus.json'));pd={p['source_id']:p for p in pub['provisions']+pub['contextual_provisions']};assert sha(z.read(n))==st['artifact_sha256'][sv.QUEUE];qs.append(obj)
 for e in obj['entries']:
  s=src[e['source_id']];struct={k:s.get(k) for k in ('kind','article_id','article_number','parent_ids','span_start','span_end','structural_markup')}|{k:s[k] for k in ('definition_scope','definition_term','heading') if k in s and s.get('definition_term')};assert runtime.digest(s)==e['source_fingerprint'];assert sha(s['text'].encode())==e['text_sha256'];assert runtime.digest(struct)==e['structure_sha256'];assert e['source_id'] in pd;assert pd[e['source_id']]['text']==s['text'];assert s==d[e['source_id']];
 dep.append({'model_id':m,'run':pathlib.Path(z.filename).name,'provisional_sha256':st['approval_sha256'],'sources':[e['source_id'] for e in obj['entries']]})
agg=sv.aggregate(qs);dump(out/'merged_queue.json',agg);dump(out/'model_dependencies.json',dep);dump(out/'human_attestations.template.json',sv.attestation_template(agg));print('MODELS',len(dep),'DEPENDENCIES',sum(len(x['sources']) for x in dep),'UNIQUE',agg['unique_fragments']);print('all national checks:',[(r['heading'],r['conclusion']) for r in rs]);print('local match and structure verified against Graus, earlier KOOP comparison retained')
