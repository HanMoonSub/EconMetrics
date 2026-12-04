"""1-year / 3-year reference price ranges for the predict page, with an honest backtest.

Inputs
  - .work/history_trades/<sggCd>/<year>/apt_trade_heungdeok_raw.csv : MOLIT trades 2006-01..2023-12
    (collected with collect_trade_data.collect, one folder per district-year; git-ignored)
  - runtime/data/trades_cheongju.csv : 2024-01..data end (the service trades)
Output
  - backend/long_horizon_ranges_20261202.json : ranges for today's service + backtest coverage
  - .work/long_horizon_ranges_20261202/ : backtest details

Method (chosen 2026-12-02 after comparing three variants; see docs/LONG_HORIZON_RANGES.md)
  Index: log(price/㎡) = (complex × rounded-area group) effect + month effect, re-estimated at every
  origin from trades known then (months <= T-2: 30-day reporting lag, conservative).
  Base: group's last-12-month median ㎡ price brought to the index level at T-2 ("flat" forecast).
  Range for horizon h: quantiles of m + u where
    m = every past (h+2)-month index change, mirrored (+m and -m: a fall is as likely as a rise)
    u = past flat errors with their own window's index move removed (complex-level drift)
  Backtest: every monthly origin with >= 2 years of history and >= 2,000 realized past errors.
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / '.work/history_trades'
SERVICE_TRADES = ROOT / 'runtime/data/trades_cheongju.csv'
OUTPUT = ROOT / 'backend/long_horizon_ranges_20261202.json'
WORK = ROOT / '.work/long_horizon_ranges_20261202'
VERSION = 'long-horizon-ranges-20261202-v1'
BULK = 30            # >= this many trades in one complex-month: bulk sale (rental conversion), dropped
LAG = 2              # origin at the start of month T knows trades contracted in months <= T-2
QUANTILES = {12: (0.05, 0.95), 36: (0.10, 0.90)}
U_SAMPLE = 4000
SEED = 0


def ym_label(m):
    return f'{m // 12}-{m % 12 + 1:02d}'


def load():
    frames = []
    for f in sorted(HISTORY.glob('*/*/apt_trade_heungdeok_raw.csv')):
        d = pd.read_csv(f, dtype=str)
        d = d[d['cdealType'].fillna('').str.strip() == '']
        frames.append(pd.DataFrame({
            'aptSeq': d['aptSeq'], 'area': d['excluUseAr'].astype(float),
            'price': d['dealAmount'].str.replace(',', '').astype(float),
            'ym': d['dealYear'].astype(int) * 12 + d['dealMonth'].astype(int) - 1}))
    if not frames:
        raise SystemExit(f'No history trades under {HISTORY}')
    hist = pd.concat(frames, ignore_index=True)
    r = pd.read_csv(SERVICE_TRADES, dtype=str)
    r = r[r['cdealType'].fillna('').str.strip() == '']
    dt = pd.to_datetime(r['contract_date'])
    cur = pd.DataFrame({'aptSeq': r['aptSeq'], 'area': r['area'].astype(float),
                        'price': r['price_manwon'].astype(float), 'ym': dt.dt.year * 12 + dt.dt.month - 1})
    df = pd.concat([hist[hist['ym'] < cur['ym'].min()], cur], ignore_index=True).dropna()
    df = df[(df['area'] > 10) & (df['price'] > 0)]
    before = len(df)
    df = df[df.groupby(['aptSeq', 'ym'])['price'].transform('size') < BULK].copy()
    df['grp'] = df['aptSeq'] + '|' + df['area'].round().astype(int).astype(str)
    df['y'] = np.log(df['price'] / df['area'])
    return df.reset_index(drop=True), before - len(df)


def fe_index(sub, first, last):
    """Month effects of log(price/㎡) with group effects, alternating projections (0 at `first`)."""
    months = np.arange(first, last + 1)
    g = pd.factorize(sub['grp'])[0]
    t = sub['ym'].to_numpy() - first
    y = sub['y'].to_numpy()
    b = np.zeros(len(months))
    gc, tc = np.bincount(g), np.bincount(t, minlength=len(months))
    for _ in range(60):
        a = np.bincount(g, y - b[t]) / gc
        b = np.bincount(t, y - a[g], minlength=len(months)) / np.maximum(tc, 1)
    b[tc == 0] = np.nan
    s = pd.Series(b, index=months).ffill()
    return (s - s.iloc[0]).to_numpy()


def flat_base(df, first, info_end):
    info = df[df['ym'] <= info_end]
    iv = fe_index(info, first, info_end)
    recent = info[info['ym'] >= info_end - 11]
    adj = recent['y'] + iv[-1] - iv[recent['ym'].to_numpy() - first]
    return iv, adj.groupby(recent['grp']).median(), adj.groupby(recent['aptSeq']).median()


def range_quantiles(iv, past, first, h, rng):
    steps = h + LAG
    m = iv[steps:] - iv[:-steps]
    m = np.concatenate([m, -m])
    u = past['e'].to_numpy() - (iv[past['tgt'].to_numpy() - first] - iv[past['origin'].to_numpy() - LAG - first])
    u = rng.choice(u, size=min(len(u), U_SAMPLE), replace=False)
    lo_q, hi_q = QUANTILES[h]
    return np.quantile((m[:, None] + u[None, :]).ravel(), [lo_q, 0.5, hi_q]), len(m) // 2


def main():
    df, dropped = load()
    first, last = int(df['ym'].min()), int(df['ym'].max())
    by_month = dict(tuple(df.groupby('ym')))
    rng = np.random.default_rng(SEED)

    # 1) flat errors at every origin (needed as the realized-error pool)
    errors, indexes = [], {}
    for T in range(first + 24, last + LAG + 1):
        info_end = T - LAG
        iv, bg, bc = flat_base(df, first, info_end)
        indexes[T] = iv
        for h in QUANTILES:
            tgt = by_month.get(T + h)
            if tgt is None:
                continue
            b = tgt['grp'].map(bg).fillna(tgt['aptSeq'].map(bc))
            ok = b.notna()
            pred = np.exp(b[ok]) * tgt.loc[ok, 'area']
            errors.append(pd.DataFrame({'origin': T, 'h': h, 'tgt': T + h,
                                        'e': np.log(tgt.loc[ok, 'price'] / pred).to_numpy()}))
    err = pd.concat(errors, ignore_index=True)

    # 2) backtest the ranges, 3) today's ranges from everything known at the data end
    rows, horizons = [], []
    now = last + LAG
    for h in QUANTILES:
        eh = err[err['h'] == h]
        for T, cur in eh.groupby('origin'):
            past = eh[eh['tgt'] <= T - LAG]
            if len(past) < 2000:
                continue
            (lo, mid, hi), _ = range_quantiles(indexes[T], past, first, h, rng)
            # median point = flat × exp(mid); its error vs. the actual price
            ape = np.abs(np.expm1(mid - cur['e']))
            rows.append({'h': h, 'origin': T, 'n': len(cur),
                         'hit': int(((cur['e'] >= lo) & (cur['e'] <= hi)).sum()),
                         'ape_sum': float(ape.sum()), 'w10': int((ape <= .10).sum()),
                         'lo': float(np.expm1(lo)), 'hi': float(np.expm1(hi))})
        bt = pd.DataFrame([r for r in rows if r['h'] == h])
        bt['year'] = bt['origin'] // 12
        yearly = bt.groupby('year').apply(lambda g: g['hit'].sum() / g['n'].sum(), include_groups=False)
        (lo, mid, hi), windows = range_quantiles(indexes[now], eh[eh['tgt'] <= last], first, h, rng)
        horizons.append({
            'horizon_months': h, 'quantiles': list(QUANTILES[h]),
            'log_low': round(float(lo), 5), 'log_mid': round(float(mid), 5), 'log_high': round(float(hi), 5),
            'backtest': {'coverage': round(float(bt['hit'].sum() / bt['n'].sum()), 3),
                         'worst_year_coverage': round(float(yearly.min()), 3),
                         'worst_year': int(yearly.idxmin()),
                         'calm_years_coverage': round(float(yearly[yearly >= .8].mean()), 3),
                         'origins': int(len(bt)), 'trades': int(bt['n'].sum()),
                         'first_origin': ym_label(int(bt['origin'].min())),
                         'last_origin': ym_label(int(bt['origin'].max()))},
            # The dot on the chart is the range median; its own backtest error (same origins as coverage).
            'point_backtest': {'mape': round(float(bt['ape_sum'].sum() / bt['n'].sum()), 4),
                               'within10': round(float(bt['w10'].sum() / bt['n'].sum()), 3),
                               'flat_mape': round(float(np.abs(np.expm1(-eh['e'])).mean()), 4)},
            'market_windows': int(windows)})
        WORK.mkdir(parents=True, exist_ok=True)
        bt.to_csv(WORK / f'backtest_h{h}.csv', index=False)
        yearly.rename('coverage').round(3).to_csv(WORK / f'coverage_by_year_h{h}.csv')

    digest = hashlib.sha256(SERVICE_TRADES.read_bytes()).hexdigest()
    out = {'version': VERSION,
           'built_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='seconds'),
           'applies_to': 'ensemble predicted_price (오늘 기준 예상가)',
           'data': {'first_month': ym_label(first), 'last_month': ym_label(last), 'trades': int(len(df)),
                    'bulk_trades_dropped': int(dropped), 'service_trades_sha256': digest},
           'horizons': horizons,
           'caveat': '과거 시세 변동을 바탕으로 한 참고 범위. 급등락기에는 실제 가격이 범위를 크게 벗어났음.'}
    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
