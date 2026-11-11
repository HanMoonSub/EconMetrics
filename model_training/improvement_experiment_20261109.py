"""Development experiment: can better anchors / features / learners beat the current
residual-ratio RF?  Rolling monthly folds, as-of features only (references must be at
least 30 days older than the query), training ends 30 days before each fold month.

Reads only data/processed/trades_expanded_20261031.csv (<= 2026-09) and the static
per-complex columns of runtime/spatial/trades_with_spatial_features.csv.  It never
reads October/future targets, never writes models, and never touches serving files.
Results are aggregate metrics printed / written under .work/.
"""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.sparse.linalg import lsqr
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor

ROOT = Path(__file__).resolve().parents[1]
DAY = np.timedelta64(1, 'D')
GAP = 30          # minimum age of a reference trade (days)
LOOK = 365        # current model lookback
LONG = 730        # long lookback used with time adjustment
SPATIAL = ['loc_elem_nearest_straight_m', 'loc_elem_count_500m', 'loc_elem_count_1000m',
           'loc_middle_nearest_straight_m', 'loc_middle_count_500m', 'loc_middle_count_1000m',
           'loc_high_nearest_straight_m', 'loc_high_count_500m', 'loc_high_count_1000m',
           'loc_bus_nearest_straight_m', 'loc_bus_count_500m', 'loc_bus_count_1000m']
STATIC = ['kapt_households', 'kapt_top_floor', 'kapt_buildings', 'longitude', 'latitude']


DATA = os.environ.get('EXP_DATA', 'heungdeok')
PRIVATE = Path.home() / '.local/share/EconMetrics/private/cheongju-20261109'


def load():
    if DATA == 'cheongju':
        t = pd.read_csv(PRIVATE / 'trades_cheongju.csv', dtype={'umdCd': str, 'sggCd': str})
    else:
        t = pd.read_csv(ROOT / 'data/processed/trades_expanded_20261031.csv', dtype={'umdCd': str, 'sggCd': str})
    t = t[t.cdealType.isna() & t.identical_raw_row_flag.eq(0)].copy()
    t['date'] = pd.to_datetime(t.contract_date)
    t = t.sort_values('date').reset_index(drop=True)
    t['ppsm'] = t.price_manwon / t.area
    t['month'] = t.date.dt.to_period('M')
    s = pd.read_csv(ROOT / 'runtime/spatial/trades_with_spatial_features.csv', low_memory=False)
    s = s[s.sggCd.eq(43113)]
    stat = (s.groupby('aptSeq')[SPATIAL + STATIC]
            .agg(lambda v: v.dropna().iloc[0] if v.notna().any() and v.dropna().nunique() == 1 else np.nan))
    if DATA == 'cheongju':  # same location source for every district; KAPT only exists for 43113
        geo = pd.read_csv(PRIVATE / 'complex_spatial.csv', index_col='aptSeq')[SPATIAL + ['longitude', 'latitude']]
        stat = stat[['kapt_households', 'kapt_top_floor', 'kapt_buildings']].join(geo, how='outer')
        extra = PRIVATE / 'complex_kapt_new.csv'
        if extra.exists():  # newly matched K-apt facts for the other districts
            new = pd.read_csv(extra, index_col='aptSeq')[['kapt_households', 'kapt_top_floor', 'kapt_buildings']]
            stat = stat.combine_first(new)
    t = t.merge(stat, how='left', left_on='aptSeq', right_index=True)
    t['type_key'] = t.aptSeq + '|' + t.area.round(0).astype(int).astype(str)
    return t


def month_index(ref, months):
    """Hedonic monthly log-ppsm index with complex-type fixed effects (as-of: ref only)."""
    if ref.empty:
        return pd.Series(0.0, index=months)
    keys = ref.type_key.astype('category')
    mon = pd.Categorical(ref.month, categories=months)
    n, k, m = len(ref), len(keys.cat.categories), len(months)
    rows = np.r_[np.arange(n), np.arange(n)]
    cols = np.r_[keys.cat.codes.to_numpy().astype(np.int64), k + mon.codes.astype(np.int64)]
    a = sparse.csr_matrix((np.ones(2 * n), (rows, cols)), shape=(n, k + m))
    a = a[:, [c for c in range(k + m) if c != k]]  # first month = 0 baseline
    # light ridge so sparse months stay stable
    lam = 1.0
    reg = sparse.hstack([sparse.csr_matrix((m - 1, k)), sparse.identity(m - 1) * lam]).tocsr()
    a = sparse.vstack([a, reg]); b = np.r_[np.log(ref.ppsm.to_numpy()), np.zeros(m - 1)]
    sol = lsqr(a, b, atol=1e-10, btol=1e-10, iter_lim=5000)[0]
    idx = np.r_[0.0, sol[k:]]
    # months with no observations: carry forward
    seen = pd.Series(mon.codes).value_counts()
    out = pd.Series(idx, index=months)
    present = [months[i] for i in range(m) if i in seen.index]
    out = out.where(out.index.isin(present)).ffill().fillna(0.0)
    return out


