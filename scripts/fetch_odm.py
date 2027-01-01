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
    """{'year-report': [[receipt number, filing date], ...]} of every version of every periodic report, newest first."""
    out, n, pages = {}, 1, 1
    while n <= pages:
        d = get_json('list.json', corp_code=code, bgn_de=f'{FIRST_YEAR}0101', end_de=datetime.now().strftime('%Y%m%d'), pblntf_ty='A', last_reprt_at='N', page_count=100, page_no=n)
        if d.get('status') != '000': break
        for x in d['list']:
            m = re.search(r'(사업|반기|분기)보고서\s*\((\d{4})\.(\d{2})\)', x['report_nm'])
            k = m and ('A' if m[1] == '사업' else '2' if m[1] == '반기' else {'03': '1', '09': '3'}.get(m[3]))
            if not k: continue
            att = '[첨부' in x['report_nm']  # a version that corrects only an attachment has no document of its own: the version before it is read
            out.setdefault(f'{m[2]}-{k}', []).append((not att, x['rcept_no'], x['rcept_dt']))
        pages = int(d.get('total_page') or 1); n += 1
    return {k: [[r, d] for _, r, d in sorted(v, reverse=True)] for k, v in out.items()}   # every version, the one to read first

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
        def one(r):
            x = docs.download(r, API, KEY)
            return r, (pick(tables(x)) if x is not None else None)
        n = 0
        for turn in range(3):   # a version without a document (DART keeps none for some corrections): the version before it is read
            todo = [v[0][0] for v in have.values() if v and v[0][0] not in cache['docs']]
            n += len(todo)
            with ThreadPoolExecutor(3) as ex:
                for r, t in ex.map(one, todo):
                    if t is not None: cache['docs'][r] = t
            empty = [k for k, v in have.items() if len(v) > 1 and cache['docs'].get(v[0][0]) == []]
            if not empty: break
            for k in empty: have[k] = have[k][1:]
        have = {k: v[0] for k, v in have.items() if v}
        todo = [0] * n
        cache['list'][code] = have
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

# ---------- reading: property, plant and equipment notes ----------
val = docs.val
def nz(x): return re.sub(r'\s|\(\*\d*\)|\(주\d*\)|\(주석\d*\)', '', x)
CATS = [('rou', r'사용권자산'), ('cip', r'건설중인?자산|건설중인유형자산'), ('land', r'^토지'), ('bld', r'^건물'), ('str', r'^구축물'), ('mach', r'^기계'), ('veh', r'^차량'), ('tool', r'공구|기구|비품|집기'),
        ('fac', r'^시설'), ('mold', r'^금형'), ('tot', r'^(총?합계|계|소계|유형자산합계|유형자산의분류합계|공시금액)$'), ('oth', r'^기타|^그밖의|^수목|^입목|^조경|^리스|^렌탈|임차|미착')]
CAT_EN = [('land', 'Land'), ('bld', 'Buildings'), ('str', 'Structures'), ('mach', 'Machinery'), ('fac', 'Facilities'), ('tool', 'Tools, fixtures & equipment'), ('veh', 'Vehicles'), ('mold', 'Moulds'),
          ('oth', 'Other'), ('cip', 'Construction in progress'), ('rou', 'Right-of-use assets'), ('tot', 'Total')]
def cat(l):
    l = nz(l)
    if '사용권자산을포함하는유형자산' in l: return 'tot'
    for k, p in CATS:
        if re.search(p, l): return k
MOVES = [('open', r'^(기초|전기말|당기초|당분기초|당반기초|전분기초|전반기초|전기초|사용권자산을포함하는기초)'), ('close', r'^(기말|분기말|반기말|당기말|당분기말|당반기말|전분기말|전반기말|사용권자산을포함하는기말)'),
         ('bc', r'사업결합(?!을통한취득이외)|연결범위|연결대상|종속기업의?(취득|편입|처분)|신규연결|사업양도|사업의양도|분할'), ('dep', r'감가상각|^상각'), ('imp', r'손상'), ('fx', r'환율|외환|환산|외화'),
         ('add', r'취득|^증가|자본적지출'), ('disp', r'처분|폐기|^감소|매각(?!예정)'), ('trans', r'대체|기타|본계정|정부보조|재분류|매각예정')]
