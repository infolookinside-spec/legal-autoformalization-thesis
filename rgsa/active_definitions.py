"""Exact concept discovery over the entire frozen current-law partition.
A requested act/address is a ranking hint, never a proof of applicability.
No cross-act legal substitution or automatic source approval.
"""
import collections
import functools
import re
import historical_definitions as hd

DATE='2024-01-01'
DOCUMENTS={
 'Awb':('BWBR0005537','Algemene wet bestuursrecht'),
 'Ow':('BWBR0037885','Omgevingswet'),
 'Ob':('BWBR0041278','Omgevingsbesluit'),
 'Bbl':('BWBR0041297','Besluit bouwwerken leefomgeving'),
 'Bkl':('BWBR0041313','Besluit kwaliteit leefomgeving'),
 'Bal':('BWBR0041330','Besluit activiteiten leefomgeving'),
 'Or':('BWBR0045528','Omgevingsregeling'),
 'OP':('CVDR900076','Omgevingsplan','local_omgevingsplan'),
}
MARKER=re.compile(r'\b(?:begripsbepaling(?:en)?|begripsomschrijving(?:en)?|definitie(?:s)?|definition(?:s)?|begrip)\b',re.I)
# Only positive, explicit "Onder ... wordt verstaan" definitions. Retain the
# entire existing article, including limitations/exceptions, not an isolated phrase.
ARTICLE_TERM=re.compile(r'^\s*(?:\d+[.)]\s*)?Onder\s+([^:\n]{1,150}?)\s+wordt\s+verstaan\s*:',re.I|re.M)
ADDRESS=re.compile(r'^(?:bijlage|annex|artikel|article|art\.)\b',re.I)
NUM=r'\d+[a-z]?(?:[.:]\d+[a-z]?)*'
NUMERIC_DATE=re.compile(r'\b(?:\d{4}-\d{2}-\d{2}|\d{2}[.-]\d{2}[.-]\d{4})\b')
WRITTEN_DATE=re.compile(r'\b\d{1,2}\s+(?:januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december|january|february|march|may|june|july|august|october)\s+\d{4}\b',re.I)
CURRENT_DATES={DATE,'01-01-2024','01.01.2024','1 januari 2024','01 januari 2024','1 january 2024','01 january 2024'}
HISTORICAL_DATES={hd.DATE,'31-12-2023','31.12.2023','31 december 2023'}


def date_literals(query):
    return [norm(d) for d in NUMERIC_DATE.findall(query)+WRITTEN_DATE.findall(query)]



def norm(value):
    return ' '.join(value.split()).strip(' \t\r\n\'"«»“”‘’.,;:').casefold()


def law_for(doc):
    d=norm(doc)
    return next((law for law,names in DOCUMENTS.items() if d in {norm(v) for v in (law,*names)}),None)


def historical_intent(q):
    doc=q.get('document','');query=q.get('query','')
    return (doc.upper().startswith('HIST:') or doc.upper()=='HISTORICAL_DEFINITIONS'
            or bool(hd.DATE_HINT.search(query))
            or bool(hd.requested_document(doc) and not law_for(doc) and MARKER.search(query)))


def current_intent(q):
    doc=q.get('document','');query=q.get('query','')
    return (q.get('request_type','DIRECT_LOOKUP') in ('DIRECT_LOOKUP','DEFINITION_LOOKUP') and doc.casefold()!='reference_graph'
            and not q.get('historical_definition_lookup') and not historical_intent(q)
            and not any(d not in CURRENT_DATES for d in date_literals(query)))


