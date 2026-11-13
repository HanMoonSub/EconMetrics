"""Ratio-study (IAAO) diagnostics and an empirical price interval for cheongju-ensemble-20261111-v1.

Does not change the locked model, plan, or any evaluation decision rule.

  development  2025-07..2026-06 rolling folds already saved by improvement_experiment_20261109.py
               (ens_cur_geo_gbnew is exactly the locked candidate; rf_cur is the baseline_rf form)
  september    re-run the locked plan's September diagnostic fit (< 2026-08-02) and score 2026-09
  interval     log-error quantiles from development folds only; coverage checked on September

Ratio = predicted / sale price (IAAO "assessment ratio").
  COD  = 100 * mean|r - median r| / median r       (uniformity; IAAO residential target 5-15)
  PRD  = mean r / (sum predicted / sum sale)        (vertical equity; target 0.98-1.03)
  PRB  = slope of (r - med)/med on log2(value proxy) (vertical equity; target -0.05..0.05)
"""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

os.environ.setdefault('EXP_DATA', 'cheongju')
ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / '.work/improvement_experiment_20261109/predictions_cheongju_2025-07_2026-06.csv'
OUT = ROOT / 'reports/ratio_study_20261112'
LEVELS = {'80': (0.10, 0.90), '90': (0.05, 0.95)}


def ratio_study(pred, sale):
    pred, sale = np.asarray(pred, float), np.asarray(sale, float)
    r = pred / sale
    med = np.median(r)
    proxy = 0.5 * pred / med + 0.5 * sale
    x = np.log2(proxy)
    y = (r - med) / med
    prb = float(np.polyfit(x, y, 1)[0])
    return {'n': int(len(r)), 'median_ratio': round(float(med), 4),
            'cod': round(float(100 * np.mean(np.abs(r - med)) / med), 2),
            'prd': round(float(r.mean() / (pred.sum() / sale.sum())), 4),
            'prb': round(prb, 4)}


def by_price_quintile(pred, sale):
    # Grouping by sale price overstates regressivity (IAAO); PRB above uses the unbiased proxy.
    q = pd.qcut(pd.Series(np.asarray(sale, float)), 5, labels=False)
    r = pd.Series(np.asarray(pred, float) / np.asarray(sale, float))
    return {f'Q{int(k) + 1}': {'median_ratio': round(float(g.median()), 4), 'n': int(len(g))}
            for k, g in r.groupby(q)}


def interval_quantiles(pred, sale):
    e = np.log(np.asarray(sale, float) / np.asarray(pred, float))
    return {lvl: [round(float(np.quantile(e, lo)), 5), round(float(np.quantile(e, hi)), 5)]
            for lvl, (lo, hi) in LEVELS.items()}


def coverage(pred, sale, quantiles):
    e = np.log(np.asarray(sale, float) / np.asarray(pred, float))
    return {lvl: round(float(((e >= lo) & (e <= hi)).mean()), 4) for lvl, (lo, hi) in quantiles.items()}


def report(frame, models, sale='y', group=None):
    out = {m: {**ratio_study(frame[m], frame[sale]), 'by_price_quintile': by_price_quintile(frame[m], frame[sale])}
           for m in models}
    if group:
        out['by_group'] = {str(k): {m: ratio_study(g[m], g[sale]) for m in models} for k, g in frame.groupby(group)}
    return out


def development():
    d = pd.read_csv(DEV, dtype={'sggCd': str})
    d = d.rename(columns={'ens_cur_geo_gbnew': 'candidate', 'rf_cur': 'baseline_rf', 'naive_cur': 'naive_complex_median'})
    d = d.dropna(subset=['candidate', 'baseline_rf', 'naive_complex_median'])
    return d


def september():
    sys.path.insert(0, str(ROOT / 'model_training'))
    import cheongju_candidate_20261111 as base
    base.check_plan()
    d = base.table()
    sept = d[(d.date >= '2026-09-01') & (d.date < '2026-10-01')]
    train = d[d.date < pd.Timestamp('2026-09-01') - pd.Timedelta(days=base.ex.GAP)]
    p = base.predict(base.fit_components(train), sept)
    p = p[p.in_scope].copy()
    p['y'] = sept.loc[p.index, 'price_manwon']
    p['sggCd'] = sept.loc[p.index, 'sggCd'].astype(str)
    return p


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    models = ['candidate', 'baseline_rf', 'naive_complex_median']
    dev = development()
    q = interval_quantiles(dev.candidate, dev.y)
    result = {'development_2025-07_2026-06': report(dev, models, group='sggCd'),
              'interval_log_error_quantiles_from_development': q,
              'interval_coverage_development_in_sample': coverage(dev.candidate, dev.y, q)}
    sept = september()
    result['september_2026_diagnostic'] = report(sept, models, group='sggCd')
    result['interval_coverage_september'] = coverage(sept.candidate, sept.y, q)
    result['interval_coverage_september_by_district'] = {
        str(k): coverage(g.candidate, g.y, q) for k, g in sept.groupby('sggCd')}
    result['note'] = ('diagnostic only; model, plan and decision rules unchanged; September was not '
                      'used to set the interval')
    (OUT / 'ratio_study.json').write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps({k: v for k, v in result.items() if 'coverage' in k or 'quantiles' in k}, indent=2))
    for period in ['development_2025-07_2026-06', 'september_2026_diagnostic']:
        for m in models:
            s = result[period][m]
            print(period, m, {k: s[k] for k in ('n', 'median_ratio', 'cod', 'prd', 'prb')},
                  {k: v['median_ratio'] for k, v in s['by_price_quintile'].items()})


def public():
    """Same diagnostics for cheongju-public-20261112-v1 (location-free components)."""
    import cheongju_public_candidate_20261112 as pc
    pc.check_plan()
    dev = pd.read_csv(DEV, dtype={'sggCd': str})
    dev['candidate'] = dev[['gb_new', 'rf_cur_newf']].mean(axis=1)
    dev = dev.rename(columns={'rf_cur': 'baseline_rf', 'naive_cur': 'naive_complex_median'}).dropna(
        subset=['candidate', 'baseline_rf', 'naive_complex_median'])
    q = interval_quantiles(dev.candidate, dev.y)
    d = pc.table()
    sept = d[(d.date >= '2026-09-01') & (d.date < '2026-10-01')]
    p = pc.predict(pc.fit_components(d[d.date < pd.Timestamp('2026-08-02')]), sept)
    p = p[p.in_scope].copy()
    p['y'] = sept.loc[p.index, 'price_manwon']
    p['sggCd'] = sept.loc[p.index, 'sggCd'].astype(str)
    models = ['candidate', 'baseline_rf', 'naive_complex_median']
    result = {'model_version': pc.VERSION,
              'development_2025-07_2026-06': report(dev, models, group='sggCd'),
              'september_2026_diagnostic': report(p, models, group='sggCd'),
              'interval_log_error_quantiles_from_development': q,
              'interval_coverage_september': coverage(p.candidate, p.y, q),
              'note': 'interval set from development folds only; September checked once'}
    out = ROOT / 'reports/cheongju_public_20261112/ratio_study.json'
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    print(q, result['interval_coverage_september'])
    for period in ['development_2025-07_2026-06', 'september_2026_diagnostic']:
        c = result[period]['candidate']
        print(period, {k: c[k] for k in ('n', 'median_ratio', 'cod', 'prd', 'prb')})


if __name__ == '__main__':
    public() if sys.argv[1:] == ['public'] else main()
