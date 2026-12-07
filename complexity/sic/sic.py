#!/usr/bin/env python3
"""Deterministic SIC analysis of RGSA full_task_metrics and public corpus (stdlib)."""
import argparse,csv,json,statistics as st,zipfile,collections,hashlib
from pathlib import Path

def write(path, rows):
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def ranks(v):
    order=sorted(range(len(v)),key=v.__getitem__);r=[0.0]*len(v);i=0
    while i<len(v):
        j=i+1
        while j<len(v) and v[order[j]]==v[order[i]]:j+=1
        for k in order[i:j]:r[k]=(i+1+j)/2
        i=j
    return r

def quantile(v,p):
    a=sorted(v);i=p*(len(a)-1);k=int(i);return a[k]+(i-k)*(a[min(k+1,len(a)-1)]-a[k])

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--metrics',type=Path,required=True);p.add_argument('--corpus',type=Path,required=True);p.add_argument('--out',type=Path,default=Path(__file__).parent);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    with a.metrics.open(encoding='utf-8-sig') as f:raw=list(csv.DictReader(f))
    assert len(raw)==81 and len({r['model_id'] for r in raw})==81
    rows=[];audit=[];edges=[]
    with zipfile.ZipFile(a.corpus) as z:
        assert len([n for n in z.namelist() if n.endswith('/reference_adaptations.json')])==len(raw)
        for b in raw:
            mid=b['model_id'];pre='models/'+mid+'/'
            ad=json.loads(z.read(pre+'reference_adaptations.json'))['adaptations'];law={x['source_id']:x for x in json.loads(z.read(pre+'legal_corpus.json'))['provisions']}
            assert len({x['adaptation_id'] for x in ad})==len(ad)
            r={k:int(b[k]) for k in ['STL','ATL','ITL','TTL','NDC','NAC','SNC','ADC']};r={'model_id':mid,'split':b['split'],**r}
            assert r['TTL']==r['STL']+r['ATL']+r['ITL']
            assert r['NAC']==sum(x['type']=='NORMATIVE_ADAPTATION' for x in ad) and r['SNC']==sum(x['type']=='SYNTHETIC_NORM' for x in ad) and len(ad)==r['NAC']+r['SNC']
            links=0
            for x in ad:
                ss=sorted(set(x['source_ids']));assert all(s in law for s in ss);links+=len(ss)
                audit.append(dict(model_id=mid,adaptation_id=x['adaptation_id'],type=x['type'],source_count=len(ss),instruction=x['instruction']))
                for s in ss:edges.append(dict(model_id=mid,adaptation_id=x['adaptation_id'],type=x['type'],source_id=s,source_kind=law[s]['kind'],source_text=law[s]['text']))
            assert r['ADC']==links
            r.update(SIC1=r['NDC']+r['NAC'],SIC2=r['NDC']+r['NAC']+r['SNC'],SIC3=r['NDC']+r['ADC']+r['SNC']);rows.append(r)
    stats=[];corr=[]
    for group,rr in [('all',rows),('development',[r for r in rows if r['split']=='development']),('held-out',[r for r in rows if r['split']=='held-out'])]:
        for m in ['TTL','NDC','SIC1','SIC2','SIC3']:
            v=[r[m] for r in rr];stats.append(dict(group=group,n=len(v),metric=m,total=sum(v),min=min(v),q1=quantile(v,.25),median=st.median(v),mean=st.mean(v),q3=quantile(v,.75),max=max(v),sample_sd=st.stdev(v)))
            if m!='TTL':
                t=[r['TTL'] for r in rr];pr=st.correlation(t,v);sr=st.correlation(ranks(t),ranks(v));corr.append(dict(group=group,n=len(v),metric=m,other='TTL',pearson_r=pr,spearman_rho=sr,r2=pr**2))
    for name,data in [('sic_model_metrics.csv',rows),('sic_descriptive.csv',stats),('sic_correlations.csv',corr),('adaptation_source_counts.csv',audit),('adaptation_source_edges.csv',edges)]:write(a.out/name,data)
    summary={'inputs_sha256':{k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in [('metrics',a.metrics),('corpus',a.corpus)]},'models':len(rows),'adaptations':len(audit),'edges':len(edges),'source_count_histogram':{t:dict(sorted(collections.Counter(x['source_count'] for x in audit if x['type']==t).items())) for t in sorted({x['type'] for x in audit})},'source_kind_histogram':{t:dict(sorted(collections.Counter(x['source_kind'] for x in edges if x['type']==t).items())) for t in sorted({x['type'] for x in edges})}}
    (a.out/'audit_summary.json').write_text(json.dumps(summary,indent=2,sort_keys=True)+'\n')
if __name__=='__main__':main()
