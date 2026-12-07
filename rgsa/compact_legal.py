"""Deterministic LLM-only rendering. Source catalogue and export evidence remain literal.
Formatting syntax is not normative text. No network or generated legal paraphrases.
"""
from collections import defaultdict
from functools import lru_cache
import re
from lxml import etree, html

def norm(s): return ' '.join(s.split())
def raw(s): return re.sub(r'\s+', ' ', s or '')
MARK=re.compile(r'⟦([^⟧]*)⟧')
def marker(s): return '⟦'+s+'⟧'
def tag(n): return etree.QName(n).localname if isinstance(n.tag,str) else ''
def literal(rendered): return norm(MARK.sub('', rendered).replace('\n',''))
def feature_trace(rendered):
    """Semantic annotations, attached to positions in the whitespace-free literal stream."""
    out=[]; pos=0; last=0
    for m in MARK.finditer(rendered):
        pos+=len(re.sub(r'\s+','',rendered[last:m.start()]));last=m.end()
        if m.group(1) not in ('list','/list') and not m.group(1).startswith('indent '):out.append((pos,m.group(1)))
    return out

def _render(root):
    def walk(n, table=None):
        t=tag(n); s=raw(n.text)
        if not t: return ''
        if t=='table':
            # HTML rowspan/colspan or STOP/CALS explicit named columns.
            groups=[c for c in n.iter() if tag(c)=='tgroup']
            g=groups[0] if groups else n
            cols={c.get('colname'):int(c.get('colnum',str(i))) for i,c in enumerate((c for c in g if tag(c)=='colspec'),1)}
            table={'cols':cols,'row':0,'occupied':{},'width':0,'header':False}
        if t in ('tr','row'):
            table['row']+=1; table['cursor']=1
        pre=post=''
        if t in ('sup','sub'):
            pre=marker(t);post=marker('/'+t)
        elif t in ('table',):
            declared=next((x.get('cols') for x in groups if x.get('cols')),None)
            if declared is None:
                colnodes=[x for x in n.iter() if tag(x)=='col']
                if colnodes:declared=str(sum(int(x.get('span','1')) for x in colnodes))
            pre='\n'+marker('table'+(' cols='+declared if declared else ''))+'\n';post='\n'+marker('/table')+'\n'
        elif t in ('thead','tbody','tfoot'):
            pre='\n';post='\n'
        elif t in ('tr','row'):
            header=any(tag(a)=='thead' for a in n.iterancestors() if tag(a) not in ('table','tgroup'))
            pre='\n'+marker('header row' if header else 'row')+' ';post='\n'
        elif t in ('td','th','entry'):
            occ=table['occupied']; r=table['row']; c=table['cursor']
            while occ.get(c,0)>=r:c+=1
            cols=table['cols']; start=cols.get(n.get('namest') or n.get('colname'),c)
            end=cols.get(n.get('nameend'),start+int(n.get('colspan','1'))-1)
            rs=int(n.get('rowspan','1')) if t!='entry' else int(n.get('morerows','0'))+1
            if end<start or rs<1:raise ValueError('invalid cell span')
            for k in range(start,end+1):
                if occ.get(k,0)>=r:raise ValueError('overlapping cell')
                occ[k]=r+rs-1
            table['cursor']=end+1;table['width']=max(table['width'],end)
            pre=marker(('h' if t=='th' else 'c')+str(start)+(('-'+str(end)) if end!=start else '')+(' r'+str(rs) if rs!=1 else ''))
            # The next cell marker (or next row) terminates the cell; no empty cell is lost.
        elif t=='Lijst':
            pre='\n'+marker('list')+'\n';post='\n'+marker('/list')+'\n'
        elif t in ('p','Al','Lid','Li','Kop','Opschrift','title','h2','h3','br','div'):
            pre='\n';post='\n'
            if t=='p':
                m=re.search(r'(?:^|;)\s*margin-left:\s*([0-9.]+)in',n.get('style',''))
                if m and float(m.group(1))>0:pre+=marker('indent '+m.group(1))
        for c in n:
            s+=walk(c,table)+raw(c.tail)
        return pre+s+post
    return re.sub(r'\n{3,}','\n\n',walk(root)).strip()

@lru_cache(maxsize=4096)
def render_markup(markup,text):
    """Return display and exact normalized-text check. Preserve mismatching literal separately."""
    if '⟦' in markup or '⟧' in markup: raise ValueError('reserved annotation delimiter in source')
    is_xml=markup.lstrip().startswith('<') and 'xmlns="https://standaarden.overheid.nl/stop/imop/tekst/"' in markup[:1000]
    root=etree.fromstring(markup.encode(),parser=etree.XMLParser(resolve_entities=False,no_network=True)) if is_xml else html.fragment_fromstring(markup,create_parent=True)
    display=_render(root)
    exact=literal(display)==norm(text)
    if not exact and not is_xml:
        # Some RTF importers explicitly separate top-level HTML blocks.
        alternative=' '.join(_render(n) for n in root)
        if literal(alternative)==norm(text):display=alternative;exact=True
    return display,exact

def own_layout(v):
    markup=v.get('structural_markup')
    if not markup:return None
    display,exact=render_markup(markup,v['text'])
    return {'formatted_text':display} if exact else {'text':norm(v['text']),'structure_view':display}

