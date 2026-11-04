"""Immutable, local research input bundles; no model loading, fitting or prices.

Consumers must supply an externally pinned manifest digest and input version.
This is a data contract for a future candidate, not a binding to existing weights.
"""
import argparse
import csv
from datetime import date
from decimal import Decimal
import io
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.model_input_contract import PreparedInputReview, review_rows, sha256
from prepare_public_road_attributes import road_code
from trade_snapshot_pipeline import verify_dataset
from trade_snapshot_store import _json_bytes, _write_new, now_seoul

PLAN = 'model_training/versioned_model_data_plan_20261103.json'
IMPLEMENTATION = 'model_training/versioned_model_data.py'
DUPLICATE_POLICY = 'model_training/duplicate_review_policy_20261103.json'
DUPLICATE_REPORT = 'reports/duplicate_review_20261103/validation.json'
DUPLICATE_AUDIT = 'reports/duplicate_review_20261103/independent_checks.json'
COLUMNS = ['source_csv_row', 'snapshot_id', 'source_month', 'contract_date',
           'aptSeq', 'sggCd', 'dong_code', 'area', 'floor', 'built_year',
           'price_manwon', 'public_road_code']
CONTRACT = 'quarantined-public-trade-model-data-v1'


def safe_path(root, name):
    root, relative = Path(root).resolve(), Path(name)
    if relative.is_absolute() or '..' in relative.parts or not relative.parts:
        raise ValueError('Unsafe bundle path')
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError('Linked bundle input')
    if not current.resolve().is_relative_to(root):
        raise ValueError('Bundle path escaped root')
    return current


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def csv_bytes(rows):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8')


def partition(rows, policy, items):
    summary, _, decisions = review_rows(rows, policy, items)
    admitted = {r['source_csv_row'] for r in decisions if not r['blocking_reasons']}
    reference = []
    for row in rows:
        if row['source_csv_row'] not in admitted:
            continue
        for key in ('floor', 'built_year'):
            if Decimal(row[key]) != int(Decimal(row[key])):
                raise ValueError('Nonintegral model input')
        value = {key: row[key] for key in COLUMNS if key not in ('dong_code', 'public_road_code')}
        value['dong_code'] = row['sggCd'] + row['umdCd']
        value['public_road_code'] = road_code(row)
        reference.append(value)
    training = [r for r in reference if r['contract_date'] < policy['reference']['training_end_exclusive']]
    if not training or not reference:
        raise ValueError('Empty model input partition')
    summary = dict(summary, training_rows=len(training), reference_rows=len(reference),
                   reference_only_rows=len(reference) - len(training),
                   provided_public_road_rows=sum(bool(r['public_road_code']) for r in reference),
                   missing_public_road_rows=sum(not r['public_road_code'] for r in reference),
                   reference_apartment_ids=len({r['aptSeq'] for r in reference}))
    return training, reference, summary


