#!/usr/bin/env python3
"""Simple BM25-ranked lexical retrieval; no embeddings or legal decisions."""
import source_paths
import argparse,json,re,sqlite3
from pathlib import Path
def search(db_path,query,law=None,limit=10,article=None,addressable=False):
    if not 1<=limit<=50:raise ValueError('limit must be 1..50')
    db=sqlite3.connect(Path(db_path).resolve().as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    try:
        historical=bool(law and (law.startswith('HIST:') or law=='HISTORICAL_DEFINITIONS'))
        if law=='HISTORICAL_DEFINITIONS':law=None
        restriction=" AND kind='historical_definition'" if historical else " AND kind!='historical_definition'"
        if article:
            rows=db.execute('SELECT * FROM records WHERE article=? AND (? IS NULL OR law=?) '+restriction+' ORDER BY law,id LIMIT ?',(article,law,law,limit))
        else:
            words=re.findall(r'[^\W_]+',query,flags=re.UNICODE);words=list(dict.fromkeys(words))[:30]
            if not words:raise ValueError('empty keyword query')
            expr=' OR '.join('"'+w+'"' for w in words)
            where=restriction+(" AND kind IN ('article','definition','national_definition')" if addressable and not historical else '')
            rows=db.execute('SELECT records.*,bm25(search,4.0,0.5,1.0) AS score FROM search JOIN records ON records.id=search.rowid WHERE search MATCH ? AND (? IS NULL OR law=?)'+where+(' ORDER BY CASE WHEN lower(records.heading)=lower(?) THEN 0 ELSE 1 END,score,records.id LIMIT ?' if historical else ' ORDER BY score,records.id LIMIT ?'),(expr,law,law,query,limit) if historical else (expr,law,law,limit))
        return [dict(r) for r in rows]
    finally:db.close()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('query',nargs='?',default='');p.add_argument('--db',type=Path,default=source_paths.keyword_index(Path(__file__).resolve().parent)/'legal_search.sqlite');p.add_argument('--law');p.add_argument('--article');p.add_argument('--limit',type=int,default=10);a=p.parse_args();print(json.dumps(search(a.db,a.query,a.law,a.limit,a.article),ensure_ascii=False,indent=2))
