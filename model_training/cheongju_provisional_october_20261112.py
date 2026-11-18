"""Provisional October check of cheongju-ensemble-20261111-v1 for the 2026-11-30 presentation.

Why: the locked October evaluation opens 2026-11-30, the presentation day. This separate plan,
written on 2026-11-12 before any October 2026 trade was collected or read, allows one earlier
scoring on 2026-11-23 with the trades reported by then. The model, its inputs and the original
plan are not changed; the original 11-30 evaluation still runs and remains the final result.

  plan     write and lock this provisional plan (refuses if any October access already exists)
  collect  collect 2026-10 trades for the four Cheongju districts (refuses before 2026-11-23)
  run      score once on the collected October trades (refuses before 2026-11-23, and twice)

Decision rule (fixed here, applied mechanically in `run`):
  * fewer than MIN_IN_SCOPE in-scope trades  -> 'insufficient': keep the current web model.
  * candidate MAPE <= baseline_rf MAPE and candidate within-10% >= baseline_rf within-10%
                                             -> 'use_candidate_for_presentation'
  * otherwise                                -> 'keep_current_style_model'
The 11-30 evaluation confirms or overturns this; the model is never refit on October.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ.setdefault('EXP_DATA', 'cheongju')

import pandas as pd  # noqa: E402

import cheongju_candidate_20261111 as base  # noqa: E402

PROVISIONAL_VERSION = 'cheongju-ensemble-20261111-v1-provisional-oct-20261123'
OPENS = pd.Timestamp('2026-11-23')
MIN_IN_SCOPE = 150
REGIONS = ['43111', '43112', '43113', '43114']
KST = ZoneInfo('Asia/Seoul')
ROOT = base.ROOT

def recorded_dir(path):
    """Repo-relative path for access records, so no home-directory path is committed."""
    path = Path(path).resolve()
    return str(path.relative_to(ROOT.resolve())) if path.is_relative_to(ROOT.resolve()) else path.name

PLAN = ROOT / 'model_training/cheongju_provisional_october_plan_20261112.json'
REPORT = base.REPORT
LOCK = REPORT / 'provisional_october_plan_lock.json'
ACCESS = REPORT / 'provisional_october_access.json'
RESULT = REPORT / 'provisional_october_evaluation.json'
DEFAULT_TRADES_DIR = ROOT / '.work/cheongju_october_provisional'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now():
    return datetime.now(KST).isoformat(timespec='seconds')


def today():
    return pd.Timestamp(datetime.now(KST).date())


def require_open():
    if today() < OPENS:
        raise SystemExit(f'Provisional October check opens {OPENS.date()}; refusing before any October access.')


def decide(res):
    if res['in_scope_rows'] < MIN_IN_SCOPE:
        return 'insufficient'
    c, b = res['models']['candidate'], res['models']['baseline_rf']
    if c['mape'] <= b['mape'] and c['within10'] >= b['within10']:
        return 'use_candidate_for_presentation'
    return 'keep_current_style_model'


def cmd_plan(_):
    if PLAN.exists():
        raise SystemExit(f'Provisional plan already locked: {PLAN}')
    if ACCESS.exists() or (REPORT / 'october_access.json').exists():
        raise SystemExit('October was already accessed; a provisional plan can no longer be pre-registered.')
    base.check_plan()
    meta = json.loads((base.BUNDLE / 'metadata.json').read_text())
    plan = {
        'provisional_version': PROVISIONAL_VERSION, 'recorded_at': now(),
        'model_version': base.VERSION,
        'base_plan_sha256': sha(base.PLAN), 'bundle_sha256': meta['bundle_sha256'],
        'reason': 'final October evaluation opens 2026-11-30, the presentation day',
        'opens': str(OPENS.date()), 'month': '2026-10', 'regions': REGIONS,
        'targets': 'non-cancelled 2026-10 trades reported by the collection day; late reports are missing',
        'scoring': 'same query_rows/predict/score as the base plan; one access only',
        'compare': ['candidate', 'baseline_rf', 'naive_complex_median'],
        'decision_rule': {
            'min_in_scope_rows': MIN_IN_SCOPE,
            'insufficient': 'in_scope_rows < min -> keep the current web model',
            'use_candidate_for_presentation': 'candidate mape <= baseline_rf mape AND candidate within10 >= baseline_rf within10',
            'keep_current_style_model': 'otherwise'},
        'final_evaluation': 'base plan october command on/after 2026-11-30 is unchanged and remains final; '
                            'it will no longer be a first look at October, which is reported with it',
        'no_refit_on_october': True, 'october_trades_collected_before_plan': False,
        'code_sha256': {'cheongju_provisional_october_20261112.py': sha(__file__)},
        'serving_changed': False}
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n')
    REPORT.mkdir(parents=True, exist_ok=True)
    LOCK.write_text(json.dumps({'recorded_at': plan['recorded_at'], 'plan_sha256': sha(PLAN),
                                'october_targets_read': False}, indent=2) + '\n')
    print('provisional plan locked', sha(PLAN))


def check_plan():
    lock = json.loads(LOCK.read_text())
    if sha(PLAN) != lock['plan_sha256']:
        raise SystemExit('Provisional plan changed after lock')
    plan = json.loads(PLAN.read_text())
    if plan['code_sha256']['cheongju_provisional_october_20261112.py'] != sha(__file__):
        raise SystemExit('Provisional script changed after lock')
    if plan['base_plan_sha256'] != sha(base.PLAN):
        raise SystemExit('Base plan changed')
    base.check_plan()
    if sha(base.BUNDLE / 'model.joblib') != plan['bundle_sha256']:
        raise SystemExit('Model bundle differs from the locked plan')
    return plan


def cmd_collect(args):
    check_plan()
    require_open()
    import getpass
    from collect_trade_data import collect
    key = os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('data.go.kr API key (hidden): ').strip()
    if not key:
        raise SystemExit('No key entered.')
    for code in REGIONS:
        out = Path(args.trades_dir) / code
        if (out / 'apt_trade_heungdeok_raw.csv').exists():
            print(f'{code}: already collected, skipping')
            continue
        collect('202610', '202610', out, region=code, key=key)
    print('collected into', args.trades_dir)


def cmd_run(args):
    check_plan()
    require_open()
    if ACCESS.exists():
        raise SystemExit('Provisional October check already ran; it is scored once.')
    missing = [c for c in REGIONS if not (Path(args.trades_dir) / c / 'apt_trade_heungdeok_raw.csv').exists()]
    if missing:
        raise SystemExit(f'Missing collected regions: {missing}')
    ACCESS.write_text(json.dumps({'first_access_at': now(), 'trades_dir': recorded_dir(args.trades_dir)}, indent=2) + '\n')
    rows = base.query_rows(args.trades_dir, 2026, 10)
    bundle = base.joblib.load(base.BUNDLE / 'model.joblib')
    res = base.score(rows, base.predict(bundle['models'], rows))
    res.update({'period': '2026-10', 'provisional': True, 'evaluated_at': now(),
                'plan_sha256': sha(PLAN), 'decision': decide(res),
                'note': 'trades reported by the collection day only; final result is the 11-30 evaluation'})
    RESULT.write_text(json.dumps(res, indent=2) + '\n')
    print(json.dumps({'decision': res['decision'], 'in_scope_rows': res['in_scope_rows'],
                      'models': res['models']}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('plan')
    for name in ['collect', 'run']:
        p = sub.add_parser(name)
        p.add_argument('--trades-dir', type=Path, default=DEFAULT_TRADES_DIR)
    args = parser.parse_args()
    {'plan': cmd_plan, 'collect': cmd_collect, 'run': cmd_run}[args.cmd](args)