def split_query(query):
    """Return exact term and explicit legal address, or None for ambiguous prose."""
    query=' '.join(query.split()).strip(' ;,')
    # The snapshot date is a qualifier, not a component of the literal term.
    for date in sorted(CURRENT_DATES|HISTORICAL_DATES,key=lambda d:(-len(d),d)):
        query=re.sub(r'(?:\s*[,;]\s*|\s+)'+re.escape(date)+r'$', '',query,flags=re.I).strip(' ;,')
    m=MARKER.search(query)
    if not m:return (norm(query),'') if not ADDRESS.match(query) else None
    before=query[:m.start()].strip(' ,;:');after=query[m.end():].strip(' ,;:')
    after=re.sub(r'^(?:van|of)\s+','',after,flags=re.I)
    if after and (not before or ADDRESS.match(before)):
        # The provision where a term is applied is not its defining address.
        after=re.split(r'(?:\s*[,;]\s*|\s+)(?:van toepassing op|toepasselijk op|as applicable to)\b',after,maxsplit=1,flags=re.I)[0]
        # Historical qualification is not part of the literal concept name.
        after=re.split(r'\s+(?:zoals\b.*?\bluidde\b|as\s+(?:in force|applicable|it read)\b)',after,maxsplit=1,flags=re.I)[0]
        after=re.sub(r'\s*[,;]\s*(?:2024-01-01|01[.-]01[.-]2024|2023-12-31|31[.-]12[.-]2023|31 december 2023)\s*$','',after,flags=re.I)
        return (norm(after),before) if norm(after) else None
    if before and not after and not ADDRESS.match(before):return norm(before),''
    return None


def normalized_address(value):
    # Wetten RTF often removes the space between the address word and number.
    return re.sub(r'\b(bijlage|annex)(?=[ivxlcdm]+(?:\s|$|\.))',r'\1 ',
                  re.sub(r'\b(artikel|article)(?=\d)',r'\1 ',norm(value)))

def address_matches(qualifier,entry):
    if not qualifier:return True
    q=normalized_address(qualifier);heading=normalized_address(entry['address'])
    if re.match(r'^(?:bijlage|annex)\b',q):
        if not heading.startswith('bijlage'):return False
        roman=re.match(r'^(?:bijlage|annex)\s+([ivxlcdm]+|\d+)(?=\s|\.|,|$)',q)
        if roman and not re.match(r'^bijlage\s+'+re.escape(roman[1])+r'(?=\s|\.|,|$)',heading):return False
        number=re.search(r'\b(?:artikel|article|art\.)\s*('+NUM+r')\b',q)
        if number and not re.search(r'\bartikel\s*'+re.escape(number[1])+r'(?=\s|\.|,|$)',heading):return False
        # An explicitly supplied glossary section must match that section.
        section=re.search(r'(?:^|\s|[,;])([a-z]\.\s+begrip[^;,]*)$',q)
        if section and norm(section[1])!=norm(entry.get('section','')):return False
        # Do not silently drop unsupported paragraph/section qualifiers.
        if re.search(r'\b(?:lid|leden|onderdeel|paragraph|subsection)\b',q):return False
        if not roman and not number and q not in ('bijlage','annex'):return q==heading
        return True
    m=re.fullmatch(r'(?:artikel|article|art\.)\s*('+NUM+r')',q)
    return bool(m and entry.get('article')==m[1])


# Restrict automatic links to a standalone definition which explicitly imports
# a named concept at a complete appendix/article address. Complex qualifiers,
# external laws and partially matching prose are left to ordinary legal review.
REF=re.compile(r'^(.+?)\s+(?:als|zoals)\s+(?:bedoeld|omschreven|gedefinieerd)\s+in\s+'
               r'((?:bijlage\s*(?:[ivxlcdm]+|\d+)|bijlage\s+bij\s+artikel\s*'+NUM+r'|artikel\s*'+NUM+r'))\s+'
               r'(?:bij|van)\s+(?:(?:de|het)\s+)?(.+?)[;.]?$',re.I)


