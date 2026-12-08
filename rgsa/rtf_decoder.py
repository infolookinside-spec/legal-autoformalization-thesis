"""Original literal RTF decoder used for historical definition extraction."""
import re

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
 return ' '.join(''.join(out).split())