def move(l):
    l = nz(l)
    if re.search(r'에대한기술|누계|총장부|취득원가', l): return None
    for k, p in MOVES:
        if re.search(p, l): return k
def rollfwd(g):
    """{category: {movement: value}} of a table that shows how property, plant and equipment moved over the period; None for any other table."""
    best = None
    for hi in range(min(4, len(g))):  # categories across the top
        cs = {i: cat(x) for i, x in enumerate(g[hi]) if i > 0 and val(x) is None and cat(x)}
        if len(g[hi]) == 2 and hi == 0 and nz(g[hi][1]) in ('유형자산', '공시금액'): cs = {1: 'tot'}  # one column: the total only
        if (len(set(cs.values())) >= 3 or (len(g[hi]) == 2 and cs)) and (best is None or len(cs) > len(best[1])): best = (hi, cs)
    out = {}
    if best:
        hi, cs = best
        for r in g[hi + 1:]:
            lab = [x for x in r[:min(cs)] if val(x) is None and x.strip()]
            m = move(lab[-1]) if lab else None
            if not m: continue
            for i, k in cs.items():
                if i < len(r):
                    v = val(r[i]); d = out.setdefault(k, {})
                    if v is not None: d[m] = d.get(m, 0) + v
                    else: d.setdefault(m, 0)
        if any('open' in d and 'close' in d for d in out.values()): return out
    out, ms, start = {}, None, 0
    for hi in range(min(4, len(g))):  # categories down the side
        x = {i: move(h) for i, h in enumerate(g[hi]) if val(h) is None and move(h)}
        if 'open' in x.values() and 'close' not in x.values():
            last = max((i for i, h in enumerate(g[hi]) if re.match(r'^(합계|계|기말.*|장부금액|분기말.*|반기말.*)$', nz(h)) and i > max(x)), default=None)  # the closing balance headed "total"
            if last is not None: x[last] = 'close'
        if 'open' in x.values() and 'close' in x.values(): ms, start = x, hi + 1
    if not ms: return None
    seen = set()
    for r in g[start:]:
        labs = [nz(x) for x in r[:min(ms)] if val(x) is None and x.strip() not in ('', '-')]
        if not labs: continue
        ks = [cat(l) for l in labs if cat(l)]
        k = ks[-1] if ks else None
        if len(ks) >= 2 and ks[-1] == 'tot' and ks[0] != 'tot': k = ks[0] if ks[0] == 'rou' else 'sub'   # a subtotal inside a group
        grp = [l for l in labs[:-1] if l != labs[-1]]
        if any(l == '사용권자산' for l in grp): k = 'rou' if cat(labs[-1]) == 'tot' else None   # the parts of the right-of-use assets are not shown one by one
        elif k == 'tot' and '유형자산' in grp: k = 'sub'
        if not k or k == 'sub' or (k in seen and k in ('tot', 'rou', 'cip', 'land')): continue
        if not any(val(r[i]) is not None for i in ms if i < len(r)): continue   # a heading line without figures
        seen.add(k)
        for i, m in ms.items():
            if i < len(r):
                v = val(r[i]); d = out.setdefault(k, {})
                if v is not None: d[m] = d.get(m, 0) + v
                else: d.setdefault(m, 0)
    return out if len(out) >= 3 else None

def adds_up(d, tol=1e-4):
    """Opening balance plus the movements equals the closing balance (some reports print deductions without a minus sign)."""
    if 'open' not in d or 'close' not in d: return False
    mv = [(m, v) for m, v in d.items() if m not in ('open', 'close')]
    a = d['open'] + sum(v for _, v in mv); b = d['open'] + sum(-abs(v) if m in ('dep', 'disp', 'imp') else v for m, v in mv)
    lim = max(3, abs(d['close']) * tol)
    return abs(a - d['close']) <= lim or abs(b - d['close']) <= lim