class DefinitionIndex:
    def __init__(self):
        self.entries=collections.defaultdict(list)
        self.by_term=collections.defaultdict(list)
        self.by_source={}
        self.references={}
        self._entries=functools.lru_cache(maxsize=4096)(self._entries_uncached)
        self._ranked=functools.lru_cache(maxsize=4096)(self._ranked_uncached)

    def add(self,row,sid):
        law=row['law'];kind=row['kind'];terms=[];address='';article=None;section=''
        if law not in DOCUMENTS:return
        if kind=='national_definition':
            terms=[row['heading']];address,section,_=row['context'].split(' / ',2)
        elif law=='OP' and kind=='definition':
            term,sep,_=row['body'].partition(':')
            if sep:terms=[term];address='Bijlage I'
        elif kind=='article':
            terms=ARTICLE_TERM.findall(row['body']);article=row['article'];address=row['heading']
        for term in sorted(set(norm(t) for t in terms if norm(t))):
            entry={'source_id':sid,'candidate_id':row['id'],'address':address,'article':article,'section':section,'law':law,'term':term}
            self.entries[(law,term)].append(entry);self.by_term[term].append(entry)
            self.by_source.setdefault(sid,entry)
        self._entries.cache_clear();self._ranked.cache_clear()

    def _entries_uncached(self,law,term,qualifier):
        entries=self.by_term.get(term,()) if law=='ALL' else self.entries.get((law,term),())
        return tuple(e for e in entries if address_matches(qualifier,e))

    def entries_for(self,law,term,qualifier=''):
        return list(self._entries(law,norm(term),qualifier))

    def finalize(self,records):
        # Build explicit current-to-current reference edges once. No inference
        # from other passages, approximate terms, or historical editions.
        links={}
        for sid,entry in self.by_source.items():
            row=records[sid]
            if row.get('kind')!='Begrip':continue
            _,sep,body=row['text'].partition(':')
            if not sep:continue
            ref=REF.fullmatch(' '.join(body.split()).strip())
            if not ref:continue
            term,address,title=ref.groups();law=law_for(title)
            if not law:continue
            dest={e['source_id'] for e in self.entries_for(law,norm(term),normalized_address(address))}-{sid}
            if dest:links[sid]=tuple(sorted(dest))
        self.references=links;self._ranked.cache_clear()

    def _ranked_uncached(self,term,law,qualifier,requested):
        def rank(e):
            return (e['source_id'] not in requested,e['law']!=law,
                    not address_matches(qualifier,e),e['law'],e['address'],e['section'],e['source_id'])
        entries=sorted(self.entries_for('ALL',term),key=rank)
        ids=list(dict.fromkeys(e['source_id'] for e in entries));seen=set(ids);links=[]
        # Follow exact, already indexed reference edges transitively, cycle-safe.
        # Keep distinct statutory scopes even if their literal texts coincide.
        for sid in ids:
            targets=self.references.get(sid,())
            if targets:links.append((sid,targets))
            for other in targets:
                if other not in seen:seen.add(other);ids.append(other)
        return tuple(ids),tuple(links)

    def candidates(self,term,law=None,qualifier='',requested=()):
        ids,links=self._ranked(norm(term),law,qualifier,tuple(sorted(set(requested))))
        return list(ids),[{'source_id':sid,'source_ids':list(targets)} for sid,targets in links]

    def resolve(self,q,records):
        query=q.get('query','');explicit=bool(MARKER.search(query))
        if not current_intent(q):
            # Never reinterpret another-edition definition request as a current
            # article lookup. The historical resolver runs first.
            if explicit and q.get('request_type','DIRECT_LOOKUP') in ('DIRECT_LOOKUP','DEFINITION_LOOKUP') and not q.get('historical_definition_lookup'):return {'term':None,'ids':[],'links':[]}
            return None
        # A plain exact source-ID request is not a request for a definition.
        if q.get('source_ids') and not explicit:return None
        parsed=split_query(query)
        if not parsed:
            if ADDRESS.match(query) and explicit and not query[MARKER.search(query).end():].strip(' (),;:.'):return None
            return {'term':None,'ids':[],'links':[]} if explicit else None
        term,qualifier=parsed
        ids,links=self.candidates(term,law_for(q.get('document','')),qualifier,q.get('source_ids',[]))
        if not ids and not explicit:return None
        return {'term':term,'ids':ids,'links':links}

    def matches(self,q,records):
        result=self.resolve(q,records)
        return None if result is None else result['ids']
