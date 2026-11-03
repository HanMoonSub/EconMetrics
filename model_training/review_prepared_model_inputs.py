"""Build a local API input-review inventory from verified prepared data; never fit."""
import argparse
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.model_input_contract import CONTRACT, POLICY, LOCK, CATALOG, rules, review_rows, sha256
from trade_snapshot_pipeline import verify_dataset
import trade_snapshot_store as snapshots


def build(dataset_id, root=ROOT):
    root = Path(root)
    store = root / '.work/trade_snapshots'
    datasets = root / '.work/trade_snapshot_datasets'
    prepared = verify_dataset(store, datasets, dataset_id)
    policy, items = rules(root)
    folder = datasets / dataset_id
    with (folder / 'data/apt_trade_heungdeok_clean.csv').open(encoding='utf-8-sig', newline='') as stream:
        summary, reference, decisions = review_rows(list(csv.DictReader(stream)), policy, items)
    names = [POLICY, LOCK, CATALOG, 'backend/model_input_contract.py',
             'model_training/review_prepared_model_inputs.py']
    names += [str(path.relative_to(root)) for path in folder.rglob('*') if path.is_file()]
    names += list(prepared['implementation_sha256'])
    for source in prepared['sources']:
        source_dir = store / 'versions' / source['snapshot_id']
        names += [str(path.relative_to(root)) for path in source_dir.iterdir() if path.is_file()]
    if prepared['selection']:
        names.append('.work/trade_snapshots/selection_receipts/' + prepared['selection']['receipt_id'] + '.json')
    bindings = {name: sha256(root / name) for name in sorted(set(names))}
    inventory = {'contract_id': CONTRACT, 'dataset_id': dataset_id, 'policy_id': policy['policy_id'],
                 'built_at': snapshots.now_seoul().isoformat(), 'available_from_date': prepared['available_from_date'],
                 'source_months': [item['month'] for item in prepared['sources']],
                 'selection': prepared['selection'], 'summary': summary, 'reference_dates': reference,
                 'price_available': False, 'model_fitted': False, 'model_activated': False,
                 'inputs_sha256': bindings}
    output = root / '.work/model_input_review' / dataset_id
    output.mkdir(parents=True, exist_ok=False)
    snapshots._write_new(output / 'inventory.json', snapshots._json_bytes(inventory))
    snapshots._write_new(output / 'row_review.json', snapshots._json_bytes(decisions))
    if bindings != {name: sha256(root / name) for name in bindings}:
        raise ValueError('Input source changed during review')
    snapshots._write_new(output / 'COMMITTED.json', snapshots._json_bytes({'inventory_sha256': sha256(output / 'inventory.json')}))
    return inventory


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', required=True)
    args = parser.parse_args()
    try:
        record = build(args.dataset)
    except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError):
        parser.exit(1, '모델 입력 검토 중단: 자료 버전·식별·무결성을 확인하세요. 원본과 가격은 출력하지 않습니다.\n')
    print(json.dumps({'contract_id': CONTRACT, 'dataset_id': record['dataset_id'],
                      'summary': record['summary'], 'candidate_price_available': False}, ensure_ascii=False))
