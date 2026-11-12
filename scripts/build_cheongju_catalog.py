"""Build the all-Cheongju apartment list for the ensemble web (names from public MOLIT trade rows).

43113 keeps the reviewed catalog names; the other districts use the most frequent trade-row name,
dong and build year per aptSeq. Only complexes present in the ensemble's trade table are listed.
Output: data/processed/cheongju_catalog_20261112.json (public fields only, no prices).
"""
import collections
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = Path.home() / '.local/share/EconMetrics/private/cheongju-20261109'
OUT = ROOT / 'data/processed/cheongju_catalog_20261112.json'
DISTRICTS = {'43111': '상당구', '43112': '서원구', '43113': '흥덕구', '43114': '청원구'}


def most_common(values):
    return collections.Counter(values).most_common(1)[0][0]


def main():
    with open(PRIVATE / 'trades_cheongju.csv', encoding='utf-8-sig') as handle:
        rows = list(csv.DictReader(handle))
    years = collections.defaultdict(set)
    for r in rows:
        years[r['aptSeq']].add(int(float(r['built_year'])))
    reviewed = {i['apartment_id']: i for i in
                json.loads((ROOT / 'data/processed/apartment_catalog_reviewed_20261102.json').read_text())['items']}
    raw = collections.defaultdict(list)
    for code in ('43111', '43112', '43114'):
        with open(ROOT / f'.work/cheongju_trades/{code}/apt_trade_heungdeok_raw.csv', encoding='utf-8-sig') as handle:
            for r in csv.DictReader(handle):
                raw[r['aptSeq']].append((r['aptNm'].strip(), r['umdNm'].strip()))
    items = []
    for apt in sorted(years, key=lambda a: (a.split('-')[0], int(a.split('-')[1]))):
        code = apt.split('-')[0]
        if len(years[apt]) != 1:
            continue
        if code == '43113':
            item = reviewed.get(apt)
            if not item or item['selection_status'] != 'selectable':
                continue
            name, dong = item['name'], item['dong_name']
        else:
            if not raw.get(apt):
                continue
            name, dong = most_common(raw[apt])
        items.append({'apartment_id': apt, 'region_code': code, 'district_name': DISTRICTS[code],
                      'name': name, 'dong_name': dong, 'built_year': next(iter(years[apt]))})
    counts = collections.Counter((i['region_code'], i['name']) for i in items)
    for i in items:
        i['display_name'] = f"{i['name']} ({i['dong_name']})" if counts[(i['region_code'], i['name'])] > 1 else i['name']
    OUT.write_text(json.dumps({'catalog_version': 'cheongju-20261112', 'region_codes': list(DISTRICTS),
                               'source': 'MOLIT apartment trade rows 2024-01..2026-09; 43113 reviewed catalog',
                               'items': items}, ensure_ascii=False, indent=1) + '\n')
    print(len(items), collections.Counter(i['region_code'] for i in items))


if __name__ == '__main__':
    main()
