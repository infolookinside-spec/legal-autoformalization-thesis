"""Fail-closed model-specific source scope and minimal normative fragment checks."""
import json, hashlib, re, collections
from pathlib import Path
import runtime
from scope_boundary_v362 import close, doc
ROOT=Path(__file__).resolve().parent
DATE='2024-01-01'
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def require(ok,msg):
 if not ok:raise ValueError(msg)

def descendants(cat,roots):
 roots=set(roots)
 return {k:v for k,v in cat.items() if k in roots or roots.intersection(v.get('parent_ids',[]))}

def reference_graph(s,cat):
 """Direct adjacency around independently established primary roots only.
 The incoming_reference_edges list contains explicit referring source_id
 and referenced target_id, plus optional provenance. No reverse cross-document
 search or expansion from a retrieved (non-primary) root is permitted.
 """
 seeds=set(s['seed_source_ids']);addressable={'Artikel','Bijlage','Tabel'}
 graph={k:{'incoming':set(),'outgoing':set()} for k in sorted(seeds)}
 for e in s['reference_edges']+s.get('structural_reference_edges',[]):
  t=e.get('target_id')
  if not t or t not in cat or cat[t]['kind'] not in addressable:continue
  for a in set(e['effective_source_roots'])&seeds:
   if a==t:continue
   graph[a]['outgoing'].add(t)
   if t in seeds and doc(a,cat)==doc(t,cat):graph[t]['incoming'].add(a)
 incoming=s.get('incoming_reference_edges',[])
 require(isinstance(incoming,list),'Incoming edges must be an array')
 for e in incoming:
  require(isinstance(e,dict),'Invalid incoming edge')
  a,t=e.get('source_id'),e.get('target_id')
  require(isinstance(a,str) and isinstance(t,str) and a in cat and t in seeds and a!=t,'Incoming edge must point directly to a primary root')
  require(cat[a]['kind'] in addressable and cat[t]['kind'] in addressable,'Incoming edge must use addressable roots')
  require(doc(a,cat)==doc(t,cat),'Cross-document incoming edge prohibited')
  require(a in set(s['level0_article_ids'])|set(s['level0_structural_ids']),'Incoming source outside Level 0')
  graph[t]['incoming'].add(a)
  if a in seeds:graph[a]['outgoing'].add(t)
 return {k:{d:sorted(v) for d,v in edges.items()} for k,edges in graph.items()}

