"""Read Apple's music charts and write data/kpop/applemusic.json and data/kpop/itunes.json.

Apple Music: most played, top 100 albums and songs of Korea, Japan, the US, Taiwan, Hong Kong and the UK.
iTunes Store: best-selling downloads, up to 100 albums and songs of the same countries except Korea, all genres and the K-Pop genre
(chart keys albums, songs, albums51, songs51). The lists are often shorter than 100.

Run by .github/workflows/music.yml (Update button on K-Pop > Apple Music). No key. Standard library only.

Apple gives the current ranking only (order, no play counts), so the history is what this job has collected, one list per day
(Korea time; a later run on the same day replaces the earlier one). Every day's lists are kept in data/kpop/<name>/YYYY-MM.json;
the file the page reads holds the last KEEP days.

"""
import json, os, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'kpop')
URL = 'https://rss.marketingtools.apple.com/api/v2/{c}/music/most-played/100/{k}.json'
COUNTRIES = [['kr', 'Korea'], ['jp', 'Japan'], ['us', 'US'], ['tw', 'Taiwan'], ['hk', 'Hong Kong'], ['gb', 'UK']]
KINDS = ['albums', 'songs']
# iTunes Store: best-selling downloads, all genres and Apple's K-Pop genre (51). Korea has no iTunes music store, so its feed is empty.
ITUNES = 'https://itunes.apple.com/{c}/rss/top{k}/limit=100{g}/json'
STORES = [['jp', 'Japan'], ['us', 'US'], ['tw', 'Taiwan'], ['hk', 'Hong Kong'], ['gb', 'UK']]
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


def collect(name, countries, charts, rows_of, least):
    """one source: read every chart of every country and add today's lists to <name>.json and <name>/YYYY-MM.json.
    charts: [key in the file, address]; rows_of(answer) -> [[id, title, artist, release date]]. True when something was read."""
    d, month, bad, got = load(f'{name}.json'), load(f'{name}/{DAY[:7]}.json'), [], 0
    items = month.setdefault('items', {})
    day = month.setdefault('days', {}).setdefault(DAY, {})
    for c, _ in countries:
        for k, url in charts:
            time.sleep(1)  # Apple refuses calls now and then when they come too fast
            try:
                rows = rows_of(get(url.format(c=c)))
                if len(rows) < least:
                    raise RuntimeError(f'only {len(rows)} ranks')
            except Exception as e:
                bad.append(f'{name} {c} {k}: {e}')
                continue
            for r in rows:
                items[r[0]] = r[1:]
            day.setdefault(c, {})[k] = [r[0] for r in rows]
            got += 1
    print('\n'.join(bad))
    if not got:
        return False
    save(f'{name}/{DAY[:7]}.json', month)
    days = {**d.get('days', {}), DAY: day}
    days = {k: days[k] for k in sorted(days)[-KEEP:]}
    used = {i for v in days.values() for kinds in v.values() for ids in kinds.values() for i in ids}
    known = {**d.get('items', {}), **items}
    save(f'{name}.json', {'v': 1, 'updated': NOW.strftime('%Y-%m-%dT%H:%M:%SZ'), 'countries': countries,
                          'items': {i: known[i] for i in sorted(used) if i in known}, 'days': days})
    return True


def apple_rows(d):
    return [[r['id'], r.get('name', ''), r.get('artistName', ''), r.get('releaseDate', '')] for r in d['feed']['results']]


def itunes_rows(d):
    e = d['feed'].get('entry', [])
    e = [e] if isinstance(e, dict) else e
    return [[r['id']['attributes']['im:id'], r['im:name']['label'], r['im:artist']['label'], r.get('im:releaseDate', {}).get('label', '')[:10]] for r in e]


def main():
    ok = collect('applemusic', COUNTRIES, [[k, URL.replace('{k}', k)] for k in KINDS], apple_rows, 50)
    ok = collect('itunes', STORES, [[k + g, ITUNES.replace('{k}', k).replace('{g}', '/genre=51' if g else '')] for k in KINDS for g in ('', '51')], itunes_rows, 20) or ok
    if not ok:
        sys.exit('Apple gave no chart; keeping the old data files.')


if __name__ == '__main__':
    main()
