#!/usr/bin/env python3
"""ODM companies (Cosmax, Kolmar Korea, Cosmecca Korea): capacity, output, utilisation, capex and property, plant and equipment as filed on DART.

Reads the periodic reports (document.xml): the production tables of the business section and the property, plant and equipment
notes of the consolidated and the separate statements, plus the separate cash flow statement (fnlttSinglAcntAll, OFS).
Everything read is kept in data/odm_docs.json.gz, so a report is downloaded once. Standard library only.
"""
import gzip, json, os, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(__file__))
import dart_docs as docs

KEY = os.environ.get('DART_API_KEY', '').strip()
API = 'https://opendart.fss.or.kr/api/'
DATA = os.path.join(os.path.dirname(__file__), '..', 'data')
CACHE_F = os.path.join(DATA, 'odm_docs.json.gz')
OUT = os.path.join(DATA, 'odm.json')
COMPANIES = [('Cosmax', '01009789', '192820'), ('Kolmar Korea', '00939331', '161890'), ('Cosmecca Korea', '00763473', '241710')]
REPORTS = {'1': '11013', '2': '11012', '3': '11014', 'A': '11011'}
FIRST_YEAR = 2015
VER = 2  # raise to read every document again with a wider choice of tables

def get_json(ep, **p):
    p['crtfc_key'] = KEY
    for i in range(5):
        try: return json.load(urllib.request.urlopen(API + ep + '?' + urllib.parse.urlencode(p), timeout=40))
        except Exception as e: err = e; time.sleep(3 * (i + 1))
    raise RuntimeError(f'{ep} failed: {err}')

def filed(code):
    """{'year-report': [receipt number, filing date]} of the newest version of every periodic report."""
    out, n, pages = {}, 1, 1
    while n <= pages:
        d = get_json('list.json', corp_code=code, bgn_de=f'{FIRST_YEAR}0101', end_de=datetime.now().strftime('%Y%m%d'), pblntf_ty='A', last_reprt_at='Y', page_count=100, page_no=n)
        if d.get('status') != '000': break
        for x in d['list']:
            m = re.search(r'(사업|반기|분기)보고서\s*\((\d{4})\.(\d{2})\)', x['report_nm'])
            k = m and ('A' if m[1] == '사업' else '2' if m[1] == '반기' else {'03': '1', '09': '3'}.get(m[3]))
            if k and x['rcept_no'] > out.get(f'{m[2]}-{k}', [''])[0]: out[f'{m[2]}-{k}'] = [x['rcept_no'], x['rcept_dt']]
        pages = int(d.get('total_page') or 1); n += 1
    return out

W_BIZ = re.compile(r'생산|가동|설비|투자|CAPA|capa')
W_PPE = re.compile(r'건설중인자산|유형자산|건설중인 자산')
def tables(x):
    """Tables of a document with a longer lead-in text than dart_docs keeps (the unit and the caption sit there)."""
    out, pos, section, mi = [], 0, '', 0
    marks = [(m.start(), docs.clean(m.group(0))) for m in re.finditer(r'<TITLE[^>]*>.*?</TITLE>', x, re.S)]
    base = docs.tables(x)
    n = 0
    for m in re.finditer(r'<TABLE[^>]*>(.*?)</TABLE>', x, re.S):
        while mi < len(marks) and marks[mi][0] < m.start(): section = marks[mi][1]; mi += 1
        ctx = docs.clean(x[max(pos, m.start() - 1500):m.start()])[-400:]
        pos = m.end()
        if n < len(base) and base[n]['s'] == section[:60] and base[n]['c'] == ctx[-160:]: out.append({'s': section[:80], 'c': ctx, 'g': base[n]['g']}); n += 1
    return out if len(out) == len(base) else [{'s': t['s'], 'c': t['c'], 'g': t['g']} for t in base]

def pick(ts):
    keep = []
    for t in ts:
        g = t['g']
        if len(g) > 120: continue
        flat = ' '.join(sum(g, []))
        biz = re.search(r'사업의 내용|사업의 개요|생산|설비|원재료|주요 제품', t['s'])  # every table of the business section: a caption is often a one-cell table of its own
        ppe = len(g) >= 2 and re.search(r'\d{2}', flat) and (W_PPE.search(flat + ' ' + t['c'][-200:]) or '유형자산' in t['s'])
        if biz or ppe: keep.append({'s': t['s'], 'c': t['c'], 'g': g, 'k': ('b' if biz else '') + ('p' if ppe else '')})
    return keep

def collect():
    try: cache = json.loads(gzip.open(CACHE_F, 'rt', encoding='utf-8').read())
    except Exception: cache = {}
    if cache.get('ver') != VER: cache = {'ver': VER, 'list': {}, 'docs': {}, 'ofs': {}}
    if not KEY: print('DART_API_KEY is not set: building from the saved reports only', flush=True); return cache
    for name, code, _ in COMPANIES:
        try: have = filed(code)
        except Exception as e: print(name, 'report list failed', e, flush=True); continue
        if len(have) < 4: continue
        cache['list'][code] = have
        todo = [v[0] for v in have.values() if v[0] not in cache['docs']]
        def one(r):
            x = docs.download(r, API, KEY)
            return r, (pick(tables(x)) if x is not None else None)
        with ThreadPoolExecutor(3) as ex:
            for r, t in ex.map(one, todo):
                if t is not None: cache['docs'][r] = t
        recent = sorted(have, key=lambda j: (j[:4], '123A'.index(j[5])))[-4:]
        def ofs(j):
            k = f'{code}|{j}'
            if k in cache['ofs'] and cache['ofs'][k][0] == have[j][0] and j not in recent: return
            d = get_json('fnlttSinglAcntAll.json', corp_code=code, bsns_year=j[:4], reprt_code=REPORTS[j[5]], fs_div='OFS')
            if d.get('status') == '000':
                cache['ofs'][k] = [have[j][0], [{f: r.get(f) for f in ('sj_div', 'account_id', 'account_nm', 'thstrm_amount', 'thstrm_add_amount')} for r in d['list'] if r.get('sj_div') in ('BS', 'CF')]]
        with ThreadPoolExecutor(4) as ex: list(ex.map(ofs, list(have)))
        print(name, len(have), 'reports,', len(todo), 'documents read', flush=True)
    with gzip.GzipFile(CACHE_F, 'wb', mtime=0) as z: z.write(json.dumps(cache, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode('utf-8'))
    return cache

def main():
    cache = collect()
    print('saved:', len(cache['docs']), 'documents,', len(cache['ofs']), 'separate statements', flush=True)

if __name__ == '__main__': main()