SCALE = None   # the unit of the last PPE note read (1 = won, 1000 = thousand won)
def ppe_note(ts, basis, bs):
    """The period's movement table of one report: ({category: {movement: KRW}}, how it was checked). bs = property, plant and equipment on the balance sheet (won), or None."""
    cand = []
    for t in ts:
        if 'p' not in t['k'] or not re.search(r'주석|유형자산', t['s']) or ('연결' in t['s']) != (basis == 'C'): continue
        rf = rollfwd(t['g'])
        if not rf: continue
        good = [k for k, d in rf.items() if adds_up(d)]
        if 'tot' in good and len(rf) >= 4:   # the table's own total adds up: every line is kept as filed
            bad = [k for k in rf if k not in good and k != 'rou']
            if len(bad) == 1 and 'rou' not in rf:   # one line with a misprinted figure (a digit lost): the figure that makes both the line and the column add up to the total
                for m in rf['tot']:
                    if m in ('open', 'close'): continue
                    fix = rf['tot'][m] - sum(d.get(m, 0) for k, d in rf.items() if k not in ('tot', bad[0]))
                    if adds_up({**rf[bad[0]], m: fix}): rf[bad[0]][m] = fix; break
        elif len(good) < max(1, len(rf) - 1): continue  # otherwise at most one line may fail (it is then left out)
        else: rf = {k: rf[k] for k in good}
        tot = rf['tot']['close'] if 'tot' in rf else sum(d['close'] for k, d in rf.items())
        cand.append((rf, tot))
    global SCALE
    SCALE = None
    if not cand: return None, 'none'
    for rf, tot in cand:
        for sc in (1, 1e3, 1e6):
            for adj in (0, -rf.get('rou', {}).get('close', 0)):
                if bs and abs((tot + adj) * sc - bs) <= max(2e6, abs(bs) * 2e-4): SCALE = sc
                if SCALE: return {k: {m: v * sc for m, v in d.items()} for k, d in rf.items()}, 'tied'
    rf, tot = cand[0]
    if bs:  # the balance sheet may hold right-of-use assets or investment property in another way: accept the first table when it is within 12%
        for sc in (1, 1e3, 1e6):
            if abs(tot * sc - bs) <= abs(bs) * .12: return {k: {m: v * sc for m, v in d.items()} for k, d in rf.items()}, 'near'
        return None, 'off'
    sc = 1e3 if tot < 3e9 else 1
    return {k: {m: v * sc for m, v in d.items()} for k, d in rf.items()}, 'first'

def unpaid(ts, basis):
    """Property, plant and equipment bought but not yet paid for, from the non-cash transactions of the cash flow note: (this period, the same period a year before), cumulative; None where the report has no such line."""
    got = []
    for t in ts:
        if 'p' not in t['k'] or ('연결' in t['s']) != (basis == 'C') or not re.search(r'주석|현금흐름', t['s']): continue
        for r in t['g']:
            l = nz(r[0])
            if '미지급' in l and re.search(r'유형자산|건설중', l) and '무형' not in l and '감소' not in l.replace('증가(감소)', '').replace('증감', ''):
                vs = [v for v in (val(x) for x in r[1:]) if v is not None]
                if len(set(vs)) == 1: vs = vs[:1]   # the same figure printed in two columns
                got += vs[:2 - len(got)]
        if len(got) >= 2: break
    return (got + [None, None])[:2]

# ---------- reading: statements (capex paid, balance sheet) ----------
def stmt(rows):
    if not rows: return {}
    out = {}
    for r in rows:
        i, n, v = (r.get('account_id') or ''), nz(r.get('account_nm') or ''), val(str(r.get('thstrm_amount') or ''))
        if v is None: continue
        if r.get('sj_div') == 'BS':
            if i.endswith('_PropertyPlantAndEquipment') or n == '유형자산': out.setdefault('ppe', v)
            elif n == '사용권자산' or i.endswith('RightofuseAssets'): out.setdefault('rou', v)
        elif r.get('sj_div') == 'CF':
            if 'PurchaseOfPropertyPlantAndEquipment' in i or re.match(r'^유형자산의?(취득|증가)$', n): out['capex'] = out.get('capex', 0) + abs(v)
            elif 'PurchaseOfIntangibleAssets' in i or re.match(r'^무형자산의?(취득|증가)$', n): out['intang'] = out.get('intang', 0) + abs(v)
            elif 'ProceedsFromSalesOfPropertyPlantAndEquipment' in i or re.match(r'^유형자산의?(처분|감소)$', n): out['sale'] = out.get('sale', 0) + abs(v)
            elif re.match(r'^(토지|건물|구축물|기계장치|차량운반구|시설장치|금형|건설중인자산|공구.*|.*비품)의(취득|증가)$', n): out['capex_parts'] = out.get('capex_parts', 0) + abs(v)
    if 'capex' not in out and 'capex_parts' in out: out['capex'] = out['capex_parts']
    out.pop('capex_parts', None)
    return out

