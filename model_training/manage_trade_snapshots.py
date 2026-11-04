"""Manual local snapshot collection, validation, version selection and comparison."""
import argparse
import getpass
import json
import os
from pathlib import Path

from trade_snapshot_store import (collect_month, compare_versions, preflight_month,
                                  select_versions, verify_snapshot, load_selection)

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / '.work/trade_snapshots'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    collect = commands.add_parser('collect')
    collect.add_argument('--month', required=True)
    verify = commands.add_parser('verify')
    verify.add_argument('--version', required=True)
    select = commands.add_parser('select')
    select.add_argument('--as-of', required=True)
    select.add_argument('--months', nargs='+', required=True)
    diff = commands.add_parser('diff')
    diff.add_argument('--before', required=True)
    diff.add_argument('--after', required=True)
    receipt = commands.add_parser('verify-receipt')
    receipt.add_argument('--receipt', required=True)
    args = parser.parse_args()
    try:
        if args.command == 'collect':
            preflight_month(args.month)  # Before credential lookup/prompt.
            key = os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('공공데이터 API 인증키(숨김 입력): ').strip()
            result = collect_month(STORE, args.month, key)
        elif args.command == 'verify':
            manifest, _ = verify_snapshot(STORE, args.version)
            result = {key: manifest[key] for key in ('snapshot_id', 'month', 'raw_rows', 'available_from_date')}
        elif args.command == 'select':
            result = select_versions(STORE, args.as_of, args.months)
        elif args.command == 'diff':
            result = compare_versions(STORE, args.before, args.after)
        else:
            result, _ = load_selection(STORE, args.receipt)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError):
        parser.exit(1, '스냅샷 작업 중단: 조건·무결성·사용 가능 시점을 확인하세요. 원본 행과 인증키는 출력하지 않습니다.\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
