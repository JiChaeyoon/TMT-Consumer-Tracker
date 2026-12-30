"""Read the US FDA decisions on products of Korean medical aesthetics companies from openFDA and write data/kmed/fda.json.

Run by .github/workflows/fda.yml (Update button on K-Medical Aesthetics > FDA). No key (openFDA allows 1,000 calls a day
without one; this takes about 50). Standard library only.

Three FDA lists are read for each company name:
  device/510k     510(k) clearances (most devices: lasers, ultrasound, radiofrequency)
  device/pma      premarket approvals (class III devices such as dermal fillers); original approvals only, no supplements
  drug/drugsfda   drug and biologic approvals (botulinum toxin = BLA); the first approval of each application, no generic copies (ANDA)
A row is one decision as FDA lists it. The company is matched on the applicant / sponsor name FDA shows, so a product filed
by a US partner under the partner's name is found only when that partner is in the list below.
"""
import json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'kmed', 'fda.json')
API = 'https://api.fda.gov/'
# name on the site, 1 = company tracked on the site (0 = Korean peer; the page lists both together), names searched in FDA's applicant / sponsor field
COS = [
    ['PharmaResearch', 1, ['pharmaresearch']],
    ['Classys', 1, ['classys']],
    ['Hugel', 1, ['hugel']],
    ['L&C Bio', 1, ['l&c bio', 'lnc bio']],
    ['Lutronic', 0, ['lutronic']],
    ['Wontech', 0, ['wontech', 'won tech']],
    ['Jeisys Medical', 0, ['jeisys']],
    ['Viol', 0, ['viol']],
    ['Asterasys', 0, ['asterasys']],
    ['Ilooda', 0, ['ilooda']],
    ['Laseroptek', 0, ['laseroptek']],
    ['ShenB', 0, ['shenb']],
    ['Daewoong', 0, ['daewoong', 'evolus']],  # Evolus is the US partner that holds the approval of Daewoong's toxin
]


def get(path, search):
    """every row of one openFDA search; [] when FDA has none"""
    rows, skip = [], 0
    while True:
        url = f'{API}{path}.json?search={urllib.parse.quote(search)}&limit=100&skip={skip}'
        for i in range(5):
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                d = json.loads(urllib.request.urlopen(req, timeout=40).read())
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:  # openFDA answers 404 when nothing matches
                    return rows
                err = e
                if e.code == 429:  # too many calls for the moment
                    time.sleep(20)
            except Exception as e:
                err = e
            time.sleep(3 * (i + 1))
        else:
            raise RuntimeError(f'{path} {search}: {err}')
        rows += d.get('results', [])
        skip += 100
        if skip >= d.get('meta', {}).get('results', {}).get('total', 0):
            return rows
        time.sleep(.3)


iso = lambda s: f'{s[:4]}-{s[4:6]}-{s[6:8]}' if s and '-' not in s and len(s) >= 8 else (s or '')
clean = lambda t: re.sub(r'[\x00-\x1f\x7f-\x9f]', '', t or '').strip()
one = lambda v: v[0] if isinstance(v, list) and v else (v or '')


def company(name, terms):
    """rows: [decision date, company, type, number, product, kind of product, date received, applicant as FDA shows it]"""
    out = []
    q = ' OR '.join(f'"{t}"' for t in terms)
    for r in get('device/510k', f'applicant:({q})'):
        out.append([iso(r.get('decision_date')), name, '510(k)', r.get('k_number', ''), clean(r.get('device_name')),
                    one(r.get('openfda', {}).get('device_name')), iso(r.get('date_received')), r.get('applicant', '')])
    for r in get('device/pma', f'applicant:({q})'):
        if r.get('supplement_number'):
            continue
        out.append([iso(r.get('decision_date')), name, 'PMA', r.get('pma_number', ''), clean(r.get('trade_name')),
                    r.get('generic_name', ''), iso(r.get('date_received')), r.get('applicant', '')])
    # the sponsor field is matched as one whole name, so it is searched by its first word; generic copies (ANDA) are left out
    drugs = [r for t in terms if t.isalnum() for r in get('drug/drugsfda', f'sponsor_name:{t.upper()}*')]
    for r in drugs:
        if not r.get('application_number', '').startswith(('BLA', 'NDA')):
            continue
        first = sorted((s for s in r.get('submissions', []) if s.get('submission_type') == 'ORIG' and s.get('submission_status') == 'AP'),
                       key=lambda s: s.get('submission_status_date', ''))
        if not first:
            continue
        no, prod = r.get('application_number', ''), r.get('products', [])
        brand = ', '.join(sorted({p.get('brand_name', '') for p in prod if p.get('brand_name')}))
        subst = ', '.join(sorted({a.get('name', '') for p in prod for a in p.get('active_ingredients', []) if a.get('name')}))
        out.append([iso(first[0].get('submission_status_date')), name, no[:3], no, brand, subst.capitalize(), '', r.get('sponsor_name', '')])
    return out


def main():
    rows, bad = [], []
    for name, _, terms in COS:
        try:
            got = company(name, terms)
        except Exception as e:
            bad.append(f'{name}: {e}')
            continue
        print(name, len(got), flush=True)
        rows += got
    print('\n'.join(bad))
    if bad:
        sys.exit('FDA did not answer for every company; keeping the old data file.')
    rows = sorted({tuple(r) for r in rows if r[0]}, key=lambda r: (r[0], r[3]), reverse=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump({'v': 1, 'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'cos': [[n, t] for n, t, _ in COS], 'rows': rows},
                  f, ensure_ascii=False, separators=(',', ':'))
        f.write('\n')
    print('Wrote', OUT, len(rows), 'rows')


if __name__ == '__main__':
    main()
