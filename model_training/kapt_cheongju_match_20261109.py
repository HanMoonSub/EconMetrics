"""Match the new K-apt snapshots (43111/43112/43114) to trade complexes (aptSeq).

Research-only. Uses the same address keys as match_kapt_complexes.py (road name +
building number, or legal-dong code + lot number) and keeps a match only when the
complex maps to exactly one K-apt code and that code to exactly one complex.
Heungdeok keeps its previously reviewed K-apt mapping. Output goes to the private folder.
"""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from match_kapt_complexes import basis_parcel, integer_text, number_key, road_key

ROOT = Path(__file__).resolve().parents[1]
OUT = Path.home() / '.local/share/EconMetrics/private/cheongju-20261109'
NEW = ['43111', '43112', '43114']


def basis_items(code):
    folder = next((ROOT / f'.work/cheongju_kapt/{code}/data/external').glob('kapt_*/basis'))
    for path in folder.glob('*.json'):
        yield json.loads(path.read_text())['response']['body']['item']


def positive(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return np.nan
    return v if v > 0 else np.nan


def main():
    rows, keys = [], defaultdict(set)
    for code in NEW:
        raw = pd.read_csv(ROOT / f'.work/cheongju_trades/{code}/apt_trade_heungdeok_raw.csv', dtype=str,
                          keep_default_na=False, encoding='utf-8-sig')
        for r in raw[['aptSeq', 'roadNm', 'roadNmBonbun', 'roadNmBubun', 'sggCd', 'umdCd', 'jibun']].drop_duplicates().itertuples(index=False):
            main, sub = integer_text(r.roadNmBonbun), integer_text(r.roadNmBubun)
            if r.roadNm and main and main != '0':
                keys[r.aptSeq].add(('road', r.roadNm.strip(), main + ('-' + sub if sub and sub != '0' else '')))
            lot = number_key(r.jibun)
            if lot:
                keys[r.aptSeq].add(('lot', f'{r.sggCd}{r.umdCd}', lot))
        for item in basis_items(code):
            item_keys = set()
            rk = road_key(item.get('doroJuso'))
            if rk:
                item_keys.add(('road', rk[0], rk[1]))
            parcel = basis_parcel(item)
            if parcel and not parcel[1]:
                item_keys.add(('lot', parcel[0], parcel[2]))
            rows.append((item, item_keys))
    index = defaultdict(set)
    for item, ks in rows:
        for k in ks:
            index[k].add(item['kaptCode'])
    items = {item['kaptCode']: item for item, _ in rows}
    proposed = {}
    for apt, ks in keys.items():
        codes = set().union(*(index.get(k, set()) for k in ks))
        if len(codes) == 1:
            proposed[apt] = codes.pop()
    counts = pd.Series(proposed.values()).value_counts()
    matched = {a: c for a, c in proposed.items() if counts[c] == 1}
    table = pd.DataFrame([{
        'aptSeq': a, 'kaptCode': c,
        'kapt_households': positive(items[c].get('kaptdaCnt')),
        'kapt_buildings': positive(items[c].get('kaptDongCnt')),
        'kapt_top_floor': positive(items[c].get('kaptTopFloor')),
    } for a, c in matched.items()])
    table.to_csv(OUT / 'complex_kapt_new.csv', index=False)
    (OUT / 'complex_kapt_new.csv').chmod(0o600)
    summary = {'kapt_items': len(items), 'trade_complexes': len(keys), 'unique_proposals': len(proposed),
               'matched_one_to_one': len(matched),
               'with_households': int(table.kapt_households.notna().sum()),
               'with_top_floor': int(table.kapt_top_floor.notna().sum())}
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