def source_context(root, dataset_id):
    if not re.fullmatch(r'[0-9a-f]{32}', dataset_id):
        raise ValueError('Invalid dataset ID')
    root = Path(root).resolve()
    plan = json.loads(safe_path(root, PLAN).read_text())
    if (plan['contract_id'] != CONTRACT or plan['dataset_id'] != dataset_id
            or plan['model_fitted'] is not False or plan['serving_enabled'] is not False
            or plan['october_targets_allowed'] is not False):
        raise ValueError('Unexpected data plan')
    folder = safe_path(root, '.work/trade_snapshot_datasets/' + dataset_id)
    prepared = verify_dataset(root / '.work/trade_snapshots', folder.parent, dataset_id)
    review_folder = safe_path(root, '.work/model_input_review/' + dataset_id)
    review = PreparedInputReview(review_folder, root)
    if plan['reference'] != review.policy['reference']:
        raise ValueError('Model partition differs from input-review policy')
    duplicate_policy = json.loads(safe_path(root, DUPLICATE_POLICY).read_text())
    evidence = json.loads(safe_path(root, DUPLICATE_REPORT).read_text())
    audit = json.loads(safe_path(root, DUPLICATE_AUDIT).read_text())
    if (evidence['dataset_id'] != dataset_id
            or evidence['policy_sha256'] != sha256(root / DUPLICATE_POLICY)
            or duplicate_policy['noncancelled_identical_group_decision'] != 'retain_originals_and_quarantine_all_occurrences'
            or duplicate_policy['automatic_release'] is not False
            or audit['all_sql_counts_match'] is not True
            or audit['all_ledger_xml_positions_match'] is not True):
        raise ValueError('Duplicate review not confirmed')
    ledger = '.work/duplicate_review_20261103/group_review.json'
    source_bindings = '.work/duplicate_review_20261103/source_bindings.json'
    if (sha256(safe_path(root, ledger)) != evidence['group_review_sha256']
            or sha256(safe_path(root, source_bindings)) != evidence['source_bindings_sha256']):
        raise ValueError('Duplicate evidence changed')
    rows = read_csv(folder / 'data/apt_trade_heungdeok_clean.csv')
    training, reference, summary = partition(rows, review.policy, review.items)
    if (summary['reason_counts'].get('identical_rows_require_review', 0)
            != evidence['summary']['clean_flagged_occurrences']):
        raise ValueError('Duplicate quarantine mismatch')
    _, _, decisions = review_rows(rows, review.policy, review.items)
    if decisions != json.loads((review_folder / 'row_review.json').read_text()):
        raise ValueError('Row review changed')
    names = set(review.record['inputs_sha256'])
    names.update([PLAN, IMPLEMENTATION, DUPLICATE_POLICY, DUPLICATE_REPORT, DUPLICATE_AUDIT,
                  ledger, source_bindings, 'model_training/prepare_public_road_attributes.py'])
    names.update(str(p.relative_to(root)) for p in review_folder.iterdir() if p.is_file())
    bindings = {name: sha256(safe_path(root, name)) for name in sorted(names)}
    return plan, prepared, review, training, reference, summary, bindings


def build(root=ROOT):
    root = Path(root).resolve()
    plan = json.loads((root / PLAN).read_text())
    plan, prepared, _, training, reference, summary, bindings = source_context(root, plan['dataset_id'])
    output = safe_path(root, '.work/versioned_model_data/' + plan['dataset_id'])
    output.mkdir(parents=True, exist_ok=False)
    for name, rows in [('training.csv', training), ('reference.csv', reference)]:
        _write_new(output / name, csv_bytes(rows))
    manifest = {'contract_id': CONTRACT, 'input_version': plan['input_version'],
                'dataset_id': plan['dataset_id'], 'built_at': now_seoul().isoformat(),
                'mode': 'offline_preparation_only', 'model_fitted': False, 'serving_enabled': False,
                'available_from_date': prepared['available_from_date'], 'selection': prepared['selection'],
                'summary': summary, 'reference': plan['reference'], 'inputs_sha256': bindings,
                'files_sha256': {name: sha256(output / name) for name in ['training.csv', 'reference.csv']}}
    _write_new(output / 'manifest.json', _json_bytes(manifest))
    if bindings != {name: sha256(safe_path(root, name)) for name in bindings}:
        raise ValueError('Source changed during bundle preparation')
    _write_new(output / 'COMMITTED.json', _json_bytes({'manifest_sha256': sha256(output / 'manifest.json')}))
    return manifest


def check_binding(manifest, actual_sha256, expected):
    # The caller must pin all three fields before consuming data. No default to
    # the observed version and no compatibility claim for old frozen weights.
    if (set(expected) != {'contract_id', 'input_version', 'manifest_sha256'}
            or expected['contract_id'] != CONTRACT
            or expected['input_version'] != manifest['input_version']
            or expected['manifest_sha256'] != actual_sha256):
        raise ValueError('Consumer input binding mismatch')


class InputUnavailable(ValueError):
    def __init__(self, checks):
        super().__init__('Reference input unavailable; no model called')
        self.checks = checks


