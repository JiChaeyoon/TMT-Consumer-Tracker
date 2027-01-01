"""Newest news headlines of each division's industry and companies, from Naver news search (NAVER API HUB).

Run by .github/workflows/news.yml with the repository secrets NAVER_CLIENT_ID and NAVER_CLIENT_SECRET.
Writes one file per division into the folder given as the first argument (default: out/): kgame.json, net.json, ...
    {"updated": "...Z", "groups": [{"k": "Krafton", "items": [[time (UTC), headline, link, press site], ...]}, ...]}

Only what Naver returns now is written: headline, link and time, no article text, and nothing is added to what an
earlier run found. The workflow publishes the files as the single commit of the branch `news`, replacing the one before,
so the repository holds the current list only and no history of past lists.

A search brings every article that mentions the word somewhere, so an article is kept only when its HEADLINE names the
company (HAS), and not only as part of another name (NO): "KT" is not "SKT" or the baseball team "KT 위즈".
"""
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

HUB = 'https://naverapihub.apigw.ntruss.com/search/v1/news'          # NAVER API HUB (Naver Cloud)
OLD = 'https://openapi.naver.com/v1/search/news.json'                # keys made on developers.naver.com
KEEP = 30        # headlines kept per company
PAUSE = 0.15     # seconds between calls (Naver allows about 10 a second)

# division -> [name on the site, [search words], [the headline must contain one of these], [ignored parts of a headline]]
# The first entry of each division is the industry itself. Order of the companies = the order on the site.
TERMS = {
    'kgame': [
        ['Industry', ['게임업계', '게임사'], ['게임업계', '게임사', '게임산업', '게임주'], []],
        ['NC', ['엔씨소프트'], ['엔씨소프트', '엔씨'], ['엔씨 다이노스', '엔씨다이노스']],
        ['Krafton', ['크래프톤'], ['크래프톤'], []],
        ['Pearl Abyss', ['펄어비스'], ['펄어비스'], []],
        ['Shift Up', ['시프트업'], ['시프트업'], []],
        ['Netmarble', ['넷마블'], ['넷마블'], []],
        ['Com2uS', ['컴투스'], ['컴투스'], []],
        ['Neowiz', ['네오위즈'], ['네오위즈'], []],
        ['Devsisters', ['데브시스터즈'], ['데브시스터즈'], []],
    ],
    'net': [
        ['Industry', ['이커머스 업계', '플랫폼 업계'], ['이커머스', '플랫폼 업계', '플랫폼업계', '온라인쇼핑', '포털'], []],
        ['Naver', ['네이버'], ['네이버'], []],
        ['Kakao', ['카카오'], ['카카오'], ['카카오뱅크', '카카오페이', '카카오게임즈', '카카오뱅', '카뱅']],
        ['Coupang', ['쿠팡'], ['쿠팡'], []],
    ],
    'kpop': [
        ['Industry', ['엔터주', 'K팝 업계'], ['엔터주', '엔터업계', '엔터 업계', '엔터사', 'K팝', 'K-팝', '케이팝'], []],
        ['HYBE', ['하이브'], ['하이브'], ['하이브리드']],
        ['SM Entertainment', ['SM엔터테인먼트', 'SM엔터'], ['SM엔터', 'SM 엔터', '에스엠엔터', 'SM'], ['SMR', 'SM그룹', 'SM상선']],
        ['JYP Entertainment', ['JYP엔터테인먼트', 'JYP'], ['JYP'], []],
        ['YG Entertainment', ['YG엔터테인먼트', 'YG엔터'], ['YG엔터', 'YG 엔터', '와이지엔터', 'YG'], []],
    ],
    'telco': [
        ['Industry', ['통신3사', '이통3사'], ['통신3사', '통신 3사', '이통3사', '이통 3사', '이통사', '통신업계', '통신사'], []],
        ['SKT', ['SK텔레콤', 'SKT'], ['SK텔레콤', 'SKT'], []],
        ['KT', ['KT'], ['KT'], ['KT위즈', 'KT 위즈', 'KT wiz', 'KT 소닉붐', 'KT소닉붐', 'KT 롤스터', 'KT롤스터', 'KT&G']],
        ['LG U+', ['LG유플러스'], ['LG유플러스', 'LG U+', 'LGU+', '유플러스', 'LG유플'], []],
    ],
    'beauty': [
        ['Industry', ['K뷰티', '화장품 업계'], ['K뷰티', 'K-뷰티', '화장품'], []],
        ['APR', ['에이피알'], ['에이피알'], []],
        ['Amorepacific', ['아모레퍼시픽'], ['아모레퍼시픽', '아모레'], []],
        ["d'Alba Global", ['달바글로벌'], ['달바글로벌', '달바'], []],
        ['Cosmax', ['코스맥스'], ['코스맥스'], []],
        ['Kolmar Korea', ['한국콜마'], ['한국콜마'], []],
        ['Cosmecca Korea', ['코스메카코리아'], ['코스메카'], []],
    ],
    'kmed': [
        ['Industry', ['미용의료기기', '보툴리눔 톡신', '스킨부스터'], ['미용의료', '미용 의료', '톡신', '스킨부스터', '필러', '피부미용'], []],
        ['PharmaResearch', ['파마리서치'], ['파마리서치'], []],
        ['Classys', ['클래시스'], ['클래시스'], []],
        ['Hugel', ['휴젤'], ['휴젤'], []],
        ['L&C Bio', ['엘앤씨바이오'], ['엘앤씨바이오'], []],
    ],
}
LATIN = re.compile(r'^[A-Za-z]+$')


