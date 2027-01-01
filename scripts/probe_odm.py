"""Temporary check of report text (removed after the run)."""
import os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import dart_docs as docs
API, KEY = 'https://opendart.fss.or.kr/api/', os.environ['DART_API_KEY']
def text(r):
    x = docs.download(r, API, KEY) or ''
    out, sec = [], ''
    for m in re.finditer(r'<TITLE[^>]*>(.*?)</TITLE>|([^<]*)<', x, re.S):
        if m.group(1) is not None: sec = docs.clean(m.group(1)); out.append(f' §§{sec}§§ ')
        elif m.group(2).strip(): out.append(docs.clean(m.group(2)) + ' ¦ ')
    return ''.join(out)
def around(tag, t, pat, near=None, a=250, b=500, mx=12):
    n = 0
    for m in re.finditer(pat, t):
        w = t[max(0, m.start() - a):m.end() + b]
        if near and not re.search(near, w): continue
        sec = re.findall(r'§§(.*?)§§', t[:m.start()])
        print('PROBE', tag, '[' + (sec[-1] if sec else '') + ']', w.replace('\n', ' '), flush=True); n += 1
        if n >= mx: break
    if not n: print('PROBE', tag, 'no match for', pat, flush=True)
t = text('20240516001730')
print('PROBE A sections', re.findall(r'§§(.*?)§§', t))
around('A1', t, r'유형자산\s*취득\s*미지급금')
around('A2', t, r'현금의?\s*유입과?\s*유출이?\s*없는|비현금')
around('A3', t, r'본계정\s*대체')
for r in ('20250814000437', '20260318000694'):
    t = text(r)
    around('B1 ' + r, t, r'취득 등 증가', None, 100, 200, 3)
    around('B2 ' + r, t, r'기말 유형자산', '건설중인자산', 50, 1500, 4)
    around('B3 ' + r, t, r'선급금', r'유형자산|건설|설비|토지', 200, 300, 10)
    around('B4 ' + r, t, r'현금의?\s*유입과?\s*유출이?\s*없는|비현금', None, 100, 900, 4)
    around('B5 ' + r, t, r'자본화', r'차입원가', 200, 300, 6)
