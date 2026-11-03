"""Manual batch collection and source-bound preparation, with no model fitting."""
import argparse
import getpass
import json
import os
from pathlib import Path

import trade_snapshot_store as snapshots
from trade_snapshot_pipeline import (collect_batch, load_batch, month_range,
                                     plan_batch, prepare_dataset, verify_dataset)

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / '.work/trade_snapshots'
DATASETS = ROOT / '.work/trade_snapshot_datasets'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('plan', 'collect-range', 'select-prepare'):
        command = commands.add_parser(name)
        command.add_argument('--start', required=True)
        command.add_argument('--end', required=True)
        if name == 'select-prepare':
            command.add_argument('--as-of', required=True)
    prepare = commands.add_parser('prepare-batch')
    prepare.add_argument('--batch', required=True)
    verify = commands.add_parser('verify-dataset')
    verify.add_argument('--dataset', required=True)
    verify.add_argument('--require-selection', action='store_true')
    args = parser.parse_args()
    try:
        if args.command in ('plan', 'collect-range'):
            plan = plan_batch(STORE, args.start, args.end)
            if args.command == 'plan':
                result = plan
            else:
                key = None
                if plan['to_collect']:
                    key = os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('공공데이터 API 인증키(숨김 입력): ').strip()
                result = collect_batch(STORE, args.start, args.end, key)
        elif args.command == 'prepare-batch':
            batch = load_batch(STORE, args.batch)
            result = prepare_dataset(STORE, DATASETS, versions=[item['snapshot_id'] for item in batch['versions']])
        elif args.command == 'select-prepare':
            months = month_range(args.start, args.end)
            receipt = snapshots.select_versions(STORE, args.as_of, months)
            result = prepare_dataset(STORE, DATASETS, receipt_id=receipt['receipt_id'])
        else:
            result = verify_dataset(STORE, DATASETS, args.dataset, args.require_selection)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, ArithmeticError):
        parser.exit(1, '파이프라인 중단: 기간·수집 완전성·버전·전처리 조건을 확인하세요. 인증키와 원본 행은 출력하지 않습니다.\n')
    if args.command == 'plan':
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(json.dumps({name: result[name] for name in (
            'batch_id', 'dataset_id', 'complete', 'new_months_collected', 'raw_rows',
            'usage', 'available_from_date', 'accounting', 'model_fitted', 'model_activated') if name in result},
            ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