def named(title, has, no):
    """Does the headline name the company itself?"""
    t = title
    for x in no:
        t = re.sub(re.escape(x), ' ', t, flags=re.I)
    for a in has:
        if LATIN.match(a):   # a short Latin name must stand alone: KT, not SKT or KTX
            if re.search(r'(?<![A-Za-z])' + re.escape(a) + r'(?![A-Za-z&])', t):
                return True
        elif a.lower() in t.lower():
            return True
    return False


def clean(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'</?b>', '', s or ''))).strip()


def site(url):
    h = urllib.parse.urlsplit(url).hostname or ''
    return re.sub(r'^(www|m|news|biz|view)\.', '', h)


class Refused(Exception):
    pass


def search(word, cid, secret):
    q = urllib.parse.urlencode({'query': word, 'display': 100, 'start': 1, 'sort': 'date'})
    last = None
    for url, hid, hkey in ((HUB, 'X-NCP-APIGW-API-KEY-ID', 'X-NCP-APIGW-API-KEY'), (OLD, 'X-Naver-Client-Id', 'X-Naver-Client-Secret')):
        for attempt in range(3):
            try:
                req = urllib.request.Request(f'{url}?{q}', headers={hid: cid, hkey: secret})
                with urllib.request.urlopen(req, timeout=20) as r:
                    return json.loads(r.read().decode('utf-8')).get('items', [])
            except urllib.error.HTTPError as e:
                last = f'HTTP {e.code}'
                if e.code in (401, 403):
                    break            # these keys are not for this address: try the other one
                if e.code == 429:
                    time.sleep(2 + attempt * 3)
                else:
                    time.sleep(1)
            except Exception as e:   # noqa: BLE001 (network hiccup)
                last = type(e).__name__
                time.sleep(1)
    raise Refused(last or 'no answer')


def group(rule, cid, secret):
    name, words, has, no = rule
    seen, rows = set(), []
    for w in words:
        for it in search(w, cid, secret):
            title = clean(it.get('title'))
            link = it.get('originallink') or it.get('link') or ''
            if not title or not link.startswith('http') or not named(title, has, no):
                continue
            key = re.sub(r'\W+', '', title)
            if key in seen:
                continue
            seen.add(key)
            try:
                at = parsedate_to_datetime(it['pubDate']).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%MZ')
            except Exception:   # noqa: BLE001
                continue
            rows.append([at, title, link, site(link)])
        time.sleep(PAUSE)
    rows.sort(key=lambda r: r[0], reverse=True)
    return {'k': name, 'items': rows[:KEEP]}


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else 'out'
    which = os.environ.get('INDUSTRY') or 'all'
    cid, secret = os.environ.get('NAVER_CLIENT_ID', '').strip(), os.environ.get('NAVER_CLIENT_SECRET', '').strip()
    strict = os.environ.get('STRICT') == '1'   # started by the Update button: a failure should show on the site
    if not cid or not secret:
        print('::notice::The Naver keys are not saved yet (API keys on the site). Nothing was read.')
        return 1 if strict else 0
    os.makedirs(out, exist_ok=True)
    ok = bad = 0
    for ind, rules in TERMS.items():
        if which not in ('all', ind):
            continue
        path = os.path.join(out, ind + '.json')
        try:
            with open(path, encoding='utf-8') as f:
                old = {g['k']: g for g in json.load(f).get('groups', [])}
        except Exception:   # noqa: BLE001
            old = {}
        groups = []
        for rule in rules:
            try:
                groups.append(group(rule, cid, secret))
                ok += 1
            except Refused as e:
                bad += 1
                print(f'::warning::{ind} {rule[0]}: Naver did not answer ({e})')
                groups.append(old.get(rule[0]) or {'k': rule[0], 'items': []})   # what the page showed before
        if not any(g['items'] for g in groups):
            continue
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'source': 'Naver', 'groups': groups},
                      f, ensure_ascii=False, separators=(',', ':'))
        print(f'{ind}: ' + ', '.join(f"{g['k']} {len(g['items'])}" for g in groups))
    if not ok:
        print('::warning::Naver refused every search. Check the Naver keys, and that news search is switched on for them.')
        return 1 if strict else 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
