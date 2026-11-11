"""New-complex (cold-start) experiment: hold out whole complexes (5 hash groups) and
predict their trades from district/dong prices, building facts and location.
Rolling months 2025-07..2026-06; training rows end 30 days before each month and
never include the held-out group's complexes.  Reuses cached as-of features.
Usage: EXP_DATA=heungdeok|cheongju python cold_start_experiment_20261109.py
"""
import hashlib
import os
import json

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

import improvement_experiment_20261109 as ex

COLD = ['floor', 'area', 'age', 'dong', 'sgg', 'g_med', 'g_mom', 'd_med', 'idx_slope3']
STAT = ['kapt_households', 'kapt_top_floor', 'kapt_buildings', 'rel_floor']
SCHOOL = [c for c in ex.SPATIAL if not c.startswith('loc_bus')]
BUS = [c for c in ex.SPATIAL if c.startswith('loc_bus')]
XY = ['longitude', 'latitude']


def main():
    t = ex.load()
    f = pd.read_pickle(ex.ROOT / f'.work/improvement_experiment_20261109/features_{ex.DATA}_v2.pkl')
    d = pd.concat([t, f.drop(columns=[c for c in f if c in t])], axis=1)
    for c in ['age', 'dong', 'sgg']:
        d[c] = f[c]
    d['rel_floor'] = d.floor / d.kapt_top_floor
    d['grp'] = d.aptSeq.map(lambda s: int(hashlib.sha256(s.encode()).hexdigest(), 16) % 5)
    d['dong_anchor'] = d.d_med.fillna(d.g_med)
    ev = d[(d.date >= '2025-07-01') & (d.date < '2026-07-01') & d.longitude.notna()]
    variants = {'base': COLD, '+school': COLD + SCHOOL, '+bus': COLD + BUS,
                '+school_bus': COLD + SCHOOL + BUS, '+school_bus_xy': COLD + SCHOOL + BUS + XY}
    variants['+kapt'] = COLD + STAT
    variants['+kapt+school_bus'] = COLD + STAT + SCHOOL + BUS
    import os
    if os.environ.get('COLD_ONLY_KAPT'):
        variants = {k: v for k, v in variants.items() if k in ('base', '+kapt', '+kapt+school_bus', '+school_bus')}
        ev = ev[ev.kapt_households.notna()]
    out = {}
    for name, cols in variants.items():
        preds = []
        for g in range(5):
            for m in pd.period_range('2025-07', '2026-06', freq='M'):
                te = ev[(ev.grp == g) & (ev.month == m)]
                if te.empty:
                    continue
                tr = d[(d.grp != g) & (d.date < m.start_time - pd.Timedelta(days=30)) & d.dong_anchor.notna()]
                y = np.log(tr.price_manwon / (tr.dong_anchor * tr.area))
                mdl = HistGradientBoostingRegressor(max_iter=400, learning_rate=0.05, max_leaf_nodes=15,
                                                    min_samples_leaf=30, random_state=42).fit(tr[cols], y)
                preds.append(pd.Series(np.exp(mdl.predict(te[cols])) * te.dong_anchor * te.area, index=te.index))
        p = pd.concat(preds)
        sub = ev.loc[p.index]
        for label, mask in [('all', slice(None))] + [(c, sub.sggCd.astype(str) == c)
                                                     for c in ('43111', '43112', '43113', '43114')]:
            y, q = sub.price_manwon[mask], p[mask]
            e = (q - y).abs()
            out[f'{label}:{name}'] = {'n': int(len(y)), 'complexes': int(sub.aptSeq[mask].nunique()),
                                      'mae': float(e.mean()), 'mape': float((e / y).mean()),
                                      'within10': float((e / y <= 0.10).mean())}
            r = out[f'{label}:{name}']
            print(f"{ex.DATA:9s} {label:6s} {name:16s} n={r['n']} complexes={r['complexes']} "
                  f"MAE={r['mae']:,.0f} MAPE={r['mape']:.2%} ±10%={r['within10']:.2%}", flush=True)
    (ex.ROOT / f'.work/improvement_experiment_20261109/cold_{ex.DATA}{"_kapt" if os.environ.get("COLD_ONLY_KAPT") else ""}.json').write_text(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
