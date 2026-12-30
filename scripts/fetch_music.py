"""Read Apple Music's most-played charts (top 100 albums and songs of Korea, Japan and the US) and write data/kpop/applemusic.json.

Run by .github/workflows/music.yml (Update button on K-Pop > Apple Music). No key. Standard library only.

Apple gives the current ranking only (order, no play counts), so the history is what this job has collected, one list per day
(Korea time; a later run on the same day replaces the earlier one). Every day's lists are kept in data/kpop/applemusic/YYYY-MM.json;
the file the page reads holds the last KEEP days.

K-Pop = Apple's own genre tag on the album or song. Company = the artist's label group, from the LABELS list below (kept by hand:
only acts of the four listed companies; soloists who left are not listed, BIGBANG and 2NE1 stay under YG, which released their albums).
"""
import json, os, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'kpop')
URL = 'https://rss.marketingtools.apple.com/api/v2/{c}/music/most-played/100/{k}.json'
COUNTRIES = [['kr', 'Korea'], ['jp', 'Japan'], ['us', 'US']]
KINDS = ['albums', 'songs']
KEEP = 92
NOW = datetime.now(timezone.utc)
DAY = (NOW + timedelta(hours=9)).strftime('%Y-%m-%d')
KPOP = '51'  # Apple's genre id for K-Pop

LABELS = {
    'HYBE': ['BTS', '방탄소년단', 'RM', 'Jin', '진', 'SUGA', 'Agust D', 'j-hope', 'Jimin', '지민', 'V', '뷔', 'Jung Kook', '정국', 'SEVENTEEN', '세븐틴',
             'BSS', '부석순', 'HOSHI X WOOZI', 'JEONGHAN X WONWOO', 'TOMORROW X TOGETHER', '투모로우바이투게더', 'YEONJUN', 'ENHYPEN', '엔하이픈',
             'LE SSERAFIM', '르세라핌', 'NewJeans', '뉴진스', 'ILLIT', '아일릿', 'BOYNEXTDOOR', '보이넥스트도어', 'TWS', '투어스', 'KATSEYE', '&TEAM',
             'CORTIS', '코르티스', 'ZICO', '지코', 'aoen'],
    'SM Entertainment': ['aespa', '에스파', 'NCT', 'NCT 127', 'NCT DREAM', 'NCT WISH', 'NCT U', 'WayV', 'RIIZE', '라이즈', 'Red Velvet', '레드벨벳',
                         'Red Velvet - IRENE & SEULGI', 'EXO', '엑소', 'SHINee', '샤이니', 'KEY', '키', 'MINHO', '민호', 'TVXQ!', '동방신기', 'SUPER JUNIOR', '슈퍼주니어',
                         "Girls' Generation", '소녀시대', 'TAEYEON', '태연', 'Hearts2Hearts', '하츠투하츠', 'KAI', '카이', 'SUHO', '수호', 'DOYOUNG', '도영', 'MARK', '마크',
                         'JAEHYUN', '재현', 'TAEYONG', '태용', 'HAECHAN', '해찬', 'TEN', 'YUTA', 'WENDY', '웬디', 'SEULGI', '슬기', 'IRENE', '아이린', 'JOY', '조이', 'YERI', 'KARINA',
                         'KANGTA', '강타', 'BoA', '보아', 'HYO', 'YOONA', '윤아'],
    'JYP Entertainment': ['TWICE', '트와이스', 'NAYEON', '나연', 'JIHYO', '지효', 'TZUYU', '쯔위', 'CHAEYOUNG', '채영', 'MISAMO', 'Stray Kids', '스트레이 키즈',
                          'ITZY', '있지', 'YEJI', '예지', 'NMIXX', '엔믹스', 'DAY6', '데이식스', 'Young K', 'Xdinary Heroes', '엑스디너리 히어로즈', 'NiziU', 'NEXZ',
                          'KickFlip', '킥플립', '2PM', 'J.Y. Park', '박진영', 'VCHA', 'GIRLSET'],
    'YG Entertainment': ['BLACKPINK', '블랙핑크', 'BIGBANG', '빅뱅', '2NE1', 'BABYMONSTER', '베이비몬스터', 'TREASURE', '트레저', 'AKMU', '악뮤', 'WINNER', '위너', 'LEE CHANHYUK', '이찬혁',
                         'LEE SUHYUN', '이수현'],
}
norm = lambda s: re.sub(r'\s+', ' ', s).strip().casefold()
BY_ARTIST = {norm(a): co for co, acts in LABELS.items() for a in acts}


def company(artist):
    """the company of the first listed act among the credited artists ('A & B', 'A, B'); '' when none is listed"""
    if norm(artist) in BY_ARTIST:
        return BY_ARTIST[norm(artist)]
    for a in re.split(r'\s*(?:,|&| x | X |、)\s*', artist):
        if norm(a) in BY_ARTIST:
            return BY_ARTIST[norm(a)]
    return ''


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
            for r in rows:  # [title, artist, release date, 1 = tagged K-Pop by Apple, company]
                kpop = int(any(g.get('genreId') == KPOP for g in r.get('genres', [])))
                items[r['id']] = [r.get('name', ''), r.get('artistName', ''), r.get('releaseDate', ''), kpop, company(r.get('artistName', ''))]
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
    save('applemusic.json', {'v': 1, 'updated': NOW.strftime('%Y-%m-%dT%H:%M:%SZ'), 'countries': COUNTRIES, 'cos': list(LABELS),
                             'items': {i: known[i] for i in sorted(used) if i in known}, 'days': days})


if __name__ == '__main__':
    main()