def expand_literal(records,key,stack=()):
    if key in stack:raise ValueError('cyclic compact source')
    r=records[key]
    if 'text' in r:return norm(r['text'])
    if 'formatted_text' in r:return literal(r['formatted_text'])
    if 'parts' in r:return norm(' '.join(expand_literal(records,k,stack+(key,)) for k in r['parts']))
    if 'segments' in r:return norm(''.join(expand_literal(records,s['ref'],stack+(key,)) if 'ref' in s else s['text'] for s in r['segments']))
    raise ValueError('missing compact text: '+key)

def display_from_records(records,key):
    r=records[key]
    if 'formatted_text' in r:return r['formatted_text']
    if 'structure_view' in r:return r['structure_view']
    if 'text' in r:return r['text']
    if 'parts' in r:return ' '.join(display_from_records(records,k) for k in r['parts'])
    return ''.join(display_from_records(records,s['ref']) if 'ref' in s else s['text'] for s in r['segments'])

def compact_content(sources,aliases):
    """Re-use contiguous children only after round-trip text and annotation checks."""
    children=defaultdict(list)
    for k,v in sources.items():
        p=next((x for x in v.get('parent_ids',[]) if x in sources),None)
        if p:children[p].append(k)
    out={};active=set()
    def build(k):
        a=aliases[k]
        if a in out:return
        if k in active:raise ValueError('cyclic source ancestry')
        active.add(k);v=sources[k]
        if v['kind']=='STTR':out[a]={'fields':v['fields']};active.remove(k);return
        for child in children[k]:build(child)
        text=norm(v['text']);layout=own_layout(v)
        # Ordinary text with no semantic annotations need not retain any XML layout.
        if layout and 'formatted_text' in layout and not feature_trace(layout['formatted_text']):
            # Keep line breaks for an unsegmented list; ordinary single paragraphs stay literal.
            if not children[k] and ('<Lijst' in v.get('structural_markup','') or 'margin-left:' in v.get('structural_markup','')):pass
            else:layout=None
        # Place child texts in their original order, not identifier sorting order.
        # Existing catalogue order is normative; lead-in is always tried first.
        ks=sorted(children[k],key=lambda x:sources[x]['kind']!='lead_in')
        candidate=None;segments=[];cursor=0
        for child in ks:
            t=norm(sources[child]['text']);i=text.find(t,cursor) if t else -1
            if i<0:break
            if i>cursor:segments.append({'text':text[cursor:i]})
            segments.append({'ref':aliases[child]});cursor=i+len(t)
        else:
            if ks:
                if cursor<len(text):segments.append({'text':text[cursor:]})
                if norm(' '.join(norm(sources[j]['text']) for j in ks))==text:
                    candidate={'parts':[aliases[j] for j in ks]}
                else:candidate={'segments':segments}
        if candidate:
            out[a]=candidate
            if expand_literal(out,a)!=text: candidate=None
            if candidate and layout:
                if 'structure_view' in layout:candidate=None
                elif feature_trace(layout['formatted_text'])!=feature_trace(display_from_records(out,a)):candidate=None
        if not candidate:out[a]=layout or {'text':v['text']}
        if expand_literal(out,a)!=text:raise ValueError('Compact source text differs: '+k)
        active.remove(k)
    for k in sources:build(k)
    return {aliases[k]:out[aliases[k]] for k in sources}


def public_compact(corpus):
    """For a downstream LLM, retain literal law and structure, not the raw document markup.
    The canonical corpus itself is not modified; this view is deterministic.
    """
    result=dict(corpus)
    for group in ('provisions','contextual_provisions','official_documents'):
        result[group]=[]
        for v in corpus.get(group,[]):
            record={k:x for k,x in v.items() if k not in ('structural_markup','text')}
            layout=own_layout(v)
            if layout and 'formatted_text' in layout and not feature_trace(layout['formatted_text']) and '<Lijst' not in v.get('structural_markup','') and 'margin-left:' not in v.get('structural_markup',''):
                layout=None
            record.update(layout or {'text':v['text']})
            if expand_literal({'r':record},'r')!=norm(v['text']):raise ValueError('Public compact source text differs')
            result[group].append(record)
    return result

def review_manifest(corpus,records,aliases):
    """All exported source metadata plus a pointer to the already delivered exact text.
    Check literal text and required structural annotations before replacing duplicate text.
    """
    result=dict(corpus)
    for group in ('provisions','contextual_provisions','official_documents'):
        result[group]=[]
        for v in corpus.get(group,[]):
            a=aliases[v['source_id']]
            if expand_literal(records,a)!=norm(v['text']):raise ValueError('Exported text differs from review evidence: '+v['source_id'])
            if v.get('structural_markup'):
                display,exact=render_markup(v['structural_markup'],v['text'])
                rendered=display_from_records(records,a)
                if exact and feature_trace(display)!=feature_trace(rendered):raise ValueError('Exported structure differs from review evidence: '+v['source_id'])
                if not exact and records[a].get('structure_view')!=display:raise ValueError('Missing alternative structural view: '+v['source_id'])
            record={k:x for k,x in v.items() if k not in ('text','structural_markup')}
            record['record_ref']=a
            result[group].append(record)
    return result

if __name__=='__main__':
    import argparse,json
    from pathlib import Path
    p=argparse.ArgumentParser(description='Render a canonical legal_corpus.json for LLM input without changing the original.')
    p.add_argument('input',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args()
    if a.input.resolve()==a.output.resolve():p.error('Choose a distinct output file to preserve the original')
    a.output.write_text(json.dumps(public_compact(json.loads(a.input.read_text(encoding='utf-8-sig'))),ensure_ascii=False,indent=2),encoding='utf-8')