# ---------- reading: capacity, output, utilisation (business section) ----------
PER = re.compile(r'(20\d{2})\s*년|제\s*\d+\s*기')
def cap_tables(ts, year):
    """[(kind, entity named in the caption, unit, rows)] with rows = [(labels by heading, value of this period, {earlier year: value})]; kind = cap / prod / util."""
    out, mode, ent, unit, prev = [], None, '', '', ''
    for t in ts:
        if 'b' not in t['k']: continue
        g = t['g']; cap = (prev + ' ' + t['c'])[-420:] + ' ' + (' '.join(g[0]) if len(g) == 1 else ''); prev = ''
        tail = re.sub(r'생산실적\s*및\s*가동률', '생산실적', cap[-230:])
        pos = {k: tail.rfind(w) for k, w in (('cap', '생산능력'), ('prod', '생산실적'), ('util', '가동률'))}
        stop = max(tail.rfind(w) for w in ('설비의 현황', '설비 현황', '시설투자', '투자 계획', '투자계획', '매출실적', '수주상황', '주요사업장'))
        best = max(pos, key=pos.get)
        if pos[best] > stop: mode = best
        elif stop >= 0: mode = None
        m = re.search(r'단위\s*[:：]?\s*([^)]{1,40})\)', cap[-120:]);  unit = m[1].strip() if m else unit
        m = re.search(r'(?:\((?:가|나|다|라|마|바|\d)\)|[◆\-※]|[①-⑩])\s*([^()◆①-⑩]{2,40}?)\s*(?:\(단위[^)]*\))?\s*$', t['c'].strip())
        if m and not re.search(r'생산능력|생산실적|가동률|산출|기준', m[1]): ent = m[1].strip()
        elif re.search(r'생산능력|생산실적', t['c'][-60:]) and not m: ent = ''
        if len(g) == 1: prev = t['c']; continue
        if not mode: continue
        if len(set(g[0])) == 1 and '단위' in g[0][0]:  # the unit as the first line of the table
            m = re.search(r'단위\s*[:：]?\s*([^)]{1,40})\)', g[0][0]); unit = m[1].strip() if m else unit; g = g[1:]
            if len(g) < 2: continue
        head = g[0]; pc = [i for i, h in enumerate(head) if PER.search(h)]
        uc = {('cap' if '가능' in nz(h) or '능력' in nz(h) else 'util' if '가동률' in nz(h) else 'prod'): i for i, h in enumerate(head) if re.search(r'생산가능|생산능력|생산수량|생산실적|가동률', nz(h))}
        if len(uc) >= 2:  # one table with capacity, output and utilisation side by side
            first = min(uc.values()); rows = []
            for r in g[1:]:
                labs = {nz(head[i]): r[i].strip() for i in range(min(first, len(r))) if num(r[i]) is None}
                rows.append((labs, {k: num(r[i]) for k, i in uc.items() if i < len(r)}, {}))
            out.append(('all', ent, unit, rows)); continue
        if len(pc) < 2: continue
        hy = {}
        for i in pc:
            m = re.search(r'(20\d{2})\s*년', head[i]); hy[i] = int(m[1]) if m else None
        cur = next((i for i in pc if hy[i] == year), pc[0])
        rows = []
        for r in g[1:]:
            if len(r) <= max(pc) or all(num(r[i]) is None for i in pc): continue
            labs = {nz(head[i]) or str(i): r[i].strip() for i in range(min(pc)) if num(r[i]) is None}
            rows.append((labs, num(r[cur]), {hy[i]: num(r[i]) for i in pc if i != cur and hy[i]}))
        if rows: out.append((mode, ent, unit, rows))
    return out


def num(x):
    x = x.replace(' ', '').replace(',', '')
    neg = x.startswith('(') and x.endswith(')') or x.startswith('-') or x.startswith('△')
    x = x.strip('()-△%')
    try: v = float(x)
    except ValueError: return None
    return -v if neg else v