class Policy:
 def __init__(self,path,prepared,external_path,local):
  self.path=Path(path);self.data=read(path);self.sha256=sha(self.path.read_bytes());p=self.data;prepared=Path(prepared)
  require(p.get('schema')=='rgsa-single-hop-v362' and p.get('legal_reference_date')==DATE and p.get('max_reference_depth')==1 and p.get('boundary_rule')=='SINGLE_HOP_FROM_PRIMARY','Unsupported corpus boundary')
  require(sha((prepared/'source_catalog.json').read_bytes())==p['prepared_catalog_sha256'],'Scope/local catalogue mismatch')
  require(sha((prepared/'manifest.json').read_bytes())==p['prepared_manifest_sha256'],'Scope/model manifest mismatch')
  require(external_path and sha(Path(external_path).read_bytes())==p['external_catalog_sha256'],'Scope/external catalogue mismatch')
  vf=self.path.parent/'verification_v362'/'local_verification.json';require(vf.is_file() and sha(vf.read_bytes())==p['local_verification_sha256'],'Scope/local verification mismatch')
  self.local=local;checks=read(vf);require(set(checks)==set(local),'Local verification coverage mismatch')
  self.local={}
  for k,v in local.items():
   c=checks[k];require(sha(v['text'].encode())==c['text_sha256'],'Changed local text: '+k)
   self.local[k]={**v,'verification_status':c['verification_status'],'alignment_status':c['alignment_status'],'verification_evidence':c}
   if 'structural_markup' in c:self.local[k]['structural_markup']=c['structural_markup']
  self.external=read(external_path)
  self.all={**self.local,**self.external}
  require(not set(local)&set(self.external),'Catalogue collision')
  model_ids={r['model_id'] for r in read(prepared/'manifest.json')};require(set(p['models'])==model_ids,'Missing or unknown model scope')
  # v3.7.7: bind the reviewed incoming-reference inventory to the policy, in
  # addition to the pre-existing source catalogue and verification fingerprints.
  # Older frozen releases without this optional inventory remain readable.
  incoming_by_seed=None
  if 'incoming_reference_inventory_sha256' in p:
   ip=self.path.parent/'verification_v362'/'incoming_v377'/'confirmed_incoming_edges.json'
   require(ip.is_file() and sha(ip.read_bytes())==p['incoming_reference_inventory_sha256'],'Scope/incoming reference inventory mismatch')
   inventory=read(ip);require(isinstance(inventory,list),'Incoming reference inventory must be an array')
   allseeds=set().union(*(set(m['seed_source_ids']) for m in p['models'].values()))
   incoming_by_seed=collections.defaultdict(set);pairs=set();ids=set()
   for e in inventory:
    a,t,eid=e.get('source_id'),e.get('target_id'),e.get('edge_id')
    require(isinstance(a,str) and isinstance(t,str) and a in self.all and t in allseeds and a!=t,'Inventory edge must refer directly to a primary root')
    require(self.all[a]['kind'] in ('Artikel','Bijlage','Tabel') and self.all[t]['kind']=='Artikel','Inventory edge has non-addressable or non-article primary root')
    require(doc(a,self.all)==doc(t,self.all),'Cross-document incoming inventory edge prohibited')
    require(isinstance(eid,str) and eid and eid not in ids and (a,t) not in pairs and isinstance(e.get('evidence'),list) and e['evidence'],'Missing or duplicate incoming reference evidence')
    ids.add(eid);pairs.add((a,t));incoming_by_seed[t].add((a,t,eid))
  for mid,s in p['models'].items():
   a=set(s['level0_article_ids']);b=set(s['level0_structural_ids']);c=set(s['level1_article_ids']);d=set(s.get('level1_structural_ids',[]));roots=a|b|c|d
   require(not ((a|b)&(c|d)),'Level 0/1 overlap: '+mid)
   require(roots<=set(self.all),'Unknown scope roots: '+mid)
   require(all(self.all[k]['kind']=='Artikel' for k in a|c),'Article scope contains nonarticle: '+mid)
   direct=a|b;seeds=set(s['seed_source_ids']);initial=set(s['initial_local_ids'])
   require(initial<=a.intersection(self.local) and initial<=seeds and seeds<=direct,'Invalid primary seeds: '+mid)
   if incoming_by_seed is not None:
    entries=s.get('incoming_reference_edges',[]);require(isinstance(entries,list),'Missing model incoming edges: '+mid)
    actual={(e.get('source_id'),e.get('target_id'),e.get('evidence_id')) for e in entries}
    expected=set().union(*(incoming_by_seed[k] for k in seeds))
    require(len(actual)==len(entries) and actual==expected,'Model incoming evidence inventory mismatch: '+mid)
   # Every active outgoing reference originates at a primary seed.
   justified=set()
   for e in s['reference_edges']+s.get('structural_reference_edges',[]):
    parents=set(e['effective_source_roots']);require(parents and parents<=seeds,'Non-primary reference origin: '+mid)
    t=e.get('target_id')
    if t:require(t in roots,'Edge target outside scope: '+mid);justified.add(t)
   require(c|d<=justified,'Unjustified Level-1 entry: '+mid)
   expected0,expected1=close(seeds,s['reference_edges']+s.get('structural_reference_edges',[]),self.all)
   graph=reference_graph(s,self.all)
   incoming={v for x in graph.values() for v in x['incoming']}
   require(expected0|incoming==direct and expected1-incoming==c|d,'Document-boundary closure mismatch: '+mid)
  
 def scope(self,mid,initial):
  s=self.data['models'][mid];l0=set(s['level0_article_ids']);struct0=set(s['level0_structural_ids']);l1=set(s['level1_article_ids'])|set(s.get('level1_structural_ids',[]));require(set(initial)==set(s['initial_local_ids']),'Prepared initial sources differ from policy: '+mid)
  allowed=descendants(self.all,l0|struct0|l1)
  # Preserve the old initial scope for existing outgoing internal articles;
  # incoming-only additions must be retrieved, not injected into initial prompts.
  old_l0,_=close(set(s['seed_source_ids']),s['reference_edges']+s.get('structural_reference_edges',[]),self.all)
  start=descendants(self.all,l0&old_l0)
  # Structural root references stay lookup-only; oversized articles handled by resolver.
  scoped_local={k:v for k,v in allowed.items() if k in self.local};scoped_ext={k:v for k,v in allowed.items() if k in self.external}
  record={'schema':self.data['schema'],'reference_date':DATE,'max_reference_depth':1,'boundary_rule':self.data['boundary_rule'],'seed_source_ids':s['seed_source_ids'],'initial_local_ids':s['initial_local_ids'],'policy_sha256':self.sha256,'model_id':mid,'level0_article_ids':sorted(l0),'level0_structural_ids':sorted(struct0),'level1_article_ids':s['level1_article_ids'],'level1_structural_ids':s.get('level1_structural_ids',[]),'allowed_source_ids':sorted(allowed),'source_fingerprints':{k:runtime.digest(v) for k,v in allowed.items()},'reference_edges':s['reference_edges'],'structural_reference_edges':s.get('structural_reference_edges',[]),'unresolved_targets':s['unresolved_targets']}
  record['incoming_reference_edges']=s.get('incoming_reference_edges',[])
  record['reference_lookup_graph']=reference_graph(s,self.all)
  return scoped_local,scoped_ext,start,record

def verify_used(record,sources,sttr):
 allowed=record['source_fingerprints'];require(set(sources)<=set(allowed)|set(sttr),'Retrieved source outside model scope')
 require(all(runtime.digest(v)==(runtime.digest(sttr[k]) if k in sttr else allowed[k]) for k,v in sources.items()),'Retrieved source text, verification or provenance changed')

def strict_source_blockers(d,sources):
 """For bounded runs selected law must be verified and temporally aligned; semantic context is reviewed by RGSA."""
 out=[]
 selected={x['source_id'] for x in d.get('source_decisions',[]) if x['decision'] in ('INCLUDE','SCOPE_ONLY')}
 for k in sorted(selected):
  v=sources[k]
  if v['kind']=='STTR':continue
  if v.get('verification_status')!='VERIFIED':out.append({'kind':'SOURCE_NOT_FULLY_VERIFIED','source_id':k})
  if v.get('alignment_status')!='ALIGNED':out.append({'kind':'SOURCE_NOT_ALIGNED_2024','source_id':k})
 return out

def normative_completeness(d,sources):
 """Only literal fragment integrity; normative sufficiency belongs to the reviewer."""
 selected={r['source_id'] for r in d.get('source_decisions',[]) if r['decision'] in ('INCLUDE','SCOPE_ONLY') and sources[r['source_id']]['kind']!='STTR'}
 return [{'section':'source_decisions','description':'Normative completeness: noncontiguous derived fragment; select original enclosing provision','ids':[k]} for k in sorted(selected) if sources[k].get('noncontiguous_lead_in')]

