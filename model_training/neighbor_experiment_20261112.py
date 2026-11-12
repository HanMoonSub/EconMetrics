"""Development experiment (2026-11-12): nearby-complex comparable sales features.

Motivation: Kim, Choi & Yi (2020, Sustainability 12(14):5679) automate the comparable-sales method
for Korean apartments with nearby similar transactions; Choi & Yi (2021) use the unit's own past
transactions time-adjusted (we already have this as the type anchor). Our candidate only looks at
the own complex and a dong median, so complexes with thin history are excluded.

Same rules as improvement_experiment_20261109.py: every reference trade is >= 30 days older than the
query, time adjustment uses the deterministic monthly index, folds 2025-07..2026-06 train on trades
ending 30 days before the fold month. Reads no September/October targets for selection.
"""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

os.environ.setdefault('EXP_DATA', 'cheongju')
import improvement_experiment_20261109 as ex  # noqa: E402

ROOT = ex.ROOT
WORK = ROOT / '.work/neighbor_experiment_20261112'
CACHE = WORK / 'neighbor_features.pkl'
DAY = np.timedelta64(1, 'D')
RADIUS_KM = 1.0
SIMILAR_RADIUS_KM = 2.0
SIMILAR_YEARS = 5
NBF = ['nb_n', 'nb_adj_med', 'nbs_n', 'nbs_adj_med', 'nbt_n', 'nbt_adj_med', 'own_vs_nb']


