"""Collect 2006-01..2026-09 apartment trades for comparison regions (up/down model research).

Asks for the data.go.kr key once (hidden input, or MOLIT_SERVICE_KEY).
  --probe : one request per candidate code (2015-07), prints count and a sample place name
  default : collect every region-year with collect_trade_data.collect, 6 at a time;
            finished region-years are skipped, so re-running resumes.
Output: .work/region_trades/<code>/<year>/ (git-ignored).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import getpass
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'model_training'))
from collect_trade_data import URL, collect  # noqa: E402

OUT = ROOT / '.work/region_trades'
REGIONS = {
    '30110': '대전 동구', '30140': '대전 중구', '30170': '대전 서구', '30200': '대전 유성구', '30230': '대전 대덕구',
    '31110': '울산 중구', '31140': '울산 남구', '31170': '울산 동구', '31200': '울산 북구', '31710': '울산 울주군',
    '44131': '천안 동남구', '44133': '천안 서북구', '44200': '아산', '52111': '전주 완산구', '52113': '전주 덕진구',
    '47111': '포항 남구', '47113': '포항 북구', '47190': '구미', '48250': '김해', '36110': '세종',
    '51110': '춘천', '51130': '원주',
}
# 2026-12-02 probe: 광주(29xxx) returned 0 rows for 2015-07 and is left out; 강원 old 42xxx and
# 전북 old 45xxx codes return 0 (the API files history under the current 51xxx/52xxx codes).
YEARS = range(2006, 2027)


def probe(key):
    session = requests.Session()
    for code, name in REGIONS.items():
        params = {'serviceKey': key, 'LAWD_CD': code, 'DEAL_YMD': '201507', 'pageNo': 1, 'numOfRows': 3}
        try:
            root = ET.fromstring(session.get(URL, params=params, timeout=30).content)
            total = root.findtext('.//totalCount')
            sample = [i.findtext('umdNm') for i in root.findall('.//items/item')]
            agent = [i.findtext('estateAgentSggNm') for i in root.findall('.//items/item')]
            print(f'{code} {name}: {total} rows, 동 {sample}, 중개 {agent}', flush=True)
        except Exception as error:  # noqa: BLE001 - probe only reports
            print(f'{code} {name}: ERROR {type(error).__name__}', flush=True)


def job(code, year, key):
    out = OUT / code / str(year)
    if (out / 'apt_trade_heungdeok_raw.csv').exists():
        return code, year, 'skip'
    end = f'{year}09' if year == 2026 else f'{year}12'
    try:
        collect(f'{year}01', end, out, region=code, key=key)
        return code, year, 'ok'
    except (ValueError, RuntimeError) as error:
        return code, year, f'FAILED {error}'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--codes', help='comma-separated subset of region codes')
    parser.add_argument('--workers', type=int, default=6)
    args = parser.parse_args()
    key = os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('data.go.kr API key (hidden): ').strip()
    if not key:
        sys.exit('No key entered.')
    key = requests.utils.unquote(key)
    if args.probe:
        probe(key)
        return
    codes = args.codes.split(',') if args.codes else list(REGIONS)
    jobs = [(c, y) for y in YEARS for c in codes]
    failed = []
    with ThreadPoolExecutor(args.workers) as pool:
        futures = [pool.submit(job, c, y, key) for c, y in jobs]
        for n, f in enumerate(as_completed(futures), 1):
            code, year, status = f.result()
            print(f'[{n}/{len(jobs)}] {code} {REGIONS[code]} {year}: {status}', flush=True)
            if status.startswith('FAILED'):
                failed.append(f'{code}/{year}')
                if 'access denied' in status.lower():
                    print('API access denied: stopping new jobs (re-run later to resume).', flush=True)
                    pool.shutdown(cancel_futures=True)
                    break
    print('DONE' if not failed else f'DONE WITH FAILURES: {failed}')


if __name__ == '__main__':
    main()
