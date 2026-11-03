"""Fit a separately versioned research candidate against pinned reviewed data.

No HTTP import, target collection, accuracy scoring or serving activation.
Only repository-created local joblib files whose published hashes match may load.
"""
import argparse
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from frozen_candidate import (feature_frame, fit_split, predict_prepared, runtime,
                             verify_plan as verify_original_plan)
from segmented_trade_models import with_anchors
from trade_snapshot_store import _json_bytes, _write_new, now_seoul
from versioned_model_data import ModelDataBundle, safe_path, sha256

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'reviewed-split-residual-20261103-input-v1'
PLAN = 'model_training/reviewed_candidate_plan_20261103.json'
REPORT_DIR = 'reports/reviewed_candidate_20261103'
LOCK = REPORT_DIR + '/plan_lock.json'
TRAIN_REPORT = REPORT_DIR + '/training_validation.json'
RELOAD_REPORT = REPORT_DIR + '/reload_validation.json'
OUTPUT = 'outputs/reviewed_candidate_20261103'
IMPLEMENTATION = 'model_training/reviewed_candidate.py'
DATA_REPORT = 'reports/versioned_model_data_20261103/validation.json'
DATA_AUDIT = 'reports/versioned_model_data_20261103/independent_checks.json'


def write_json(root, name, value):
    path = safe_path(root, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_new(path, _json_bytes(value))


def verify_digests(root, bindings):
    for name, expected in bindings.items():
        if sha256(safe_path(root, name)) != expected:
            raise ValueError('Pinned model input or code changed')


def record_plan(root=ROOT):
    root = Path(root).resolve()
    if any((root / name).exists() for name in (PLAN, LOCK, OUTPUT, TRAIN_REPORT)):
        raise ValueError('Plan/artifact already exists; use a new version')
    original, _ = verify_original_plan(root)
    data_report = json.loads((root / DATA_REPORT).read_text())
    audit = json.loads((root / DATA_AUDIT).read_text())
    data = ModelDataBundle(data_report['dataset_id'], data_report['consumer_binding'], root)
    protected = audit['protected_files_sha256']
    verify_digests(root, protected)
    names = set(original['inputs_sha256']) | set(protected)
    names.update([IMPLEMENTATION, DATA_REPORT, DATA_AUDIT,
                  'model_training/test_reviewed_candidate.py',
                  'model_training/frozen_candidate_plan_20261103.json',
                  'reports/frozen_candidate_20261103/plan_lock.json',
                  'model_training/versioned_model_data.py',
                  'model_training/versioned_model_data_plan_20261103.json'])
    plan = {'artifact_version': VERSION, 'recorded_at': now_seoul().isoformat(),
            'dataset_id': data_report['dataset_id'], 'consumer_binding': data_report['consumer_binding'],
            'data_files_sha256': data.manifest['files_sha256'],
            'input_summary': data.manifest['summary'], 'reference': data.manifest['reference'],
            'model': original['model'], 'settings_selection': 'unchanged_original_split_residual_settings',
            'fit_feature_references': 'training_partition_only',
            'previously_scored_july_august_rows_used_for_final_fit': True,
            'overfitting_resolved': False,
            'serialization_fixture': 'first_32_supported_and_first_32_unsupported_training_feature_rows_without_query_targets',
            'model_payload': 'estimators_protocol_input_binding_and_internal_serialization_fixture_only',
            'reference_rows_in_model_payload': False,
            'evaluation': {'accuracy_scoring_enabled': False, 'old_october_protocol_applies': False,
                           'new_versioned_evaluation_protocol_required_before_target_access': True,
                           'prior_scored_periods_are_not_new_holdouts': True,
                           'historical_publication_times_proven': False},
            'serving_enabled': False, 'final_evaluation_complete': False, 'october_targets_allowed': False,
            'restricted_inputs_allowed': False,
            'inputs_sha256': {name: sha256(safe_path(root, name)) for name in sorted(names)},
            'protected_files_sha256': protected}
    write_json(root, PLAN, plan)
    write_json(root, LOCK, {'plan_sha256': sha256(root / PLAN),
                          'recorded_before_fit': True, 'october_targets_read': False})
    return plan


def verify_plan(root=ROOT):
    root = Path(root).resolve()
    plan = json.loads(safe_path(root, PLAN).read_text())
    lock = json.loads(safe_path(root, LOCK).read_text())
    if (lock != {'plan_sha256': sha256(root / PLAN), 'recorded_before_fit': True,
                 'october_targets_read': False} or plan['artifact_version'] != VERSION
            or plan['serving_enabled'] is not False or plan['final_evaluation_complete'] is not False
            or plan['october_targets_allowed'] is not False or plan['restricted_inputs_allowed'] is not False
            or plan['fit_feature_references'] != 'training_partition_only'
            or plan['reference_rows_in_model_payload'] is not False
            or plan['evaluation']['accuracy_scoring_enabled'] is not False
            or plan['evaluation']['old_october_protocol_applies'] is not False
            or plan['evaluation']['new_versioned_evaluation_protocol_required_before_target_access'] is not True):
        raise ValueError('Research training plan changed')
    verify_digests(root, plan['inputs_sha256'])
    verify_digests(root, plan['protected_files_sha256'])
    original, _ = verify_original_plan(root)
    if plan['model'] != original['model']:
        raise ValueError('Unplanned model setting change')
    data = ModelDataBundle(plan['dataset_id'], plan['consumer_binding'], root)
    if (plan['data_files_sha256'] != data.manifest['files_sha256']
            or plan['input_summary'] != data.manifest['summary']
            or plan['reference'] != data.manifest['reference']):
        raise ValueError('Candidate input version differs')
    return plan, data


def fixture_features(features, fallback, minimum):
    _, _, supported = with_anchors(features, fallback, minimum)
    chosen = list(np.flatnonzero(supported)[:32]) + list(np.flatnonzero(~supported)[:32])
    if min(int(supported.sum()), int((~supported).sum())) < 32:
        raise ValueError('Insufficient both-route serialization fixtures')
    result = features.iloc[chosen].drop(columns='price_manwon').copy()
    result = result.reset_index(drop=True)
    return result


def fingerprint(values):
    values = np.asarray(values, dtype='<f8')
    if values.ndim != 1 or not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError('Invalid serialization results')
    return hashlib.sha256(values.tobytes()).hexdigest()


def complexity(bundle):
    result = {}
    for route in ('warm_model', 'cold_model'):
        forest = bundle[route]['forest']
        result[route] = {'trees': len(forest.estimators_), 'min_samples_leaf': forest.min_samples_leaf,
                         'maximum_tree_depth': max(t.tree_.max_depth for t in forest.estimators_)}
    return result


def train(root=ROOT):
    root = Path(root).resolve()
    plan, data = verify_plan(root)
    output = safe_path(root, OUTPUT)
    # Reserve the output directory before fitting; concurrent/repeated attempts
    # cannot silently replace weights. A failed attempt remains visibly incomplete.
    output.mkdir(parents=True, exist_ok=False)
    write_json(root, OUTPUT + '/attempt.json', {'started_at': now_seoul().isoformat(),
        'artifact_version': VERSION, 'plan_sha256': sha256(root / PLAN), 'runtime': runtime()})
    training, history = data.offline_training_inputs()
    if (len(training) != plan['input_summary']['training_rows']
            or not training['contract_date'].lt(plan['reference']['training_end_exclusive']).all()
            or not training.equals(history)):
        raise ValueError('Training/reference partition changed')
    features = feature_frame(history, training, plan['model'])
    bundle, warm_rows = fit_split(features, plan['model'])
    fixture = fixture_features(features, bundle['fallback_ppsm'],
                               plan['model']['history_features']['minimum_complex_trades'])
    result_sha256 = fingerprint(predict_prepared(bundle, fixture))
    bundle.update(artifact_version=VERSION, consumer_binding=plan['consumer_binding'],
                  data_files_sha256=plan['data_files_sha256'], fixture_features=fixture)
    verify_plan(root)
    path = output / 'candidate.joblib'
    joblib.dump(bundle, path, compress=3)
    metadata = {'artifact_version': VERSION, 'created_at': now_seoul().isoformat(), 'runtime': runtime(),
                'plan_sha256': sha256(root / PLAN), 'bundle_sha256': sha256(path),
                'consumer_binding': plan['consumer_binding'], 'data_files_sha256': plan['data_files_sha256'],
                'training_rows': len(training), 'warm_training_rows': warm_rows,
                'reference_rows': plan['input_summary']['reference_rows'],
                'training_feature_reference_rows': len(history), 'serialization_fixture_rows': len(fixture),
                'pre_save_result_sha256': result_sha256, 'serving_enabled': False,
                'final_evaluation_complete': False, 'new_accuracy_metrics_computed': False,
                'actual_october_targets_read': False}
    write_json(root, OUTPUT + '/metadata.json', metadata)
    verify_plan(root)
    write_json(root, OUTPUT + '/COMMITTED.json', {'metadata_sha256': sha256(output / 'metadata.json')})
    report = {**metadata, 'forest_complexity': complexity(bundle),
              'model_location': OUTPUT + '/candidate.joblib', 'plan_recorded_before_fit': True,
              'september_rows_used_for_fitting_or_fit_features': False,
              'fixture_is_in_sample_serialization_check_only': True,
              'reference_rows_embedded_in_model': False, 'restricted_inputs_read': False,
              'protected_files_sha256': plan['protected_files_sha256']}
    write_json(root, TRAIN_REPORT, report)
    return report


def validate_metadata(root, plan, expected_bundle_sha256):
    folder = safe_path(root, OUTPUT)
    metadata = json.loads(safe_path(root, OUTPUT + '/metadata.json').read_text())
    marker = json.loads(safe_path(root, OUTPUT + '/COMMITTED.json').read_text())
    if (marker != {'metadata_sha256': sha256(folder / 'metadata.json')}
            or metadata['artifact_version'] != VERSION or metadata['runtime'] != runtime()
            or metadata['plan_sha256'] != sha256(root / PLAN)
            or metadata['consumer_binding'] != plan['consumer_binding']
            or metadata['data_files_sha256'] != plan['data_files_sha256']
            or metadata['serving_enabled'] is not False or metadata['final_evaluation_complete'] is not False
            or metadata['actual_october_targets_read'] is not False
            or metadata['new_accuracy_metrics_computed'] is not False
            or metadata['training_rows'] != plan['input_summary']['training_rows']
            or metadata['training_feature_reference_rows'] != metadata['training_rows']
            or metadata['reference_rows'] != plan['input_summary']['reference_rows']
            or not plan['model']['minimum_warm_training_rows'] <= metadata['warm_training_rows'] <= metadata['training_rows']
            or metadata['serialization_fixture_rows'] != 64
            or metadata['bundle_sha256'] != expected_bundle_sha256
            or sha256(safe_path(root, OUTPUT + '/candidate.joblib')) != expected_bundle_sha256):
        raise ValueError('Model metadata/hash mismatch; no deserialization')
    return metadata


class ReviewedCandidate:
    def __init__(self, bundle, data, plan):
        self.bundle, self.data, self.plan = bundle, data, plan

    def predict_research(self, request):
        # Complete data availability/identity/selection checks before any model call.
        reference, checks = self.data.reference_for(request)
        own = reference[reference['aptSeq'].eq(request['apartment_id'])]
        if len(own) != checks['own_trade_rows'] or len(own) < checks['minimum_own_rows']:
            raise ValueError('Reference history differs from reviewed support')
        codes = set(own['public_road_code']) - {''}
        road = next(iter(codes)) if len(codes) == 1 else ''
        item = self.data.review.items[request['apartment_id']]
        query = pd.DataFrame([{'contract_date': pd.Timestamp(request['as_of_date']),
            'source_csv_row': 'reviewed-research-request', 'aptSeq': request['apartment_id'],
            'sggCd': request['region_code'], 'dong_code': item['dong_code'], 'public_road_code': road,
            **{key: request[key] for key in ('area', 'floor', 'built_year')}}])
        features = feature_frame(reference, query, self.plan['model'])
        if int(features.loc[0, 'hist_complex_count']) != len(own):
            raise ValueError('Feature support disagrees with checked reference')
        value = float(predict_prepared(self.bundle, features)[0])
        return {'artifact_version': VERSION, 'research_prediction_manwon': value,
                'candidate_price_available': False, 'serving_approved': False,
                'input_checks': checks, 'road_lookup_status': 'unique_past_code' if road else
                'ambiguous_past_codes' if codes else 'missing_past_code'}


def load_candidate(expected_bundle_sha256, root=ROOT):
    root = Path(root).resolve()
    plan, data = verify_plan(root)
    metadata = validate_metadata(root, plan, expected_bundle_sha256)
    bundle = joblib.load(safe_path(root, OUTPUT + '/candidate.joblib'))
    if (bundle['artifact_version'] != VERSION or bundle['protocol'] != plan['model']
            or bundle['consumer_binding'] != plan['consumer_binding']
            or bundle['data_files_sha256'] != plan['data_files_sha256']
            or 'reference_rows' in bundle or 'price_manwon' in bundle['fixture_features']):
        raise ValueError('Serialized model/input binding mismatch')
    fixture = bundle['fixture_features']
    _, _, support = with_anchors(fixture, bundle['fallback_ppsm'],
                                 plan['model']['history_features']['minimum_complex_trades'])
    if len(fixture) != 64 or not fixture.index.is_unique or int(support.sum()) != 32:
        raise ValueError('Serialization fixture route count mismatch')
    return ReviewedCandidate(bundle, data, plan), metadata


def verify_reload(expected_bundle_sha256, root=ROOT):
    root = Path(root).resolve()
    candidate, metadata = load_candidate(expected_bundle_sha256, root)
    fixture = candidate.bundle['fixture_features']
    actual = fingerprint(predict_prepared(candidate.bundle, fixture))
    if actual != metadata['pre_save_result_sha256'] or len(fixture) != metadata['serialization_fixture_rows']:
        raise ValueError('Reloaded serialization result differs')
    report = {'artifact_version': VERSION, 'bundle_sha256': metadata['bundle_sha256'],
              'serialization_fixture_rows': len(fixture), 'fresh_process_result_sha256': actual,
              'exact_reload_match': True, 'in_sample_serialization_check_only': True,
              'new_accuracy_metrics_computed': False, 'serving_enabled': False,
              'actual_october_targets_read': False, 'restricted_inputs_read': False}
    write_json(root, RELOAD_REPORT, report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['record-plan', 'train', 'verify-reload'])
    parser.add_argument('--bundle-sha256')
    args = parser.parse_args()
    try:
        if args.command == 'record-plan':
            result = record_plan()
        elif args.command == 'train':
            result = train()
        else:
            result = verify_reload(args.bundle_sha256)
        print(json.dumps({key: result[key] for key in ['artifact_version', 'training_rows',
            'reference_rows', 'serialization_fixture_rows', 'bundle_sha256', 'exact_reload_match'] if key in result}))
    except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError):
        parser.exit(1, '연구 후보 작업 중단: 계획·입력 버전·실행 환경·모델 무결성을 확인하세요. 가격과 원본은 출력하지 않습니다.\n')
