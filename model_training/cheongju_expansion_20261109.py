"""Build an all-Cheongju research table (43111/43112/43113/43114) for the
improvement experiment.  Development research only: no serving change.

* Heungdeok (43113): reviewed table data/processed/trades_expanded_20261031.csv plus
  the existing per-complex coordinates/spatial features in runtime/spatial/.
* Other districts: raw API CSVs from .work/cheongju_trades/<code>/ (collected by
  scripts/collect_cheongju_trades.py), cleaned the same way (cancelled rows dropped,
  fully identical raw rows flagged).
* Coordinates for new complexes come from the Chungbuk navigation building member
  (road-address main entrance, EPSG:5179 -> WGS84); school / bus features reuse the
  same snapshot files and straight-line definitions as the Heungdeok study.

Coordinates and per-row features are written only to the owner-only private folder.
"""
import io
import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Geod, Transformer

from build_spatial_features import FEATURES, bus_points, metrics, school_points
from prepare_location_data import normalize_address

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = Path.home() / '.local/share/EconMetrics/private'
SPATIAL_SRC = PRIVATE / 'spatial-20261106'
OUT = PRIVATE / 'cheongju-20261109'
ARCHIVE = ROOT / 'runtime/sources/navigation_202609_full.7z'
NEW = ['43111', '43112', '43114']
COLS = ['area', 'floor', 'built_year', 'price_manwon', 'contract_date', 'sggCd', 'umdCd', 'aptSeq',
        'cdealType', 'source_month', 'source_csv_row', 'identical_raw_row_flag']


def clean_raw(code):
    raw = pd.read_csv(ROOT / f'.work/cheongju_trades/{code}/apt_trade_heungdeok_raw.csv', dtype=str,
                      keep_default_na=False, encoding='utf-8-sig')
    ident = [c for c in raw if c not in ('collected_at',)]
    raw['identical_raw_row_flag'] = raw.duplicated(ident, keep=False).astype(int)
    raw['source_csv_row'] = code + '-' + (raw.index + 2).astype(str)
    out = pd.DataFrame({
        'area': pd.to_numeric(raw.excluUseAr), 'floor': pd.to_numeric(raw.floor, errors='coerce'),
        'built_year': pd.to_numeric(raw.buildYear, errors='coerce'),
        'price_manwon': pd.to_numeric(raw.dealAmount.str.replace(',', '')),
        'contract_date': pd.to_datetime(dict(year=raw.dealYear.astype(int), month=raw.dealMonth.astype(int),
                                             day=raw.dealDay.astype(int))).dt.strftime('%Y-%m-%d'),
        'sggCd': raw.sggCd, 'umdCd': raw.umdCd, 'aptSeq': raw.aptSeq,
        'cdealType': raw.cdealType.replace('', np.nan), 'source_month': raw.source_month,
        'source_csv_row': raw.source_csv_row, 'identical_raw_row_flag': raw.identical_raw_row_flag})
    addr = raw[['roadNmSggCd', 'roadNmCd', 'roadNmbCd', 'roadNmBonbun', 'roadNmBubun', 'aptSeq']]
    return out, addr


def addresses(addr):
    keys = {}
    for r in addr.drop_duplicates().itertuples(index=False):
        try:
            key = normalize_address(f'{r.roadNmSggCd}{r.roadNmCd}', r.roadNmbCd or '0', r.roadNmBonbun, r.roadNmBubun or '0')
        except ValueError:
            continue
        keys.setdefault(r.aptSeq, set()).add(key)
    return keys


def entrances(wanted):
    roads = {k[0] for k in wanted}
    found = {}
    proc = subprocess.Popen(['/usr/bin/bsdtar', '-xOf', str(ARCHIVE), 'match_build_chungbuk.txt'],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for line in io.TextIOWrapper(proc.stdout, encoding='cp949', newline=''):
        f = line.rstrip('\r\n').split('|')
        if len(f) != 33 or f[4].strip() not in roads or f[32].strip() == '63':
            continue
        try:
            key = normalize_address(f[4], f[6], f[7], f[8])
            x, y = float(f[25]), float(f[26])
        except ValueError:
            continue
        if key in wanted and x and y:
            found.setdefault(key, []).append((x, y))
    if proc.wait() != 0:
        raise RuntimeError('navigation archive read failed')
    return {k: tuple(np.mean(v, axis=0)) for k, v in found.items()}


def complex_points(keys, points):
    tr = Transformer.from_crs('EPSG:5179', 'EPSG:4326', always_xy=True)
    geod = Geod(ellps='WGS84')
    out = {}
    for apt, ks in keys.items():
        pts = [tr.transform(*points[k]) for k in ks if k in points]
        if not pts:
            continue
        lon, lat = np.mean(pts, axis=0)
        spread = max(geod.inv(lon, lat, p[0], p[1])[2] for p in pts)
        if spread <= 400:  # several entrances of one complex; reject ambiguous mappings
            out[apt] = (float(lon), float(lat))
    return out


def spatial_values(points):
    schools = pd.read_csv(SPATIAL_SRC / 'schools.csv', dtype=str, keep_default_na=False,
                          encoding='cp949').to_dict('records')
    school, _ = school_points(schools, pd.Timestamp('2026-11-06').date())
    stops = bus_points(json.loads((SPATIAL_SRC / 'bus/combined_stops.json').read_text()))
    geod = Geod(ellps='WGS84')
    rows = {}
    for apt, p in points.items():
        v = {'longitude': p[0], 'latitude': p[1]}
        for kind, pts in school.items():
            v.update({f'loc_{kind}_{k}': val for k, val in metrics(p, pts, geod).items()})
        v.update({f'loc_bus_{k}': val for k, val in metrics(p, stops, geod).items()})
        rows[apt] = v
    return pd.DataFrame.from_dict(rows, orient='index')


def main():
    OUT.mkdir(mode=0o700, parents=True, exist_ok=True)
    hd = pd.read_csv(ROOT / 'data/processed/trades_expanded_20261031.csv', dtype={'umdCd': str, 'sggCd': str})
    hd['source_csv_row'] = '43113-' + hd.source_csv_row.astype(str)
    frames, addr = [hd[COLS]], []
    for code in NEW:
        t, a = clean_raw(code)
        frames.append(t[COLS]); addr.append(a)
    trades = pd.concat(frames, ignore_index=True)
    keys = addresses(pd.concat(addr))
    pts = complex_points(keys, entrances(set().union(*keys.values())))
    new_spatial = spatial_values(pts)
    s = pd.read_csv(ROOT / 'runtime/spatial/trades_with_spatial_features.csv', low_memory=False)
    hd_spatial = (s.dropna(subset=['longitude']).groupby('aptSeq')[['longitude', 'latitude', *FEATURES]].first())
    spatial = pd.concat([hd_spatial, new_spatial])
    spatial.index.name = 'aptSeq'
    trades.to_csv(OUT / 'trades_cheongju.csv', index=False)
    spatial.to_csv(OUT / 'complex_spatial.csv')
    for p in (OUT / 'trades_cheongju.csv', OUT / 'complex_spatial.csv'):
        os.chmod(p, 0o600)
    summary = {
        'trades_by_district': trades.groupby('sggCd').size().to_dict(),
        'complexes_by_district': trades.groupby('sggCd').aptSeq.nunique().to_dict(),
        'new_complexes_with_address': len(keys), 'new_complexes_located': len(pts),
        'heungdeok_complexes_located': len(hd_spatial),
        'date_range': [trades.contract_date.min(), trades.contract_date.max()]}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    (OUT / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
