"""Read Apple Music's most-played charts (top 100 albums and songs of Korea, Japan and the US) and write data/kpop/applemusic.json.

Run by .github/workflows/music.yml (Update button on K-Pop > Apple Music). No key. Standard library only.

Apple gives the current ranking only (order, no play counts), so the history is what this job has collected, one list per day
(Korea time; a later run on the same day replaces the earlier one). Every day's lists are kept in data/kpop/applemusic/YYYY-MM.json;
the file the page reads holds the last KEEP days.

"""
import json, os, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'kpop')
URL = 'https://rss.marketingtools.apple.com/api/v2/{c}/music/most-played/100/{k}.json'
COUNTRIES = [['kr', 'Korea'], ['jp', 'Japan'], ['us', 'US']]
KINDS = ['albums', 'songs']
KEEP = 92
NOW = datetime.now(timezone.utc)
DAY = (NOW + timedelta(hours=9)).strftime('%Y-%m-%d')

def get(url):
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            return json.loads(urllib.request.urlopen(req, timeout=40).read())
        except Exception as e:
            err = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f'{url}: {err}')


def load(name):
    p = os.path.join(DIR, name)
    if not os.path.exists(p):
        return {}
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def save(name, d):
    p = os.path.join(DIR, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, separators=(',', ':'))
        f.write('\n')
    print('Wrote', name, os.path.getsize(p), 'bytes')


def main():
    d, month, bad, got = load('applemusic.json'), load(f'applemusic/{DAY[:7]}.json'), [], 0
    items = month.setdefault('items', {})
    day = month.setdefault('days', {}).setdefault(DAY, {})
    for c, _ in COUNTRIES:
        for k in KINDS:
            try:
                rows = get(URL.format(c=c, k=k))['feed']['results']
                if len(rows) < 50:
                    raise RuntimeError(f'only {len(rows)} ranks')
            except Exception as e:
                bad.append(f'{c} {k}: {e}')
                continue
            for r in rows:  # [title, artist, release date]
                items[r['id']] = [r.get('name', ''), r.get('artistName', ''), r.get('releaseDate', '')]
            day.setdefault(c, {})[k] = [r['id'] for r in rows]
            got += 1
    print('\n'.join(bad))
    if not got:
        sys.exit('Apple gave no chart; keeping the old data file.')
    save(f'applemusic/{DAY[:7]}.json', month)
    days = {**d.get('days', {}), DAY: day}
    days = {k: days[k] for k in sorted(days)[-KEEP:]}
    used = {i for v in days.values() for kinds in v.values() for ids in kinds.values() for i in ids}
    known = {**d.get('items', {}), **items}
    save('applemusic.json', {'v': 1, 'updated': NOW.strftime('%Y-%m-%dT%H:%M:%SZ'), 'countries': COUNTRIES,
                             'items': {i: known[i] for i in sorted(used) if i in known}, 'days': days})


if __name__ == '__main__':
    main()
