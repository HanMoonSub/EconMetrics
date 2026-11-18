"""Public all-Cheongju candidate (2026-11-12): no restricted location inputs.

Same recipe family as cheongju-ensemble-20261111-v1, but without navigation-DB coordinates and the
school/bus distances computed from them (docs/LOCATION_DATA_HANDLING.md). Inputs are public MOLIT
trades and public K-apt complex facts only, so the model can be served publicly.

Components (chosen 2026-11-12 on development folds 2025-07..2026-06 among location-free pairs,
before any September or October scoring of this version):
  rf_ratio_newf      RF on price / (365-day complex median per m2 x area), base+history+new features
  gb_log_typeanchor  GB on log(price / time-adjusted same-type anchor), base+history+new features
Development: MAPE 5.33%, within 10% 86.8% (locked location model: 5.35%, 86.6%).

  plan         lock the plan before fitting
  fit          fit on contract dates < 2026-09-01 and save the bundle
  reload       fresh-process reload check
  september    one diagnostic on 2026-09 (model trained < 2026-08-02); no reselection
  provisional  2026-10 trades reported by the run day; opens 2026-11-23; once
  october      final 2026-10 evaluation; opens 2026-11-30; once
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd
import sklearn

os.environ.setdefault('EXP_DATA', 'cheongju')
import improvement_experiment_20261109 as ex  # noqa: E402

VERSION = 'cheongju-public-20261112-v1'
ROOT = ex.ROOT
PRIVATE = ex.PRIVATE
TRADES = Path(os.environ.get('ECONMETRICS_PUBLIC_TRADES') or PRIVATE / 'trades_cheongju.csv')
KAPT = ROOT / 'data/processed/cheongju_kapt_facts_20261112.csv'
BUNDLE = PRIVATE / 'public-20261112'
REPORT = ROOT / 'reports/cheongju_public_20261112'
PLAN = ROOT / 'model_training/cheongju_public_plan_20261112.json'
FEATURE_CACHE = ROOT / '.work/improvement_experiment_20261109/features_cheongju_v2.pkl'
TRAIN_END = pd.Timestamp('2026-09-01')
PROVISIONAL_OPEN = pd.Timestamp('2026-11-23')
OCTOBER_OPEN = pd.Timestamp('2026-11-30')
MIN_IN_SCOPE = 150
REGIONS = ['43111', '43112', '43113', '43114']
KAPT_COLUMNS = ['kapt_households', 'kapt_top_floor', 'kapt_buildings']
RESTRICTED = set(ex.SPATIAL) | {'longitude', 'latitude'}
KST = ZoneInfo('Asia/Seoul')

COMPONENTS = {
    'rf_ratio_newf': ('anchor_cur', ex.BASEF + ex.HISTF + ex.NEWF, 'rf', 'ratio'),
    'gb_log_typeanchor': ('anchor_new', ex.BASEF + ex.HISTF + ex.NEWF, 'gb', 'log'),
}
BASELINE = ('anchor_cur', ex.BASEF + ex.HISTF, 'rf', 'ratio')
assert not RESTRICTED & {c for _, cols, *_ in [*COMPONENTS.values(), BASELINE] for c in cols}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now():
    return datetime.now(KST).isoformat(timespec='seconds')


def today():
    return pd.Timestamp(datetime.now(KST).date())


def build_kapt_facts():
    """Public K-apt facts per complex (43113 reviewed mapping + address-matched other districts)."""
    s = pd.read_csv(ROOT / 'runtime/spatial/trades_with_spatial_features.csv', low_memory=False,
                    usecols=['sggCd', 'aptSeq'] + KAPT_COLUMNS)
    s = s[s.sggCd.eq(43113)]
    first = s.groupby('aptSeq')[KAPT_COLUMNS].agg(
        lambda v: v.dropna().iloc[0] if v.notna().any() and v.dropna().nunique() == 1 else np.nan)
    new = pd.read_csv(PRIVATE / 'complex_kapt_new.csv', index_col='aptSeq')[KAPT_COLUMNS]
    facts = first.combine_first(new).dropna(how='all').sort_index()
    facts.to_csv(KAPT)
    return facts


def load_trades(trades_path=TRADES, kapt_path=KAPT):
    """Public trade table, identical row order to improvement_experiment.load()."""
    t = pd.read_csv(trades_path, dtype={'umdCd': str, 'sggCd': str})
    t = t[t.cdealType.isna() & t.identical_raw_row_flag.eq(0)].copy()
    t['date'] = pd.to_datetime(t.contract_date)
    t = t.sort_values('date').reset_index(drop=True)
    t['ppsm'] = t.price_manwon / t.area
    t['month'] = t.date.dt.to_period('M')
    kapt = pd.read_csv(kapt_path, index_col='aptSeq')[KAPT_COLUMNS]
    t = t.merge(kapt, how='left', left_on='aptSeq', right_index=True)
    t['type_key'] = t.aptSeq + '|' + t.area.round(0).astype(int).astype(str)
    for c in RESTRICTED:  # placeholders so the shared feature code runs; never model inputs
        t[c] = np.nan
    return t


def table():
    t = load_trades()
    f = pd.read_pickle(FEATURE_CACHE)
    if len(f) != len(t) or not (np.allclose(f.area, t.area) and np.allclose(f.floor, t.floor)):
        raise SystemExit('Feature cache is not aligned with the public trade table')
    keep = [c for c in f if c not in RESTRICTED and c not in KAPT_COLUMNS and c not in t]
    d = pd.concat([t, f[keep]], axis=1)
    for c in ['floor', 'area', 'age', 'dong', 'sgg']:
        d[c] = f[c]
    d['rel_floor'] = d.floor / d.kapt_top_floor
    return d


def code_hashes():
    return {f: sha(ROOT / 'model_training' / f) for f in
            ['cheongju_public_candidate_20261112.py', 'improvement_experiment_20261109.py']}


def input_hashes():
    return {'trades_cheongju.csv': sha(TRADES), 'cheongju_kapt_facts_20261112.csv': sha(KAPT),
            'feature_cache': sha(FEATURE_CACHE)}


def learner(kind):
    from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
    if kind == 'rf':
        return RandomForestRegressor(n_estimators=300, min_samples_leaf=5, random_state=42, n_jobs=4)
    return HistGradientBoostingRegressor(max_iter=600, learning_rate=0.03, max_leaf_nodes=15,
                                         min_samples_leaf=30, l2_regularization=1.0, random_state=42)


def all_specs():
    return {**COMPONENTS, 'baseline_rf': BASELINE}


def fit_components(train):
    fitted = {}
    for name, (anchor, cols, kind, target) in all_specs().items():
        tr = train[train[anchor].notna()]
        y = tr.price_manwon / (tr[anchor] * tr.area)
        fitted[name] = learner(kind).fit(tr[cols], np.log(y) if target == 'log' else y)
    return fitted


def predict(fitted, rows, components=None, baseline=None):
    """Candidate (mean of components), baseline and naive prices; NaN outside scope."""
    components = components or COMPONENTS
    specs = {**components, 'baseline_rf': baseline or BASELINE}
    scope = rows.c_n365.ge(3) & rows.anchor_cur.gt(0)
    out = pd.DataFrame(index=rows.index)
    for name, (anchor, cols, _, target) in specs.items():
        p = pd.Series(np.nan, index=rows.index)
        ok = rows[anchor].notna()
        if ok.any():
            q = fitted[name].predict(rows.loc[ok, cols])
            p[ok] = (np.exp(q) if target == 'log' else q) * rows.loc[ok, anchor] * rows.loc[ok, 'area']
        out[name] = p
    out['candidate'] = out[list(components)].mean(axis=1)
    out['naive_complex_median'] = rows.anchor_cur * rows.area
    out.loc[~scope] = np.nan
    out['in_scope'] = scope
    return out


def metrics(y, p):
    e = np.abs(p - y) / y
    return {'n': int(len(y)), 'mae_manwon': round(float(np.abs(p - y).mean()), 1),
            'mape': round(float(e.mean()), 5), 'mdape': round(float(e.median()), 5),
            'within5': round(float((e <= .05).mean()), 5), 'within10': round(float((e <= .10).mean()), 5),
            'within20': round(float((e <= .20).mean()), 5)}


def score(rows, pred):
    s = pred[pred.in_scope]
    y = rows.loc[s.index, 'price_manwon']
    res = {'rows': int(len(rows)), 'in_scope_rows': int(len(s)),
           'in_scope_share': round(len(s) / max(len(rows), 1), 4),
           'complexes': int(rows.loc[s.index, 'aptSeq'].nunique()),
           'models': {k: metrics(y, s[k]) for k in ['candidate', 'baseline_rf', 'naive_complex_median']}}
    res['by_district'] = {str(c): {k: metrics(y[g.index], g[k]) for k in ['candidate', 'baseline_rf']}
                          for c, g in s.groupby(rows.loc[s.index, 'sggCd'].astype(str))}
    return res


def decide(res):
    if res['in_scope_rows'] < MIN_IN_SCOPE:
        return 'insufficient'
    c, b = res['models']['candidate'], res['models']['baseline_rf']
    return 'candidate_holds' if c['mape'] <= b['mape'] and c['within10'] >= b['within10'] else 'baseline_better'


def cmd_plan(_):
    if PLAN.exists():
        raise SystemExit(f'Plan already locked: {PLAN}')
    for name in ('october_access.json', 'provisional_october_access.json'):
        if (ROOT / 'reports/cheongju_candidate_20261111' / name).exists():
            raise SystemExit('October 2026 was already accessed; this plan can no longer be pre-registered.')
    plan = {
        'artifact_version': VERSION, 'recorded_at': now(), 'region_codes': REGIONS,
        'restricted_location_inputs_used': False,
        'training': {'contract_date_end_exclusive': str(TRAIN_END.date()), 'reference_gap_days': ex.GAP},
        'scope': 'own complex has >= 3 trades in [date-365, date-30)',
        'components': {k: {'anchor': a, 'features': c, 'learner': l, 'target': t}
                       for k, (a, c, l, t) in COMPONENTS.items()},
        'ensemble': 'arithmetic mean of available component prices',
        'baseline': {'anchor': BASELINE[0], 'features': BASELINE[1], 'learner': 'rf', 'target': 'ratio'},
        'selection_evidence': 'development folds 2025-07..2026-06 (12,223 in-scope trades): best location-free '
                              'pair of six; MAPE 5.33%, within10 86.8%. Those folds used an older feature cache '
                              'whose rel_floor lacked K-apt outside 43113; fit/serving use current public K-apt facts',
        'september_diagnostic': 'model trained < 2026-08-02; reported once, no reselection',
        'provisional_october': {'opens': str(PROVISIONAL_OPEN.date()), 'targets': 'trades reported by run day',
                                'once': True},
        'october_evaluation': {'opens': str(OCTOBER_OPEN.date()), 'once': True, 'final': True},
        'decision_rule': {'min_in_scope_rows': MIN_IN_SCOPE,
                          'candidate_holds': 'candidate mape <= baseline_rf mape AND within10 >= baseline_rf',
                          'baseline_better': 'otherwise', 'insufficient': 'fewer in-scope rows than minimum'},
        'inputs_sha256': input_hashes(), 'code_sha256': code_hashes(),
        'runtime': {'python': sys.version.split()[0], 'sklearn': sklearn.__version__,
                    'numpy': np.__version__, 'pandas': pd.__version__},
        'october_targets_read': False}
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n')
    REPORT.mkdir(parents=True, exist_ok=True)
    (REPORT / 'plan_lock.json').write_text(json.dumps(
        {'recorded_at': plan['recorded_at'], 'plan_sha256': sha(PLAN), 'recorded_before_fit': True,
         'october_targets_read': False}, indent=2) + '\n')
    print('plan locked', sha(PLAN))


def check_plan():
    lock = json.loads((REPORT / 'plan_lock.json').read_text())
    if sha(PLAN) != lock['plan_sha256']:
        raise SystemExit('Plan changed after lock')
    plan = json.loads(PLAN.read_text())
    if plan['inputs_sha256'] != input_hashes() or plan['code_sha256'] != code_hashes():
        raise SystemExit('Inputs or code differ from the locked plan')
    return plan


def fixture_digest(pred):
    return hashlib.sha256(pd.util.hash_pandas_object(pred.round(6), index=True).values.tobytes()).hexdigest()


def cmd_fit(_):
    check_plan()
    if (BUNDLE / 'model.joblib').exists():
        raise SystemExit('Bundle already exists; create a new version instead of overwriting')
    d = table()
    train = d[d.date < TRAIN_END]
    fitted = fit_components(train)
    BUNDLE.mkdir(mode=0o700, parents=True, exist_ok=True)
    joblib.dump({'version': VERSION, 'models': fitted, 'components': COMPONENTS, 'baseline': BASELINE,
                 'restricted_location_inputs_used': False}, BUNDLE / 'model.joblib')
    fixture = d[d.date >= '2026-09-01'].head(200)
    meta = {'version': VERSION, 'created_at': now(), 'plan_sha256': sha(PLAN),
            'bundle_sha256': sha(BUNDLE / 'model.joblib'), 'training_rows': int(len(train)),
            'training_rows_by_component': {k: int(train[a].notna().sum()) for k, (a, *_r) in all_specs().items()},
            'fixture_rows': int(len(fixture)), 'fixture_prediction_sha256': fixture_digest(predict(fitted, fixture)),
            'restricted_location_inputs_used': False, 'october_targets_read': False}
    (BUNDLE / 'metadata.json').write_text(json.dumps(meta, indent=2) + '\n')
    (REPORT / 'training.json').write_text(json.dumps(meta, indent=2) + '\n')
    print(json.dumps(meta, indent=2))


def cmd_reload(_):
    check_plan()
    meta = json.loads((BUNDLE / 'metadata.json').read_text())
    if sha(BUNDLE / 'model.joblib') != meta['bundle_sha256']:
        raise SystemExit('Bundle hash mismatch')
    bundle = joblib.load(BUNDLE / 'model.joblib')
    d = table()
    fixture = d[d.date >= '2026-09-01'].head(meta['fixture_rows'])
    result = {'checked_at': now(), 'fresh_process': True,
              'identical': fixture_digest(predict(bundle['models'], fixture)) == meta['fixture_prediction_sha256']}
    (REPORT / 'reload.json').write_text(json.dumps(result, indent=2) + '\n')
    print(result)
    if not result['identical']:
        raise SystemExit(1)


def cmd_september(_):
    check_plan()
    out = REPORT / 'september_diagnostic.json'
    if out.exists():
        raise SystemExit('September diagnostic already recorded for this version.')
    d = table()
    sept = d[(d.date >= '2026-09-01') & (d.date < '2026-10-01')]
    train = d[d.date < TRAIN_END - pd.Timedelta(days=ex.GAP)]
    res = score(sept, predict(fit_components(train), sept))
    res.update({'period': '2026-09', 'training_end_exclusive': '2026-08-02',
                'note': 'diagnostic only; September was used by earlier project models; no reselection'})
    out.write_text(json.dumps(res, indent=2) + '\n')
    print(json.dumps(res['models'], indent=2))


def query_rows(trades_dir, year, month):
    frames = [pd.read_csv(Path(trades_dir) / code / 'apt_trade_heungdeok_raw.csv', dtype=str,
                          keep_default_na=False, encoding='utf-8-sig') for code in REGIONS]
    raw = pd.concat(frames, ignore_index=True)
    raw = raw[raw.cdealType.eq('') & raw.dealYear.eq(str(year)) & raw.dealMonth.astype(int).eq(month)]
    raw = raw[~raw.drop(columns=['collected_at'], errors='ignore').duplicated(keep=False)]
    q = pd.DataFrame({'area': pd.to_numeric(raw.excluUseAr), 'floor': pd.to_numeric(raw.floor),
                      'built_year': pd.to_numeric(raw.buildYear),
                      'price_manwon': pd.to_numeric(raw.dealAmount.str.replace(',', '')),
                      'date': pd.to_datetime(dict(year=year, month=month, day=raw.dealDay.astype(int))),
                      'sggCd': raw.sggCd, 'umdCd': raw.umdCd, 'aptSeq': raw.aptSeq}).reset_index(drop=True)
    pool = load_trades()
    pool = pool[pool.date < pd.Timestamp(year=year, month=month, day=1)]
    q['month'] = q.date.dt.to_period('M')
    q['ppsm'] = q.price_manwon / q.area
    q['type_key'] = q.aptSeq + '|' + q.area.round(0).astype(int).astype(str)
    q = q.join(pd.read_csv(KAPT, index_col='aptSeq')[KAPT_COLUMNS], on='aptSeq')
    for c in RESTRICTED:
        q[c] = np.nan
    f = ex.features(q, pool, {})
    rows = pd.concat([q, f.drop(columns=[c for c in f if c in q])], axis=1)
    for c in ['floor', 'area', 'age', 'dong', 'sgg']:
        rows[c] = f[c]
    rows['rel_floor'] = rows.floor / rows.kapt_top_floor
    return rows


def run_october(trades_dir, opens, access_name, result_name, provisional):
    check_plan()
    if today() < opens:
        raise SystemExit(f'Opens {opens.date()}; refusing before reading any October target.')
    access = REPORT / access_name
    if access.exists():
        raise SystemExit('Already accessed for this version; it is scored once.')
    missing = [c for c in REGIONS if not (Path(trades_dir) / c / 'apt_trade_heungdeok_raw.csv').exists()]
    if missing:
        raise SystemExit(f'Missing collected regions: {missing}')
    access.write_text(json.dumps({'first_access_at': now(), 'trades_dir': str(trades_dir)}, indent=2) + '\n')
    rows = query_rows(trades_dir, 2026, 10)
    bundle = joblib.load(BUNDLE / 'model.joblib')
    res = score(rows, predict(bundle['models'], rows))
    res.update({'period': '2026-10', 'provisional': provisional, 'evaluated_at': now(),
                'plan_sha256': sha(PLAN), 'decision': decide(res)})
    (REPORT / result_name).write_text(json.dumps(res, indent=2) + '\n')
    print(json.dumps({'decision': res['decision'], 'in_scope_rows': res['in_scope_rows'], 'models': res['models']},
                     indent=2))


def cmd_collect(args):
    check_plan()
    if today() < PROVISIONAL_OPEN:
        raise SystemExit(f'Collection opens {PROVISIONAL_OPEN.date()}.')
    import getpass
    from collect_trade_data import collect
    key = os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('data.go.kr API key (hidden): ').strip()
    if not key:
        raise SystemExit('No key entered.')
    for code in REGIONS:
        out = Path(args.trades_dir) / code
        if not (out / 'apt_trade_heungdeok_raw.csv').exists():
            collect('202610', '202610', out, region=code, key=key)
    print('collected into', args.trades_dir)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('kapt-facts')
    for name in ['plan', 'fit', 'reload', 'september']:
        sub.add_parser(name)
    for name in ['collect', 'provisional', 'october']:
        p = sub.add_parser(name)
        default = 'final_20261130' if name == 'october' else 'provisional_20261123'
        p.add_argument('--trades-dir', type=Path, default=ROOT / f'.work/cheongju_october_{default}')
    args = parser.parse_args()
    if args.cmd == 'kapt-facts':
        print(len(build_kapt_facts()), 'complexes')
    elif args.cmd == 'provisional':
        run_october(args.trades_dir, PROVISIONAL_OPEN, 'provisional_october_access.json',
                    'provisional_october_evaluation.json', True)
    elif args.cmd == 'october':
        run_october(args.trades_dir, OCTOBER_OPEN, 'october_access.json', 'october_evaluation.json', False)
    else:
        {'plan': cmd_plan, 'fit': cmd_fit, 'reload': cmd_reload, 'september': cmd_september,
         'collect': cmd_collect}[args.cmd](args)
