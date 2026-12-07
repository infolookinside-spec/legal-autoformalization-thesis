#!/usr/bin/env python3
"""Measure substantive task text and correlations; standard library only."""
import argparse,csv,json,zipfile,statistics as s,collections
from pathlib import Path
from legal_complexity import word_count
ROOT=Path(__file__).resolve().parent
METRICS='STL ATL ITL TTL NDC CC RC AC NAC SNC IC VIC PIC ADC'.split()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,default=ROOT/'full_task_results');a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 z=zipfile.ZipFile(ROOT/'inputs/rgsa_formalization_inputs_v5122_human_approved.zip')
 with (ROOT/'results/model_metrics.csv').open(encoding='utf-8-sig') as f: base=list(csv.DictReader(f))
 rows=[]; fields=[]
 for b in base:
  mid=b['model_id'];prefix='models/'+mid+'/'
  def read(n):return json.loads(z.read(prefix+n+'.json'))
  i=read('interface_contract');ad=read('reference_adaptations')['adaptations'];legal=read('legal_corpus');assert i['model_id']==mid
  r={k:int(b[k]) for k in ['STL','NDC','CC','RC']};r.update(model_id=mid,split=b['split']);r['ATL']=0;r['ITL']=0
  def add(layer,item,field,text):
   assert isinstance(text,str);n=word_count(text);r[layer]+=n;fields.append(dict(model_id=mid,layer=layer,item=item,field=field,words=n,text=text))
  for x in ad:add('ATL',x['adaptation_id'],'instruction',x['instruction'])
  for x in i['inputs']+[i['output']]:
   add('ITL',x['name'],'definition',x['definition'])
   for j,v in enumerate(x.get('value_definitions',[])):add('ITL',x['name'],f'value_definitions[{j}].definition',v['definition'])
   for j,v in enumerate(x.get('semantic_constraints',[])):add('ITL',x['name'],f'semantic_constraints[{j}]',v)
  r['TTL']=r['STL']+r['ATL']+r['ITL'];r['AC']=len(ad);r['NAC']=sum(x['type']=='NORMATIVE_ADAPTATION' for x in ad);r['SNC']=sum(x['type']=='SYNTHETIC_NORM' for x in ad);assert r['NAC']+r['SNC']==r['AC']==int(b['adaptation_count'])
  r['IC']=len(i['inputs']);r['VIC']=sum(x['operational_semantics']['classification']=='VALUE_SENSITIVE' for x in i['inputs']);r['PIC']=sum(x['operational_semantics']['classification']=='PRESENCE_ONLY_STATICALLY_PROVEN' for x in i['inputs']);assert r['VIC']+r['PIC']==r['IC']
  ids={x['source_id'] for x in legal['provisions']};edges={(x['adaptation_id'],sid) for x in ad for sid in x['source_ids']};r['ADC']=sum(sid in ids for _,sid in edges);r['ADC_unmatched']=len(edges)-r['ADC'];rows.append(r)
 assert len(rows)==81
 def write(name,data):
  with (a.out/name).open('w',encoding='utf-8',newline='') as f:w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
 write('full_task_metrics.csv',rows);write('counted_fields.csv',fields)
 stats=[];corr=[]
 for group,rr in [('all',rows),('development',[r for r in rows if r['split']=='development']),('held-out',[r for r in rows if r['split']=='held-out'])]:
  assert rr
  for m in METRICS:
   v=[r[m] for r in rr];stats.append(dict(group=group,n=len(v),metric=m,total=sum(v),min=min(v),median=s.median(v),mean=round(s.mean(v),6),max=max(v)))
  for m in METRICS:
   for k in METRICS:
    try:r=s.correlation([x[m] for x in rr],[x[k] for x in rr])
    except s.StatisticsError:r=None
    corr.append(dict(group=group,metric=m,other=k,pearson_r=None if r is None else round(r,9),r2=None if r is None else round(r*r,9)))
 write('descriptive.csv',stats);write('correlations.csv',corr)
 print('Totals', {m:sum(r[m] for r in rows) for m in METRICS},'unmatched ADC',sum(r['ADC_unmatched'] for r in rows));print('groups',collections.Counter(r['split'] for r in rows));print(*[x for x in stats if x['metric'] in ['STL','ATL','ITL','TTL','NDC','AC','IC','VIC','PIC','ADC']],sep='\n');print(*[x for x in corr if x['group']=='all' and x['metric'] in ['STL','TTL'] and x['other'] not in ['STL','TTL']],sep='\n')
if __name__=='__main__':main()