def features(q, pool, index_cache):
    """As-of features for query rows q, using pool rows older than date-GAP."""
    rows = []
    for r in q.itertuples():
        cutoff = r.date - GAP * DAY
        ref = pool[(pool.date < cutoff) & (pool.date >= r.date - LONG * DAY)]
        cm = (cutoff - DAY).to_period('M')
        key = cm
        if key not in index_cache:
            # deterministic: the index for cutoff month cm uses trades up to cm's first day,
            # i.e. never more than any query in that month is allowed to see
            known = pool[pool.date < cm.start_time + DAY]
            if known.empty:
                index_cache[key] = pd.Series([0.0], index=pd.PeriodIndex([cm], freq='M'))
            else:
                months = pd.period_range(known.month.min(), cm, freq='M')
                index_cache[key] = month_index(known, months)
        idx = index_cache[key]
        cplx = ref[ref.aptSeq == r.aptSeq]
        c365 = cplx[cplx.date >= r.date - LOOK * DAY]
        adj = cplx.ppsm.to_numpy() * np.exp(idx.iloc[-1] - idx.reindex(cplx.month).fillna(idx.iloc[-1]).to_numpy())
        near = (cplx.area - r.area).abs() <= 3
        recent_w = np.exp(-(r.date - cplx.date).dt.days.to_numpy() / 180.0)
        dong = ref[(ref.umdCd == r.umdCd) & (ref.sggCd == r.sggCd) & (ref.date >= r.date - LOOK * DAY)]
        reg90 = ref[ref.date >= cutoff - 90 * DAY]
        rows.append({
            'c_n365': len(c365),
            'c_med365': c365.ppsm.median() if len(c365) else np.nan,
            'c_n730': len(cplx),
            'c_adj_med': np.median(adj) if len(adj) else np.nan,
            'c_adj_wmean': (np.average(adj, weights=recent_w) if len(adj) else np.nan),
            't_n': int(near.sum()),
            't_adj_med': np.median(adj[near.to_numpy()]) if near.any() else np.nan,
            't_last_adj': adj[near.to_numpy()][-1] if near.any() else np.nan,
            'c_last_days': (r.date - cplx.date.max()).days if len(cplx) else np.nan,
            'c_floor_mean': cplx.floor.mean() if len(cplx) else np.nan,
            'c_floor_max': cplx.floor.max() if len(cplx) else np.nan,
            'c_types': cplx.area.round(0).nunique() if len(cplx) else np.nan,
            'c_area_mean': cplx.area.mean() if len(cplx) else np.nan,
            'd_med': dong.ppsm.median() if len(dong) >= 5 else np.nan,
            'g_med': ref[ref.date >= r.date - LOOK * DAY].ppsm.median(),
            'g_mom': (reg90.ppsm.median() / ref[ref.date >= r.date - LOOK * DAY].ppsm.median()) if len(reg90) >= 20 else np.nan,
            'idx_slope3': idx.iloc[-1] - idx.iloc[-4] if len(idx) >= 4 else np.nan,
            'idx_lag': (r.date.to_period('M') - cm).n,
        })
    f = pd.DataFrame(rows, index=q.index)
    f['floor'] = q.floor; f['area'] = q.area; f['age'] = q.date.dt.year - q.built_year
    f['rel_floor'] = q.floor / q.kapt_top_floor
    f['floor_vs_c'] = q.floor - f.c_floor_mean
    f['area_vs_c'] = q.area - f.c_area_mean
    f['sgg'] = pd.to_numeric(q.sggCd, errors='coerce')
    f['dong'] = f.sgg * 100000 + pd.to_numeric(q.umdCd, errors='coerce')
    f['rel_floor_obs'] = q.floor / f.c_floor_max
    for c in SPATIAL + STATIC:
        f[c] = q[c]
    # anchors (price-per-sqm)
    f['anchor_cur'] = f.c_med365.where(f.c_n365 >= 3)
    f['anchor_new'] = f.t_adj_med.where(f.t_n >= 2, f.c_adj_med.where(f.c_n730 >= 3))
    return f


BASEF = ['floor', 'area', 'age', 'dong', 'sgg']
HISTF = ['c_n365', 'c_med365', 'c_n730', 'c_last_days', 'd_med', 'g_med', 'g_mom']
NEWF = ['c_adj_med', 'c_adj_wmean', 't_n', 't_adj_med', 't_last_adj', 'rel_floor', 'floor_vs_c',
        'area_vs_c', 'idx_slope3', 'idx_lag', 'kapt_households', 'kapt_top_floor', 'kapt_buildings',
        'c_floor_max', 'c_types', 'rel_floor_obs']
GEOF = SPATIAL + ['longitude', 'latitude']