class ModelDataBundle:
    def __init__(self, dataset_id, expected, root=ROOT):
        self.root = Path(root).resolve()
        if not re.fullmatch(r'[0-9a-f]{32}', dataset_id):
            raise ValueError('Invalid dataset ID')
        self.folder = safe_path(self.root, '.work/versioned_model_data/' + dataset_id)
        manifest_path = safe_path(self.root, str((self.folder / 'manifest.json').relative_to(self.root)))
        self.manifest = json.loads(manifest_path.read_text())
        self.digest = sha256(manifest_path)
        check_binding(self.manifest, self.digest, expected)
        marker = json.loads(safe_path(self.root, str((self.folder / 'COMMITTED.json').relative_to(self.root))).read_text())
        if marker != {'manifest_sha256': self.digest}:
            raise ValueError('Incomplete model data bundle')
        plan, prepared, self.review, training, reference, summary, bindings = source_context(self.root, dataset_id)
        m = self.manifest
        if (m['dataset_id'] != dataset_id or m['contract_id'] != CONTRACT
                or m['input_version'] != plan['input_version'] or m['reference'] != plan['reference']
                or m['mode'] != 'offline_preparation_only' or m['model_fitted'] is not False
                or m['serving_enabled'] is not False or m['summary'] != summary
                or m['inputs_sha256'] != bindings or m['selection'] != prepared['selection']
                or m['available_from_date'] != prepared['available_from_date']
                or set(m['files_sha256']) != {'training.csv', 'reference.csv'}):
            raise ValueError('Model data provenance mismatch')
        for name, rows in [('training.csv', training), ('reference.csv', reference)]:
            path = safe_path(self.root, str((self.folder / name).relative_to(self.root)))
            if sha256(path) != m['files_sha256'][name] or path.read_bytes() != csv_bytes(rows):
                raise ValueError('Model rows differ from verified source')
        self._training, self._reference = training, reference

    @staticmethod
    def frame(rows):
        import pandas as pd
        frame = pd.DataFrame(rows, columns=COLUMNS)
        frame['contract_date'] = pd.to_datetime(frame['contract_date'], format='%Y-%m-%d')
        for key in ('area', 'price_manwon'):
            frame[key] = pd.to_numeric(frame[key], errors='raise')
        for key in ('floor', 'built_year'):
            frame[key] = pd.to_numeric(frame[key], errors='raise').astype('int64')
        return frame

    def offline_training_inputs(self):
        """Return separate copies for fit and its feature history; both training-only.

        These are retrospective research inputs. This does not prove publication
        vintages and does not authorize serving or change the final evaluation.
        """
        return self.frame(self._training), self.frame(self._training)

    def reference_for(self, request):
        checks = self.review.check(request)
        if not checks['input_checks_passed']:
            raise InputUnavailable(checks)
        return self.frame(window_rows(self._reference, checks)), checks


def window_rows(rows, checks):
    lower, upper = checks['reference_start_inclusive'], checks['reference_end_exclusive']
    # Validate canonical boundaries before lexical comparisons.
    if any(date.fromisoformat(day).isoformat() != day for day in (lower, upper)) or lower >= upper:
        raise ValueError('Invalid reference window')
    return [row for row in rows if lower <= row['contract_date'] < upper]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['build', 'verify'])
    parser.add_argument('--manifest-sha256')
    args = parser.parse_args()
    try:
        if args.command == 'build':
            result = build()
        else:
            plan = json.loads((ROOT / PLAN).read_text())
            result = ModelDataBundle(plan['dataset_id'], {'contract_id': CONTRACT,
                'input_version': plan['input_version'], 'manifest_sha256': args.manifest_sha256}).manifest
        print(json.dumps({'contract_id': CONTRACT, 'dataset_id': result['dataset_id'],
                          'manifest_sha256': sha256(ROOT / '.work/versioned_model_data' / result['dataset_id'] / 'manifest.json'),
                          'summary': result['summary'], 'model_fitted': False, 'serving_enabled': False}))
    except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError):
        parser.exit(1, '모델 자료 연결 중단: 입력 버전·원본 무결성·격리 규칙을 확인하세요.\n')
