"""Frozen all-Cheongju candidate (2026-11-11): RF ratio model + gradient boosting log model,
averaged; scope = complexes with >=3 own trades in the 365-day as-of window.

Selected on development folds 2025-07..2026-06 (improvement_experiment_20261109.py) before
this plan was written; nothing below is tuned on September or October.

  plan     write and lock the plan (configuration + input/code hashes) before fitting
  fit      fit on contract dates < 2026-09-01 and save the bundle (private folder only)
  reload   reload the bundle in a fresh process and check predictions are identical
  september  diagnostic on 2026-09 with a separate model trained < 2026-08-02
             (30-day gap; September was used by earlier project models, not by this selection)
  october  final evaluation on 2026-10 trades; refuses before 2026-11-30 (month end + 30 days)

No serving file is changed. October target prices are not read by plan/fit/reload/september.
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd
import sklearn

import improvement_experiment_20261109 as ex

VERSION = 'cheongju-ensemble-20261111-v1'
ROOT = ex.ROOT

def recorded_dir(path):
    """Repo-relative path for access records, so no home-directory path is committed."""
    path = Path(path).resolve()
    return str(path.relative_to(ROOT.resolve())) if path.is_relative_to(ROOT.resolve()) else path.name

BUNDLE = ex.PRIVATE / 'candidate-20261111'
REPORT = ROOT / 'reports/cheongju_candidate_20261111'
PLAN = ROOT / 'model_training/cheongju_candidate_plan_20261111.json'
FEATURE_CACHE = ROOT / '.work/improvement_experiment_20261109/features_cheongju_v2.pkl'
TRAIN_END = pd.Timestamp('2026-09-01')
OCTOBER_OPEN = pd.Timestamp('2026-11-30')
KST = ZoneInfo('Asia/Seoul')

COMPONENTS = {
    # name: (anchor, columns, learner, target)
    'rf_ratio_geo': ('anchor_cur', ex.BASEF + ex.HISTF + ex.GEOF, 'rf', 'ratio'),
    'gb_log_typeanchor': ('anchor_new', ex.BASEF + ex.HISTF + ex.NEWF, 'gb', 'log'),
}
BASELINE = ('anchor_cur', ex.BASEF + ex.HISTF, 'rf', 'ratio')  # current serving-style model


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now():
    return datetime.now(KST).isoformat(timespec='seconds')


def code_hashes():
    files = ['cheongju_candidate_20261111.py', 'improvement_experiment_20261109.py',
             'cheongju_expansion_20261109.py', 'kapt_cheongju_match_20261109.py']
    return {f: sha(ROOT / 'model_training' / f) for f in files}


def input_hashes():
    return {'trades_cheongju.csv': sha(ex.PRIVATE / 'trades_cheongju.csv'),
            'complex_spatial.csv': sha(ex.PRIVATE / 'complex_spatial.csv'),
            'complex_kapt_new.csv': sha(ex.PRIVATE / 'complex_kapt_new.csv'),
            'runtime_spatial_csv': sha(ROOT / 'runtime/spatial/trades_with_spatial_features.csv'),
            'feature_cache': sha(FEATURE_CACHE)}


def learner(kind):
    rf = dict(n_estimators=300, min_samples_leaf=5, random_state=42, n_jobs=4)
    gb = dict(max_iter=600, learning_rate=0.03, max_leaf_nodes=15, min_samples_leaf=30,
              l2_regularization=1.0, random_state=42)
    from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
    return RandomForestRegressor(**rf) if kind == 'rf' else HistGradientBoostingRegressor(**gb)


def table():
    """Trades + cached as-of features (each row only sees trades >= 30 days older)."""
    if ex.DATA != 'cheongju':
        raise SystemExit('Run with EXP_DATA=cheongju')
    t = ex.load()
    f = pd.read_pickle(FEATURE_CACHE)
    d = pd.concat([t, f.drop(columns=[c for c in f if c in t])], axis=1)
    for c in ['floor', 'area', 'age', 'rel_floor', 'dong', 'sgg']:
        d[c] = f[c]
    d['rel_floor'] = d.floor / d.kapt_top_floor
    return d


def fit_components(train):
    fitted = {}
    for name, (anchor, cols, kind, target) in {**COMPONENTS, 'baseline_rf': BASELINE}.items():
        tr = train[train[anchor].notna()]
        y = tr.price_manwon / (tr[anchor] * tr.area)
        fitted[name] = learner(kind).fit(tr[cols], np.log(y) if target == 'log' else y)
    return fitted


def predict(fitted, rows):
    """Return candidate (ensemble), baseline and naive prices; NaN outside scope."""
    scope = rows.c_n365.ge(3) & rows.anchor_cur.gt(0)
    out = pd.DataFrame(index=rows.index)
    for name, (anchor, cols, _, target) in {**COMPONENTS, 'baseline_rf': BASELINE}.items():
        p = fitted[name].predict(rows[cols])
        p = np.exp(p) if target == 'log' else p
        out[name] = p * rows[anchor] * rows.area
    out['candidate'] = out[list(COMPONENTS)].mean(axis=1)
    out['naive_complex_median'] = rows.anchor_cur * rows.area
    out.loc[~scope] = np.nan
    out['in_scope'] = scope
    return out


def metrics(y, p):
    e = np.abs(p - y)
    return {'n': int(len(y)), 'mae_manwon': round(float(e.mean()), 1),
            'rmse_manwon': round(float(np.sqrt((e ** 2).mean())), 1),
            'mape': round(float((e / y).mean()), 5), 'within10': round(float((e / y <= 0.10).mean()), 5)}


def score(rows, pred):
    s = pred[pred.in_scope]
    y = rows.loc[s.index, 'price_manwon']
    res = {'rows': int(len(rows)), 'in_scope_rows': int(len(s)),
           'in_scope_share': round(len(s) / max(len(rows), 1), 4),
           'complexes': int(rows.loc[s.index, 'aptSeq'].nunique()),
           'models': {k: metrics(y, s[k]) for k in ['candidate', 'baseline_rf', 'naive_complex_median']}}
    res['by_district'] = {
        str(code): {k: metrics(y[g.index], g[k]) for k in ['candidate', 'baseline_rf']}
        for code, g in s.groupby(rows.loc[s.index, 'sggCd'].astype(str))}
    return res


def cmd_plan(_):
    if PLAN.exists():
        raise SystemExit(f'Plan already locked: {PLAN}')
    plan = {
        'artifact_version': VERSION, 'recorded_at': now(),
        'region_codes': ['43111', '43112', '43113', '43114'],
        'training': {'contract_date_end_exclusive': str(TRAIN_END.date()),
                     'reference_gap_days': ex.GAP, 'lookback_days': ex.LOOK, 'long_lookback_days': ex.LONG},
        'scope': 'own complex has >= 3 trades in [date-365, date-30)',
        'components': {k: {'anchor': a, 'features': c, 'learner': l, 'target': t}
                       for k, (a, c, l, t) in COMPONENTS.items()},
        'ensemble': 'arithmetic mean of component prices',
        'baseline': {'anchor': BASELINE[0], 'features': BASELINE[1], 'learner': 'rf', 'target': 'ratio'},
        'selection_evidence': 'development folds 2025-07..2026-06, 12,223 in-scope trades',
        'september_diagnostic': 'model trained < 2026-08-02, scored on 2026-09; reported only, no reselection',
        'october_evaluation': {'opens': str(OCTOBER_OPEN.date()), 'month': '2026-10',
                               'compare': ['candidate', 'baseline_rf', 'naive_complex_median'],
                               'note': 'first access recorded; no re-scoring after reselection'},
        'inputs_sha256': input_hashes(), 'code_sha256': code_hashes(),
        'runtime': {'python': sys.version.split()[0], 'sklearn': sklearn.__version__,
                    'numpy': np.__version__, 'pandas': pd.__version__},
        'serving_changed': False, 'october_targets_read': False}
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n')
    REPORT.mkdir(parents=True, exist_ok=True)
    (REPORT / 'plan_lock.json').write_text(json.dumps(
        {'recorded_at': plan['recorded_at'], 'plan_sha256': sha(PLAN),
         'recorded_before_fit': True, 'october_targets_read': False,
         'serving_activation_allowed': False}, indent=2) + '\n')
    print('plan locked', sha(PLAN))


def check_plan():
    lock = json.loads((REPORT / 'plan_lock.json').read_text())
    if sha(PLAN) != lock['plan_sha256']:
        raise SystemExit('Plan changed after lock')
    plan = json.loads(PLAN.read_text())
    if plan['inputs_sha256'] != input_hashes() or plan['code_sha256'] != code_hashes():
        raise SystemExit('Inputs or code differ from the locked plan')
    return plan


def cmd_fit(_):
    check_plan()
    if (BUNDLE / 'model.joblib').exists():
        raise SystemExit('Bundle already exists; create a new version instead of overwriting')
    d = table()
    train = d[d.date < TRAIN_END]
    fitted = fit_components(train)
    BUNDLE.mkdir(mode=0o700, parents=True, exist_ok=True)
    joblib.dump({'version': VERSION, 'models': fitted, 'components': COMPONENTS, 'baseline': BASELINE},
                BUNDLE / 'model.joblib')
    fixture = d[(d.date >= '2026-09-01')].head(200)
    pred = predict(fitted, fixture)
    digest = hashlib.sha256(pd.util.hash_pandas_object(pred.round(6), index=True).values.tobytes()).hexdigest()
    meta = {'version': VERSION, 'created_at': now(), 'plan_sha256': sha(PLAN),
            'bundle_sha256': sha(BUNDLE / 'model.joblib'),
            'training_rows': int(len(train)),
            'training_rows_by_component': {k: int(train[a].notna().sum())
                                           for k, (a, *_r) in {**COMPONENTS, 'baseline_rf': BASELINE}.items()},
            'fixture_rows': int(len(fixture)), 'fixture_prediction_sha256': digest,
            'serving_changed': False, 'october_targets_read': False}
    (BUNDLE / 'metadata.json').write_text(json.dumps(meta, indent=2) + '\n')
    for p in BUNDLE.iterdir():
        p.chmod(0o600)
    public = {k: meta[k] for k in ['version', 'created_at', 'plan_sha256', 'bundle_sha256', 'training_rows',
                                   'training_rows_by_component', 'fixture_rows', 'fixture_prediction_sha256',
                                   'serving_changed', 'october_targets_read']}
    (REPORT / 'training.json').write_text(json.dumps(public, indent=2) + '\n')
    print(json.dumps(public, indent=2))


def cmd_reload(_):
    check_plan()
    meta = json.loads((BUNDLE / 'metadata.json').read_text())
    if sha(BUNDLE / 'model.joblib') != meta['bundle_sha256']:
        raise SystemExit('Bundle hash mismatch')
    bundle = joblib.load(BUNDLE / 'model.joblib')
    d = table()
    fixture = d[(d.date >= '2026-09-01')].head(meta['fixture_rows'])
    pred = predict(bundle['models'], fixture)
    digest = hashlib.sha256(pd.util.hash_pandas_object(pred.round(6), index=True).values.tobytes()).hexdigest()
    result = {'checked_at': now(), 'fresh_process': True, 'identical': digest == meta['fixture_prediction_sha256']}
    (REPORT / 'reload.json').write_text(json.dumps(result, indent=2) + '\n')
    print(result)
    if not result['identical']:
        raise SystemExit(1)


def cmd_september(_):
    check_plan()
    d = table()
    sept = d[(d.date >= '2026-09-01') & (d.date < '2026-10-01')]
    train = d[d.date < pd.Timestamp('2026-09-01') - pd.Timedelta(days=ex.GAP)]
    res = score(sept, predict(fit_components(train), sept))
    res.update({'period': '2026-09', 'training_end_exclusive': '2026-08-02',
                'note': 'diagnostic only; September was used by earlier project models; no reselection'})
    (REPORT / 'september_diagnostic.json').write_text(json.dumps(res, indent=2) + '\n')
    print(json.dumps(res['models'], indent=2))


def query_rows(trades_dir, year, month):
    """Raw API CSVs for one month -> scored rows with as-of features from trades < month start."""
    frames = []
    for code in ['43111', '43112', '43113', '43114']:
        frames.append(pd.read_csv(Path(trades_dir) / code / 'apt_trade_heungdeok_raw.csv', dtype=str,
                                  keep_default_na=False, encoding='utf-8-sig'))
    raw = pd.concat(frames, ignore_index=True)
    raw = raw[raw.cdealType.eq('') & raw.dealYear.eq(str(year)) & raw.dealMonth.astype(int).eq(month)]
    raw = raw[~raw.drop(columns=['collected_at'], errors='ignore').duplicated(keep=False)]
    q = pd.DataFrame({'area': pd.to_numeric(raw.excluUseAr), 'floor': pd.to_numeric(raw.floor),
                      'built_year': pd.to_numeric(raw.buildYear),
                      'price_manwon': pd.to_numeric(raw.dealAmount.str.replace(',', '')),
                      'date': pd.to_datetime(dict(year=year, month=month, day=raw.dealDay.astype(int))),
                      'sggCd': raw.sggCd, 'umdCd': raw.umdCd, 'aptSeq': raw.aptSeq}).reset_index(drop=True)
    start = pd.Timestamp(year=year, month=month, day=1)
    full = table()
    pool = full[full.date < start]
    q['month'] = q.date.dt.to_period('M')
    q['ppsm'] = q.price_manwon / q.area
    q['type_key'] = q.aptSeq + '|' + q.area.round(0).astype(int).astype(str)
    cols = list(dict.fromkeys(ex.SPATIAL + ex.STATIC))
    static = full.drop_duplicates('aptSeq').set_index('aptSeq')[cols]  # non-price complex facts
    q = q.join(static, on='aptSeq')
    f = ex.features(q, pool, {})  # every reference is >= 30 days older than the query
    rows = pd.concat([q, f.drop(columns=[c for c in f if c in q])], axis=1)
    for c in ['floor', 'area', 'age', 'dong', 'sgg']:
        rows[c] = f[c]
    rows['rel_floor'] = rows.floor / rows.kapt_top_floor
    return rows


def cmd_october(args):
    check_plan()
    today = pd.Timestamp(datetime.now(KST).date())
    if today < OCTOBER_OPEN:
        raise SystemExit(f'October evaluation opens {OCTOBER_OPEN.date()}; refusing before reading any target.')
    access = REPORT / 'october_access.json'
    if access.exists():
        raise SystemExit('October was already accessed for this version; make a new version to re-evaluate.')
    access.write_text(json.dumps({'first_access_at': now(), 'trades_dir': recorded_dir(args.trades_dir)}, indent=2) + '\n')
    rows = query_rows(args.trades_dir, 2026, 10)
    bundle = joblib.load(BUNDLE / 'model.joblib')
    res = score(rows, predict(bundle['models'], rows))
    res.update({'period': '2026-10', 'evaluated_at': now()})
    (REPORT / 'october_evaluation.json').write_text(json.dumps(res, indent=2) + '\n')
    print(json.dumps(res['models'], indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    for name in ['plan', 'fit', 'reload', 'september']:
        sub.add_parser(name)
    octo = sub.add_parser('october')
    octo.add_argument('--trades-dir', type=Path, required=True,
                      help='folder with <region>/apt_trade_heungdeok_raw.csv for 2026-10')
    args = parser.parse_args()
    {'plan': cmd_plan, 'fit': cmd_fit, 'reload': cmd_reload, 'september': cmd_september,
     'october': cmd_october}[args.cmd](args)
