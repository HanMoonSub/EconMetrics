"""Offline duplicate source review. Full groups stay local; only aggregates publish."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from duplicate_trade_review import review
from prepare_history_dataset import verify_collection
from trade_snapshot_pipeline import verify_dataset
import trade_snapshot_store as snapshots

ROOT = Path(__file__).resolve().parents[1]
DATASET = '827efab95f1a472294cc4cfb40ae664e'
POLICY = 'model_training/duplicate_review_policy_20261103.json'
REPORT = 'reports/duplicate_review_20261103'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def run(root=ROOT):
    root = Path(root)
    target = root / REPORT / 'validation.json'
    local = root / '.work/duplicate_review_20261103'
    if target.exists() or local.exists():
        raise ValueError('Review exists; preserve it and use a new version')
    policy = json.loads((root / POLICY).read_text())
    if (policy['policy_id'] != 'source-identical-trade-review-20261103'
            or policy['noncancelled_identical_group_decision'] != 'retain_originals_and_quarantine_all_occurrences'
            or set(policy['ignore_only_provenance']) != {'source_month', 'collected_at', 'snapshot_id'}
            or policy['comparison'] != 'all_received_api_fields_union_blank_fill_strip_strings'
            or policy['source_position_must_be_unique'] is not True
            or policy['one_snapshot_per_contract_month'] is not True
            or policy['cancelled_group_decision'] != 'retain_originals_and_account_outside_model_inputs'
            or any(policy[key] is not False for key in ['collapse_to_one_record', 'delete_source_rows',
                 'coarse_key_can_authorize_deduplication', 'previous_snapshot_repetition_proves_transaction_identity',
                 'automatic_release', 'change_frozen_model_or_evaluation_policy', 'train_score_or_activate_model'])):
        raise ValueError('Unsupported duplicate handling policy')
    store = root / '.work/trade_snapshots'
    datasets = root / '.work/trade_snapshot_datasets'
    prepared = verify_dataset(store, datasets, DATASET)
    folder = datasets / DATASET
    source_files = [folder / 'manifest.json', folder / 'COMMITTED.json', folder / 'raw.csv',
                    folder / 'data/apt_trade_heungdeok_clean.csv', folder / 'data/apt_trade_heungdeok_cancelled.csv']
    occurrences = []
    for source in prepared['sources']:
        version = snapshots._folder(store, source['snapshot_id'])
        manifest = json.loads((version / 'manifest.json').read_text())
        source_files += [version / 'manifest.json', version / 'COMMITTED.json', version / 'attempt.json']
        for page in manifest['pages']:
            path = version / page['file']; source_files.append(path)
            xml = ET.fromstring(path.read_bytes())
            for index, item in enumerate(xml.findall('.//items/item'), 1):
                row = {child.tag: (child.text or '').strip() for child in item}
                occurrences.append({'row': row, 'source_csv_row': str(len(occurrences) + 2),
                    'snapshot_id': source['snapshot_id'], 'source_month': source['month'],
                    'page': page['file'], 'item_index': index})
    raw = read_csv(folder / 'raw.csv')
    if len(raw) != len(occurrences):
        raise ValueError('Source occurrence count mismatch')
    for row, item in zip(raw, occurrences):
        expected = {**item['row'], 'source_month': item['source_month'], 'snapshot_id': item['snapshot_id'],
                    'collected_at': row['collected_at']}
        if row != {key: expected.get(key, '') for key in row}:
            raise ValueError('Source XML order/values differ from raw CSV')
    old_folder = root / '.work/trade-history-20261031/collection'
    manifest, _, pages = verify_collection(old_folder, {'region_code': '43113',
        'collection_start_month': '202401', 'collection_end_month': '202609'})
    recorded = json.loads((root / 'reports/history_expansion_20261031/collection_validation.json').read_text())
    if (pages != recorded['xml_pages_sha256'] or digest(old_folder / manifest['raw_csv']) != recorded['source_sha256']):
        raise ValueError('Previous source differs from original collection evidence')
    previous = read_csv(old_folder / manifest['raw_csv'])
    source_files += [old_folder / manifest['raw_csv'], old_folder / 'collection_manifest.json',
                     old_folder / 'monthly_summary.csv'] + sorted((old_folder / 'raw_xml').glob('*.xml'))
    summary, groups, flagged = review(occurrences, previous)
    clean = read_csv(folder / 'data/apt_trade_heungdeok_clean.csv')
    marked = {row['source_csv_row'] for row in clean if row['identical_raw_row_flag'] == '1'}
    inventory_dir = root / '.work/model_input_review' / DATASET
    decisions = json.loads((inventory_dir / 'row_review.json').read_text())
    quarantined = {row['source_csv_row'] for row in decisions if 'identical_rows_require_review' in row['blocking_reasons']}
    if flagged != marked or flagged != quarantined or len(flagged) != 65:
        raise ValueError('Source flags or current input quarantine disagree')
    source_files += [inventory_dir / name for name in ['inventory.json', 'row_review.json', 'COMMITTED.json']]
    before = {str(path.relative_to(root)): digest(path) for path in source_files}
    protected_plan = json.loads((root / 'model_training/reference_update_protocol_20261103.json').read_text())
    protected = {name: digest(root / name) for name in protected_plan['protected_files']}
    if any(value != protected_plan['inputs_sha256'][name] for name, value in protected.items()):
        raise ValueError('Protected model/policy changed')
    local.mkdir(parents=True, exist_ok=False)
    snapshots._write_new(local / 'group_review.json', snapshots._json_bytes(groups))
    snapshots._write_new(local / 'source_bindings.json', snapshots._json_bytes(before))
    if before != {name: digest(root / name) for name in before}:
        raise ValueError('Sources changed during review')
    verify_dataset(store, datasets, DATASET)
    _, _, checked_pages = verify_collection(old_folder, {'region_code': '43113',
        'collection_start_month': '202401', 'collection_end_month': '202609'})
    if checked_pages != pages or digest(old_folder / manifest['raw_csv']) != recorded['source_sha256']:
        raise ValueError('Previous collection changed during review')
    if (root / 'outputs/final_evaluation_20261103/target_access.json').exists():
        raise ValueError('October access record present; stop this development-only review')
    result = {'checked_on': '2026-11-03', 'dataset_id': DATASET, 'policy_id': policy['policy_id'],
        'summary': summary, 'source_xml_positions_reconciled_with_raw_csv': len(raw),
        'previous_xml_pages_verified': len(pages), 'previous_raw_rows': len(previous),
        'source_flags_and_existing_input_quarantine_match': True,
        'source_field_names': sorted(groups[0]['reported_values']) if groups else [],
        'transaction_identifier_documentation_or_provider_confirmation_obtained': False,
        'unit_number_or_provider_transaction_identity_proven': False,
        'current_input_inventory_changed': False, 'model_trained_scored_or_activated': False,
        'actual_october_targets_read': False, 'restricted_inputs_read': False,
        'group_details_local_only': '.work/duplicate_review_20261103/group_review.json',
        'group_review_sha256': digest(local / 'group_review.json'),
        'source_bindings_sha256': digest(local / 'source_bindings.json'),
        'policy_sha256': digest(root / POLICY), 'protected_files_sha256': protected,
        'implementation_sha256': {name: digest(root / name) for name in [
            'model_training/duplicate_trade_review.py', 'model_training/review_duplicate_trades.py']}}
    target.parent.mkdir(parents=True, exist_ok=True)
    snapshots._write_new(target, snapshots._json_bytes(result))
    print(json.dumps({'policy_id': policy['policy_id'], 'summary': summary}, ensure_ascii=False))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); parser.parse_args()
    try:
        run()
    except (ValueError, KeyError, TypeError, OSError, RuntimeError):
        raise SystemExit('중복 검토 중단: 원본 위치·해시·격리 판정을 확인하세요. 실제 행·가격은 출력하지 않습니다.') from None