# the production sites of each company: (key, English name, is it the listed company itself, how reports name it)
ENTS = {
    'Cosmax': [('kr', 'Cosmax (Korea)', 1, r'^코스맥스(\(주\)|주식회사|㈜)?$'), ('cn', 'Cosmax China (Shanghai)', 0, r'차이나|CHINA'), ('ys', 'Yatsen Biotechnology (Guangzhou)', 0, r'YATSEN|이센'), ('gz', 'Cosmax Guangzhou', 0, r'광저우|GUANGZHOU'),
               ('us', 'Cosmax USA', 0, r'유에스에이|COSMAXUSA'), ('nw', 'Nu-World (US)', 0, r'누월드|NU-?WORLD'), ('id', 'Cosmax Indonesia', 0, r'인도네시아|INDONESIA'), ('th', 'Cosmax Thailand', 0, r'타일랜드|태국|THAILAND')],
    'Kolmar Korea': [('kr', 'Kolmar Korea (Korea)', 1, r'^한국콜마|관정|부천|전의|전동|세종'), ('bj', 'Kolmar Cosmetics Beijing', 0, r'Beijing|북경'), ('wx', 'Kolmar Cosmetics Wuxi', 0, r'Wuxi|무석'),
                     ('us', 'HK Kolmar USA (formerly PTP)', 0, r'ProcessTechnologies|KolmarUSA|PTP'), ('ca', 'HK Kolmar Canada (formerly CSR)', 0, r'CSR|Canada')],
    'Cosmecca Korea': [('kr', 'Cosmecca Korea (Korea)', 1, r'^한국'), ('cn', 'China', 0, r'^중국'), ('us', 'US (Englewood Lab)', 0, r'^미국')],
}
TOTW = re.compile(r'^(총?합계|계|소계)$')
def ent_key(name, label):
    l = nz(label).upper() if re.search(r'[A-Za-z]', label) else nz(label)
    for k, _, _, pat in ENTS[name]:
        if re.search(pat, l, re.I): return k

def capacity(name, ts, year):
    """{site: {'cap': .., 'prod': .., 'util': ..}} of the report's own period and {earlier year: the same} from its comparison columns; cosmetics only, thousand pieces."""
    now, past = {}, {}
    def put(d, e, kind, v):
        if v is None: return
        x = d.setdefault(e, {})
        if kind + '_t' in x: return            # the site's own total line is already in
        x[kind] = x.get(kind, 0) + v
    for kind, cap_ent, unit, rows in cap_tables(ts, year):
        if '천개' not in unit and '천 개' not in unit and not re.search(r'1,?000\s*(개|EA)', unit): continue
        sites = {ent_key(name, v) for labs, _, _ in rows for h, v in labs.items() if '사업소' in h or '회사' in h or '법인' in h} - {None}
        for labs, v, old in rows:
            seg = next((x for h, x in labs.items() if '부문' in h), '')
            if seg and not re.search(r'화장품|합계|소계', seg): continue   # pharmaceuticals, packaging: other units, not shown here
            site = next((x for h, x in labs.items() if ('사업소' in h or '회사' in h or '법인' in h) and '부문' not in h), '') or next((x for h, x in labs.items() if '사업소' in h), '')
            item = next((x for h, x in labs.items() if '품' in h), '')
            e = ent_key(name, site) or (ent_key(name, cap_ent) if cap_ent else None)
            total = bool(TOTW.match(nz(item))) or bool(TOTW.match(nz(site)))
            if not e:
                # plants of one company listed one by one (Kolmar until 2017): the segment's subtotal line is the company's figure
                if not (total and seg and '화장품' in seg and len(sites) <= 1): continue
                e = next(iter(sites), None) or ('bj' if any('북경' in str(l) for l, _, _ in rows) else 'kr')
            elif total and not cap_ent and not TOTW.match(nz(site)) is False and TOTW.match(nz(site)): continue  # the grand total over all sites
            if kind == 'all':
                for k2, x in v.items():
                    if x is not None: now.setdefault(e, {})[k2] = x
                continue
            if total and (cap_ent or len(sites) <= 1):
                now.setdefault(e, {})[kind] = v if v is not None else now.get(e, {}).get(kind); now[e][kind + '_t'] = 1
                for y, x in old.items():
                    if x is not None: past.setdefault(y, {}).setdefault(e, {})[kind] = x; past[y][e][kind + '_t'] = 1
                continue
            put(now, e, kind, v)
            for y, x in old.items(): put(past.setdefault(y, {}), e, kind, x)
    clean = lambda d: {e: {k: v for k, v in x.items() if not k.endswith('_t') and v is not None} for e, x in d.items()}
    return clean(now), {y: clean(d) for y, d in past.items()}



