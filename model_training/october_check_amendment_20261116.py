"""Amendment (2026-11-16): run the provisional October check on 2026-11-17 instead of 2026-11-23.

Why: the team needs the model decision earlier to finish the web before the 2026-11-30 presentation.
Recorded before any October 2026 trade was collected or read; the locked plans, models and decision
rules are not changed. Only the opening date of the one-time provisional check moves.

Known cost: on 11/17 trades contracted after about 10/18 are still inside the 30-day reporting
window, so more late reports are missing than on 11/23. The run reports the October row count
next to September's (694 rows, collected on 2026-11-09) so the completeness can be judged.
The final evaluations on/after 2026-11-30 are unchanged and remain final.

  plan     lock this amendment (refuses if October was already accessed)
  collect  collect 2026-10 trades for the four districts (opens 2026-11-17, API key hidden input)
  run      score both models once on the same collected folder (opens 2026-11-17)
"""
import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import cheongju_public_candidate_20261112 as public
import cheongju_provisional_october_20261112 as location

AMENDED_OPEN = pd.Timestamp('2026-11-17')
ROOT = public.ROOT
PLAN = ROOT / 'model_training/october_check_amendment_plan_20261116.json'
LOCK = ROOT / 'reports/cheongju_public_20261112/october_check_amendment_lock.json'
RESULT = ROOT / 'reports/cheongju_public_20261112/october_check_completeness.json'
TRADES_DIR = ROOT / '.work/cheongju_october_provisional_20261117'
SEPTEMBER_ROWS = 694  # non-cancelled 2026-09 rows in runtime/data/trades_cheongju.csv (collected 2026-11-09)
KST = ZoneInfo('Asia/Seoul')
ACCESS_FILES = [public.REPORT / 'provisional_october_access.json', public.REPORT / 'october_access.json',
                location.ACCESS, location.REPORT / 'october_access.json']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now():
    return datetime.now(KST).isoformat(timespec='seconds')


def today():
    return pd.Timestamp(datetime.now(KST).date())


def check_plan():
    lock = json.loads(LOCK.read_text())
    if sha(PLAN) != lock['plan_sha256']:
        raise SystemExit('Amendment changed after lock')
    plan = json.loads(PLAN.read_text())
    if plan['code_sha256'] != sha(__file__):
        raise SystemExit('Amendment script changed after lock')
    public.check_plan()
    location.check_plan()
    return plan


def require_open():
    if today() < AMENDED_OPEN:
        raise SystemExit(f'Amended provisional check opens {AMENDED_OPEN.date()}; refusing before any October access.')


def cmd_plan(_):
    if PLAN.exists():
        raise SystemExit(f'Amendment already locked: {PLAN}')
    if any(p.exists() for p in ACCESS_FILES) or TRADES_DIR.exists():
        raise SystemExit('October 2026 was already accessed or collected; the date can no longer be amended.')
    public.check_plan()
    location.check_plan()
    plan = {
        'amendment': 'provisional October check opens 2026-11-17 instead of 2026-11-23', 'recorded_at': now(),
        'reason': 'model decision needed earlier to finish the web before the 2026-11-30 presentation',
        'applies_to': {
            public.VERSION: {'plan_sha256': sha(public.PLAN), 'decision_rule': 'unchanged (see its plan)'},
            location.PROVISIONAL_VERSION: {'plan_sha256': sha(location.PLAN), 'decision_rule': 'unchanged (see its plan)'}},
        'unchanged': ['models and bundles', 'decision rules and minimum rows', 'one access per version',
                      'final October evaluations on/after 2026-11-30'],
        'completeness_report': {'october_rows_vs_september_rows': SEPTEMBER_ROWS,
                                'note': 'reported with the results; not part of the decision rule'},
        'trades_dir': str(TRADES_DIR.relative_to(ROOT)),
        'october_trades_collected_before_amendment': False,
        'code_sha256': sha(__file__)}
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n')
    LOCK.write_text(json.dumps({'recorded_at': plan['recorded_at'], 'plan_sha256': sha(PLAN),
                                'october_targets_read': False}, indent=2) + '\n')
    print('amendment locked', sha(PLAN))


def cmd_collect(_):
    check_plan()
    require_open()
    public.PROVISIONAL_OPEN = AMENDED_OPEN  # same collector; only the opening date is amended
    public.cmd_collect(argparse.Namespace(trades_dir=TRADES_DIR))


def cmd_run(_):
    check_plan()
    require_open()
    # Public model (the web model): its locked scorer, opened on the amended date.
    public.run_october(TRADES_DIR, AMENDED_OPEN, 'provisional_october_access.json',
                       'provisional_october_evaluation.json', True)
    # Location model: its locked provisional scorer, opened on the amended date.
    location.OPENS = AMENDED_OPEN
    location.cmd_run(argparse.Namespace(trades_dir=TRADES_DIR))
    frames = [pd.read_csv(TRADES_DIR / c / 'apt_trade_heungdeok_raw.csv', dtype=str, keep_default_na=False,
                          encoding='utf-8-sig') for c in public.REGIONS]
    raw = pd.concat(frames, ignore_index=True)
    october = raw[raw.cdealType.eq('') & raw.dealYear.eq('2026') & raw.dealMonth.astype(int).eq(10)]
    result = {'run_at': now(), 'october_rows_non_cancelled': int(len(october)),
              'september_rows_reference': SEPTEMBER_ROWS,
              'ratio_to_september': round(len(october) / SEPTEMBER_ROWS, 3),
              'october_rows_by_contract_half': {
                  'day_1_15': int(october.dealDay.astype(int).le(15).sum()),
                  'day_16_31': int(october.dealDay.astype(int).gt(15).sum())},
              'note': 'late reports for late-October contracts are expected to be missing on this date'}
    RESULT.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    for name in ['plan', 'collect', 'run']:
        sub.add_parser(name)
    args = parser.parse_args()
    {'plan': cmd_plan, 'collect': cmd_collect, 'run': cmd_run}[args.cmd](args)