def learners():
    rf = lambda: RandomForestRegressor(n_estimators=300, min_samples_leaf=5, random_state=42, n_jobs=4)
    gb = lambda: HistGradientBoostingRegressor(max_iter=600, learning_rate=0.03, max_leaf_nodes=15,
                                               min_samples_leaf=30, l2_regularization=1.0, random_state=42)
    return {
        # current-style: RF on ratio to 365d complex median, base+history feats
        'rf_cur': ('anchor_cur', BASEF + HISTF, rf, 'ratio'),
        'rf_cur_geo': ('anchor_cur', BASEF + HISTF + GEOF, rf, 'ratio'),
        'rf_new': ('anchor_new', BASEF + HISTF + NEWF, rf, 'log'),
        'gb_new': ('anchor_new', BASEF + HISTF + NEWF, gb, 'log'),
        'gb_new_geo': ('anchor_new', BASEF + HISTF + NEWF + GEOF, gb, 'log'),
        # isolate: current anchor + new features (RF ratio), and GB on current anchor
        'rf_cur_newf': ('anchor_cur', BASEF + HISTF + NEWF, rf, 'ratio'),
        'rf_cur_newf_geo': ('anchor_cur', BASEF + HISTF + NEWF + GEOF, rf, 'ratio'),
        'gb_cur_newf_geo': ('anchor_cur', BASEF + HISTF + NEWF + GEOF, gb, 'log'),
    }


def fit_predict(train, test, anchor, cols, make, kind):
    tr = train[train[anchor].notna()]
    y = tr.price_manwon / (tr[anchor] * tr.area)
    y = np.log(y) if kind == 'log' else y
    model = make().fit(tr[cols], y)
    p = model.predict(test[cols])
    p = np.exp(p) if kind == 'log' else p
    return p * test[anchor] * test.area


def metrics(y, p):
    e = np.abs(p - y)
    return {'n': int(len(y)), 'mae': float(e.mean()), 'rmse': float(np.sqrt((e ** 2).mean())),
            'mape': float((e / y).mean()), 'within10': float((e / y <= 0.10).mean())}


def main(months):
    t = load()
    cache_file = ROOT / f'.work/improvement_experiment_20261109/features_{DATA}_v2.pkl'
    if cache_file.exists():
        feats = pd.read_pickle(cache_file)
    else:
        feats = features(t, t, {})
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        feats.to_pickle(cache_file)
    data = pd.concat([t, feats.drop(columns=[c for c in feats if c in t], errors='ignore')], axis=1)
    for c in ['floor', 'area', 'age', 'rel_floor', 'dong', 'sgg']:
        data[c] = feats[c]
    out = {}
    preds = []
    for m in months:
        start = pd.Period(m, 'M').start_time
        test = data[data.month == pd.Period(m, 'M')]
        train = data[data.date < start - GAP * DAY]
        warm = test[(test.c_n365 >= 3)]  # same target population as current serving scope
        row = {'naive_cur': warm.anchor_cur * warm.area,
               'naive_new': warm.anchor_new.fillna(warm.anchor_cur) * warm.area}
        for name, (anchor, cols, make, kind) in learners().items():
            row[name] = fit_predict(train, warm, anchor, cols, make, kind)
        fr = pd.DataFrame(row, index=warm.index)
        fr['y'] = warm.price_manwon; fr['month'] = m; fr['aptSeq'] = warm.aptSeq; fr['area'] = warm.area
        fr['sggCd'] = warm.sggCd
        preds.append(fr)
        print(m, {k: round(metrics(fr.y, fr[k])['mae']) for k in row}, flush=True)
    allp = pd.concat(preds)
    allp['ens_rf_gb'] = (allp.rf_cur_newf_geo + allp.gb_cur_newf_geo) / 2
    allp['ens_cur_geo_gbnew'] = (allp.rf_cur_geo + allp.gb_new) / 2
    keys = [c for c in allp if c not in ('y', 'month', 'aptSeq', 'area', 'sggCd')]
    for k in keys:
        out[k] = metrics(allp.y, allp[k])
    hd = allp[allp.sggCd.astype(str) == '43113']
    for k in keys:
        out['43113:' + k] = metrics(hd.y, hd[k])
    return allp, out


if __name__ == '__main__':
    months = sys.argv[1:] or [str(p) for p in pd.period_range('2025-07', '2026-06', freq='M')]
    allp, out = main(months)
    dest = ROOT / '.work/improvement_experiment_20261109'
    dest.mkdir(parents=True, exist_ok=True)
    allp.to_csv(dest / f'predictions_{DATA}_{months[0]}_{months[-1]}.csv', index=False)
    (dest / f'metrics_{DATA}_{months[0]}_{months[-1]}.json').write_text(json.dumps(out, indent=2))
    for k, v in out.items():
        print(f"{k:12s} n={v['n']} MAE={v['mae']:,.0f} RMSE={v['rmse']:,.0f} MAPE={v['mape']:.2%} ±10%={v['within10']:.2%}")