# ---------- building data/odm.json ----------
ORD = '123A'
def bn(v): return None if v is None else round(v / 1e9, 3)
def build(name, code, cache, cfs_rows):
    have = cache['list'].get(code, {})
    jobs = sorted(have, key=lambda j: (j[:4], ORD.index(j[5])))
    # capacity and output: the report's own figures, cumulative from January as filed; a year without its annual report is taken from a later report's comparison column
    capy, fy_old = {}, {}
    for j in jobs:
        ts = cache['docs'].get(have[j][0]) or []
        now, past = capacity(name, ts, int(j[:4]))
        if now: capy[j] = now
        for y, d in past.items(): fy_old.setdefault(y, {}).update({e: x for e, x in d.items() if x})
    cap = {}
    for j, d in capy.items():
        y, k = j[:4], j[5]
        cap[f'{y}FY' if k == 'A' else f'{y}Q{k}'] = {e: [x.get('cap'), x.get('prod'), x.get('util')] for e, x in d.items() if x.get('cap') or x.get('prod')}
    for y, d in fy_old.items():
        if f'{y}FY' not in cap and y >= FIRST_YEAR - 2: cap[f'{y}FY'] = {e: [x.get('cap'), x.get('prod'), None] for e, x in d.items() if x.get('cap') or x.get('prod')}
    # a company that prints the full-year capacity in its quarterly reports (Cosmax): marked, so that the page sets output against the months passed
    annual_cap = {}
    for y in sorted({p[:4] for p in cap}):
        q1, ref = cap.get(f'{y}Q1'), cap.get(f'{int(y) - 1}FY') or cap.get(f'{y}FY')
        if q1 and ref:
            r = [q1[e][0] / ref[e][0] for e in q1 if e in ref and q1[e][0] and ref[e][0]]
            if r: annual_cap[y] = sorted(r)[len(r) // 2] > .6
    # property, plant and equipment: the notes of the consolidated (C) and the separate (S) statements, and what was paid (cash flow statement)
    ppe, checks = {}, []
    for basis in 'CS':
        ytd = {}
        for j in jobs:
            if basis == 'C': e = cfs_rows.get(f'{code}|{j}'); sm = stmt(e[2]) if e and e[1] == 'CFS' else {}
            else: e = cache['ofs'].get(f'{code}|{j}'); sm = stmt(e[1]) if e else {}
            rf, how = ppe_note(cache['docs'].get(have[j][0]) or [], basis, sm.get('ppe'))
            if how in ('off', 'none') and sm.get('ppe'): checks.append([basis, j, 'no movement table read' if how == 'none' else 'the movement table does not match the balance sheet'])
            d = {'capex': sm.get('capex'), 'intang': sm.get('intang'), 'sale': sm.get('sale'), 'bs': sm.get('ppe')}
            up = unpaid(cache['docs'].get(have[j][0]) or [], basis)
            if up[0] is not None and SCALE: d['unpaid'] = abs(up[0]) * SCALE   # the notes of one report share a unit
            if rf:
                parts = [k for k in rf if k not in ('tot', 'rou')]
                d['add'] = {k: rf[k].get('add', 0) for k in parts}; d['bal'] = {k: rf[k]['close'] for k in parts}
                d['dep'] = {k: abs(rf[k].get('dep', 0)) for k in parts}; d['bc'] = {k: rf[k].get('bc', 0) for k in parts}
                if not parts: d['add'], d['bal'], d['dep'], d['bc'], d['only_total'] = {'tot': rf['tot'].get('add', 0)}, {'tot': rf['tot']['close']}, {'tot': abs(rf['tot'].get('dep', 0))}, {'tot': rf['tot'].get('bc', 0)}, 1
                for f in ('add', 'dep', 'bal'): d[f + 't'] = sum(d[f].values())
                # reports print this line with or without brackets for the same thing: it is shown as a plus when more was booked than paid, as a minus when more was paid than booked
                if d.get('unpaid') is not None and d.get('capex') is not None and d['addt'] < d['capex']: d['unpaid'] = -d['unpaid']
                if 'cip' in rf: d['cipout'] = -rf['cip'].get('trans', 0)   # finished and moved to buildings, machinery and so on
                if 'rou' in rf: d['rou'] = [rf['rou'].get('add', 0), rf['rou']['close']]
                d['how'] = how
            if not rf: d.pop('unpaid', None)
            ytd[j] = d
        out = {}
        for j in jobs:
            y, k = j[:4], j[5]; d = ytd[j]; prev = ytd.get(f'{y}-{ORD[ORD.index(k) - 1]}') if k != '1' else {}
            def flow(f, d=d, prev=prev):
                if d.get(f) is None or prev is None or (prev and prev.get(f) is None): return None
                if isinstance(d[f], dict):
                    if prev and ('tot' in d[f]) != ('tot' in prev[f]): return None   # one report gives the lines, the other only the total
                    a, b = dict(d[f]), dict(prev.get(f) or {})
                    if prev and set(a) != set(b):   # a line named differently in the two reports (e.g. tools shown under "other" in the annual report): those lines go to "other" on both sides
                        for x in (a, b):
                            for c in [c for c in x if c not in a or c not in b]: x['oth'] = x.get('oth', 0) + x.pop(c)
                    return {c: bn(a.get(c, 0) - b.get(c, 0)) for c in {**b, **a}}
                return bn(d[f] - (prev.get(f) or 0))
            def pack(fl):
                o = {'capex': fl('capex'), 'intang': fl('intang'), 'sale': fl('sale'), 'add': fl('add'), 'dep': fl('dep'), 'bc': fl('bc'), 'cipout': fl('cipout'), 'unpaid': fl('unpaid'), 'addt': fl('addt'), 'dept': fl('dept'), 'balt': bn(d.get('balt')),
                     'bal': {c: bn(v) for c, v in d['bal'].items()} if d.get('bal') else None, 'bs': bn(d.get('bs'))}
                if d.get('rou'): o['rou'] = [None, bn(d['rou'][1])]
                return {a: b for a, b in o.items() if b is not None}
            q = pack(flow)
            if q: out[f'{y}Q{4 if k == "A" else k}'] = q
            if k == 'A':
                full = pack(lambda f: ({c: bn(v) for c, v in d[f].items()} if isinstance(d.get(f), dict) else bn(d.get(f))))
                if d.get('rou'): full['rou'] = [bn(d['rou'][0]), bn(d['rou'][1])]
                if full: out[f'{y}FY'] = full
        ppe[basis] = out
    return {'name': name, 'corp_code': code, 'sites': [[k, en, p] for k, en, p, _ in ENTS[name] if any(k in d for d in cap.values())], 'cap': cap, 'annual_cap': annual_cap, 'ppe': ppe, 'check': checks}

def main():
    cache = collect()
    print('saved:', len(cache['docs']), 'documents,', len(cache['ofs']), 'separate statements', flush=True)
    try: cfs = json.loads(gzip.open(os.path.join(DATA, 'dart_rows.json.gz'), 'rt', encoding='utf-8').read())
    except Exception: cfs = {}
    out = {'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'unit': 'KRW bn; capacity and output in thousand pieces', 'cats': CAT_EN, 'companies': []}
    try: old = json.load(open(OUT))
    except Exception: old = None
    for name, code, _ in COMPANIES:
        c = build(name, code, cache, cfs)
        print(name, len(c['cap']), 'capacity periods,', len(c['ppe']['C']), 'consolidated and', len(c['ppe']['S']), 'separate periods,', len(c['check']), 'open points', flush=True)
        out['companies'].append(c)
    if old and not KEY: out['updated'] = old['updated']
    if old and [c for c in old['companies']] == out['companies']: return print('no change', flush=True)
    with open(OUT, 'w', encoding='utf-8') as f: json.dump(out, f, ensure_ascii=False, separators=(',', ':'))

if __name__ == '__main__': main()