def haversine(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = map(np.radians, (lon1, lat1, lon2, lat2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def neighbor_lists(t):
    geo = t.drop_duplicates('aptSeq').set_index('aptSeq')[['longitude', 'latitude', 'built_year']].dropna()
    ids = geo.index.to_numpy()
    lon, lat, year = geo.longitude.to_numpy(), geo.latitude.to_numpy(), geo.built_year.to_numpy()
    near, similar = {}, {}
    for i, a in enumerate(ids):
        d = haversine(lon[i], lat[i], lon, lat)
        others = np.arange(len(ids)) != i
        near[a] = set(ids[others & (d <= RADIUS_KM)])
        similar[a] = set(ids[others & (d <= SIMILAR_RADIUS_KM) & (np.abs(year - year[i]) <= SIMILAR_YEARS)])
    return near, similar


def neighbor_features(t):
    """As-of nearby comparables for every trade row of t (index aligned with t)."""
    near, similar = neighbor_lists(t)
    by = {a: (g.date.to_numpy(), g.ppsm.to_numpy(), g.month.astype(str).to_numpy(), g.area.to_numpy())
          for a, g in t.groupby('aptSeq')}
    cache = {}
    out = np.full((len(t), 6), np.nan)
    for i, r in enumerate(t.itertuples()):
        cutoff = np.datetime64(r.date - ex.GAP * DAY)
        start = np.datetime64(r.date - ex.LOOK * DAY)
        cm = (r.date - ex.GAP * DAY - DAY).to_period('M')
        if cm not in cache:
            known = t[t.date < cm.start_time + DAY]
            if known.empty:
                idx = pd.Series([0.0], index=pd.PeriodIndex([cm], freq='M'))
            else:
                idx = ex.month_index(known, pd.period_range(known.month.min(), cm, freq='M'))
            cache[cm] = ({str(k): v for k, v in idx.items()}, float(idx.iloc[-1]))
        level, last = cache[cm]
        s_ids = similar.get(r.aptSeq, set())
        parts = []
        for a in near.get(r.aptSeq, set()) | s_ids:
            dt, pp, mo, ar = by[a]
            m = (dt < cutoff) & (dt >= start)
            if m.any():
                adj = pp[m] * np.exp(last - np.array([level.get(x, last) for x in mo[m]]))
                parts.append((a in near.get(r.aptSeq, ()), a in s_ids, adj, ar[m]))
        if not parts:
            continue
        for j, keep in enumerate((lambda p: p[0], lambda p: p[1], lambda p: p[1])):
            vals = [p[2] if j < 2 else p[2][np.abs(p[3] - r.area) <= 10] for p in parts if keep(p)]
            v = np.concatenate(vals) if vals else np.array([])
            out[i, 2 * j] = len(v)
            out[i, 2 * j + 1] = np.median(v) if len(v) >= 3 else np.nan
    f = pd.DataFrame(out, index=t.index, columns=NBF[:-1])
    return f


def load_data():
    t = ex.load()
    f = pd.read_pickle(ROOT / '.work/improvement_experiment_20261109/features_cheongju_v2.pkl')
    if CACHE.exists():
        nb = pd.read_pickle(CACHE)
    else:
        WORK.mkdir(parents=True, exist_ok=True)
        nb = neighbor_features(t)
        nb.to_pickle(CACHE)
    d = pd.concat([t, f.drop(columns=[c for c in f if c in t]), nb], axis=1)
    for c in ['floor', 'area', 'age', 'rel_floor', 'dong', 'sgg']:
        d[c] = f[c]
    d['own_vs_nb'] = d.c_adj_med / d.nbs_adj_med
    # neighbor anchor for thin-history complexes: similar-type, else similar, else near
    d['anchor_nb'] = d.nbt_adj_med.fillna(d.nbs_adj_med).fillna(d.nb_adj_med)
    return d


def variants():
    from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
    rf = lambda: RandomForestRegressor(n_estimators=300, min_samples_leaf=5, random_state=42, n_jobs=4)
    gb = lambda: HistGradientBoostingRegressor(max_iter=600, learning_rate=0.03, max_leaf_nodes=15,
                                               min_samples_leaf=30, l2_regularization=1.0, random_state=42)
    base, hist, new, geo = ex.BASEF, ex.HISTF, ex.NEWF, ex.GEOF
    return {
        'rf_cur_geo': ('anchor_cur', base + hist + geo, rf, 'ratio'),          # locked component 1
        'gb_new': ('anchor_new', base + hist + new, gb, 'log'),                # locked component 2
        'rf_cur_geo_nb': ('anchor_cur', base + hist + geo + NBF, rf, 'ratio'),
        'gb_new_nb': ('anchor_new', base + hist + new + NBF, gb, 'log'),
        # thin-history model: neighbor anchor, used only where the own anchor is missing
        'gb_nb_cold': ('anchor_nb', base + hist + new + geo + NBF, gb, 'log'),
    }


def fit_predict(train, test, anchor, cols, make, kind):
    tr = train[train[anchor].notna()]
    y = tr.price_manwon / (tr[anchor] * tr.area)
    model = make().fit(tr[cols], np.log(y) if kind == 'log' else y)
    ok = test[anchor].notna()
    p = pd.Series(np.nan, index=test.index)
    if ok.any():
        q = model.predict(test.loc[ok, cols])
        p[ok] = (np.exp(q) if kind == 'log' else q) * test.loc[ok, anchor] * test.loc[ok, 'area']
    return p


def metrics(y, p):
    e = np.abs(p - y) / y
    return {'n': int(len(y)), 'mape': round(float(e.mean()), 5), 'mdape': round(float(e.median()), 5),
            'within5': round(float((e <= .05).mean()), 4), 'within10': round(float((e <= .10).mean()), 4),
            'within20': round(float((e <= .20).mean()), 4), 'mae': round(float((p - y).abs().mean()), 1)}


def main(months):
    d = load_data()
    preds = []
    for m in months:
        start = pd.Period(m, 'M').start_time
        test = d[d.month == pd.Period(m, 'M')]
        train = d[d.date < start - ex.GAP * DAY]
        fr = pd.DataFrame({'y': test.price_manwon, 'month': m, 'sggCd': test.sggCd.astype(str),
                           'warm': test.c_n365.ge(3) & test.anchor_cur.gt(0)}, index=test.index)
        for name, spec in variants().items():
            fr[name] = fit_predict(train, test, *spec)
        preds.append(fr)
        w = fr[fr.warm]
        print(m, {k: round(float(((w[k] - w.y).abs() / w.y).mean()), 4)
                  for k in variants() if k != 'gb_nb_cold'}, flush=True)
    p = pd.concat(preds)
    p['ens_locked'] = p[['rf_cur_geo', 'gb_new']].mean(axis=1)
    p['ens_nb'] = p[['rf_cur_geo_nb', 'gb_new_nb']].mean(axis=1)
    p['ens_mix'] = p[['rf_cur_geo', 'gb_new_nb']].mean(axis=1)
    WORK.mkdir(parents=True, exist_ok=True)
    p.to_csv(WORK / f'predictions_{months[0]}_{months[-1]}.csv')
    warm, cold = p[p.warm], p[~p.warm]
    out = {'warm': {k: metrics(warm.y, warm[k]) for k in
                    ['rf_cur_geo', 'gb_new', 'rf_cur_geo_nb', 'gb_new_nb', 'ens_locked', 'ens_nb', 'ens_mix']}}
    c = cold[cold.gb_nb_cold.notna()]
    out['cold_rows_total'] = int(len(cold))
    out['cold_with_neighbor_anchor'] = metrics(c.y, c.gb_nb_cold) if len(c) else None
    out['warm_by_district'] = {g: {k: metrics(x.y, x[k]) for k in ['ens_locked', 'ens_nb']}
                               for g, x in warm.groupby('sggCd')}
    (WORK / f'metrics_{months[0]}_{months[-1]}.json').write_text(json.dumps(out, indent=2))
    print(json.dumps({k: out[k] for k in ['warm', 'cold_rows_total', 'cold_with_neighbor_anchor']}, indent=2))


if __name__ == '__main__':
    months = sys.argv[1:] or [str(x) for x in pd.period_range('2025-07', '2026-06', freq='M')]
    main(months)
