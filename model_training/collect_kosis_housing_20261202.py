"""KOSIS OpenAPI helper for housing supply/unsold statistics (up/down model research).

Asks for the KOSIS key once (hidden input, or KOSIS_API_KEY). The key is never written to disk.
  search  : list statistic tables matching keywords -> .work/kosis/search_<word>.json
  meta    : item / classification lists of one table -> .work/kosis/meta_<tblId>.json
  fetch   : monthly data of one table (all items, all regions) -> .work/kosis/data_<tblId>.json
  auto    : meta + fetch for the research tables (TABLES) with one key entry
"""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '.work/kosis'
BASE = 'https://kosis.kr/openapi'
# 2026-12-02 search: 시군구 unsold, permits (monthly cumulative), starts, completions — all MOLIT (116)
TABLES = [('116', 'DT_MLTM_2082', '200601'), ('116', 'DT_MLTM_1946', '200701'),
          ('116', 'DT_MLTM_5386', '201101'), ('116', 'DT_MLTM_5372', '201001')]


def call(path, key, **params):
    response = requests.get(f'{BASE}/{path}', params={'apiKey': key, 'format': 'json', 'jsonVD': 'Y', **params},
                            timeout=60)
    text = response.text.replace(key, '[REDACTED]')
    if response.status_code != 200:
        raise RuntimeError(f'HTTP {response.status_code}: {text[:300]}')
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise RuntimeError(f'Not JSON: {text[:300]}') from None
    if isinstance(data, dict) and data.get('err'):
        raise RuntimeError(f"KOSIS error {data.get('err')}: {data.get('errMsg')}")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('search'); s.add_argument('words', nargs='*', default=['미분양', '주택건설 착공', '주택건설 인허가', '준공'])
    m = sub.add_parser('meta'); m.add_argument('org'); m.add_argument('tbl')
    f = sub.add_parser('fetch'); f.add_argument('org'); f.add_argument('tbl')
    f.add_argument('--start', default='200601'); f.add_argument('--end', default='202610')
    f.add_argument('--objs', type=int, default=2, help='number of classification levels (objL1..)')
    sub.add_parser('auto')
    args = parser.parse_args()
    key = os.environ.get('KOSIS_API_KEY') or getpass.getpass('KOSIS API key (hidden): ').strip()
    if not key:
        sys.exit('No key entered.')
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        if args.cmd == 'search':
            for word in args.words:
                data = call('statisticsSearch.do', key, method='getList', searchNm=word,
                            startCount=1, resultCount=40, sort='RANK')
                (OUT / f'search_{word}.json').write_text(json.dumps(data, ensure_ascii=False, indent=1))
                print(f'== {word}: {len(data)} tables')
                for t in data:
                    print(f"  {t.get('ORG_ID')} {t.get('TBL_ID')} | {t.get('TBL_NM')} | "
                          f"{t.get('STRT_PRD_DE', '')}~{t.get('END_PRD_DE', '')} | {t.get('PRD_SE', '')}")
        elif args.cmd == 'meta':
            out = {}
            for kind in ('TBL', 'ITM', 'PRD'):
                try:
                    out[kind] = call('statisticsData.do', key, method='getMeta', type=kind, orgId=args.org, tblId=args.tbl)
                except RuntimeError as error:
                    out[kind] = str(error)
            (OUT / f'meta_{args.tbl}.json').write_text(json.dumps(out, ensure_ascii=False, indent=1))
            print(json.dumps(out, ensure_ascii=False)[:3000])
        elif args.cmd == 'auto':
            for org, tbl, start in TABLES:
                try:
                    itm = call('statisticsData.do', key, method='getMeta', type='ITM', orgId=org, tblId=tbl)
                except RuntimeError as error:
                    print(f'{tbl}: meta failed {error}', flush=True)
                    continue
                (OUT / f'meta_{tbl}.json').write_text(json.dumps(itm, ensure_ascii=False, indent=1))
                levels = sorted({r.get('OBJ_ID') for r in itm if r.get('OBJ_ID') not in (None, 'ITEM')})
                names = {r.get('OBJ_ID'): r.get('OBJ_NM') for r in itm}
                print(f'{tbl}: levels {[(lv, names[lv]) for lv in levels]}', flush=True)
                fetch(org, tbl, start, '202610', len(levels), key)
        else:
            fetch(args.org, args.tbl, args.start, args.end, args.objs, key)
    except (RuntimeError, requests.RequestException) as error:
        sys.exit(str(error).replace(key, '[REDACTED]'))


def fetch(org, tbl, start_month, end_month, nobj, key):
    if True:
            objs = {f'objL{i}': 'ALL' for i in range(1, nobj + 1)}
            rows, start = [], int(start_month[:4])
            # KOSIS caps cells per call; fetch half-years
            for year in range(start, int(end_month[:4]) + 1):
                for a, b in (('01', '06'), ('07', '12')):
                    s_, e_ = max(f'{year}{a}', start_month), min(f'{year}{b}', end_month)
                    if s_ > e_:
                        continue
                    try:
                        data = call('Param/statisticsParameterData.do', key, method='getList', orgId=org,
                                    tblId=tbl, itmId='ALL', prdSe='M', startPrdDe=s_, endPrdDe=e_, **objs)
                    except RuntimeError as error:
                        print(f'  {tbl} {s_}-{e_}: {error}', flush=True)
                        continue
                    rows.extend(data)
                    print(f'  {tbl} {s_}-{e_}: {len(data)} rows', flush=True)
            (OUT / f'data_{tbl}.json').write_text(json.dumps(rows, ensure_ascii=False))
            print(f'Saved {len(rows)} rows -> {OUT / f"data_{tbl}.json"}', flush=True)


if __name__ == '__main__':
    main()
