"""Manual, date-gated collection and one-attempt evaluation of October targets."""
import argparse
from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime
import getpass
import hashlib
import io
import json
import os
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestRegressor

from candidate_scope_policy import POLICY, file_digest
from collect_trade_data import collect, URL
from compare_public_features import ROOT, BASE
from final_evaluation_core import score
from final_evaluation_snapshot import prepare_snapshot, snapshot_hashes
from frozen_candidate import load_candidate, VERSION

PROTOCOL = 'model_training/final_evaluation_protocol_20261103.json'
LOCK = 'reports/final_evaluation_tool_20261103/protocol_lock.json'
OUTPUT = 'outputs/final_evaluation_20261103'
COLLECTION = '.work/final_evaluation_20261103/collection'
RECEIPT = OUTPUT + '/target_access.json'
TOOL_REPORT = 'reports/final_evaluation_tool_20261103'


class EvaluationNotReady(ValueError):
    pass


def now_seoul():
    return datetime.now(ZoneInfo('Asia/Seoul'))


def guard_collection_date(root=ROOT):
    # Read only a fixed policy, before credentials, models, target files or HTTP.
    policy = json.loads((Path(root) / POLICY).read_text())
    eligible = date.fromisoformat(policy['uninspected_evaluation']['collection_not_before'])
    if now_seoul().date() < eligible:
        raise EvaluationNotReady(f'{eligible.isoformat()} 전에는 실제 최종 평가 자료를 수집하거나 읽지 않습니다.')


def verify_protocol(root):
    root = Path(root)
    protocol = json.loads((root / PROTOCOL).read_text())
    lock = json.loads((root / LOCK).read_text())
    policy = json.loads((root / POLICY).read_text())
    if (lock['protocol_sha256'] != file_digest(root / PROTOCOL)
            or lock['october_targets_read'] is not False
            or protocol['policy_id'] != policy['policy_id']
            or protocol['period'] != policy['uninspected_evaluation']
            or protocol['artifact_version'] != VERSION
            or protocol['duplicate_policy'] != 'retain_flag_and_require_review'
            or protocol['cancelled_policy'] != 'exclude_from_scoring_and_account_for_every_row'
            or protocol['automatic_activation'] is not False
            or protocol['one_evaluation_attempt_per_version'] is not True):
        raise ValueError('Frozen evaluation protocol changed')
    for name, digest in protocol['inputs_sha256'].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()) or file_digest(path) != digest:
            raise ValueError('Pinned evaluation input or implementation changed')
    return protocol


def models(root):
    root = Path(root)
    candidate, metadata = load_candidate(root)
    recorded = json.loads((root / 'reports/frozen_candidate_20261103/training_validation.json').read_text())
    if metadata['bundle_sha256'] != recorded['bundle_sha256']:
        raise ValueError('Candidate differs from the recorded artifact')
    baseline = joblib.load(root / 'backend/model.pkl')
    if (not isinstance(baseline, RandomForestRegressor)
            or list(baseline.feature_names_in_) != BASE or baseline.n_features_in_ != 3):
        raise ValueError('Unexpected baseline model schema')
    baseline.set_params(n_jobs=1)
    def predict(requests):
        frame = pd.DataFrame([{key: request[key] for key in BASE} for request in requests], columns=BASE)
        return baseline.predict(frame)
    return candidate, metadata, predict


def write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    temporary.replace(path)


def binding(root, protocol, metadata):
    return {'protocol_sha256': file_digest(Path(root) / PROTOCOL),
            'policy_id': protocol['policy_id'], 'candidate_bundle_sha256': metadata['bundle_sha256'],
            'baseline_sha256': file_digest(Path(root) / 'backend/model.pkl')}


def collect_targets(root=ROOT):
    root = Path(root)
    guard_collection_date(root)
    protocol = verify_protocol(root)
    candidate, metadata, _ = models(root)
    output, folder = root / OUTPUT, root / COLLECTION
    if output.exists() or folder.exists():
        raise ValueError('This version already has an access attempt or source snapshot')
    key = os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('공공데이터 API 인증키(숨김 입력): ').strip()
    if not key:
        raise ValueError('Missing API credentials')
    output.mkdir(parents=True, exist_ok=False)
    receipt = {**binding(root, protocol, metadata), 'state': 'collection_started',
               'started_at': now_seoul().isoformat(), 'synthetic_fixture': False,
               'target_access_attempted': True, 'target_values_may_have_been_read': True,
               'may_claim_targets_uninspected_after_attempt': False,
               'external_target_access_history_verifiable': False,
               'source_url': URL, 'candidate_prices_enabled': False}
    write_json(root / RECEIPT, receipt)
    try:
        collect('202610', '202610', folder, region='43113', key=key)
        receipt.update(state='collection_complete', source_sha256=snapshot_hashes(folder),
                       collection_completed_at=now_seoul().isoformat())
    except Exception:
        receipt['state'] = 'collection_failed'
        write_json(root / RECEIPT, receipt)
        raise RuntimeError('Collection failed; access receipt retained. Do not relabel this target period as uninspected.') from None
    write_json(root / RECEIPT, receipt)
    return receipt


def evaluate_targets(root=ROOT):
    root = Path(root)
    guard_collection_date(root)
    protocol = verify_protocol(root)
    candidate, metadata, baseline = models(root)
    receipt = json.loads((root / RECEIPT).read_text())
    if (receipt['state'] != 'collection_complete' or receipt['synthetic_fixture'] is not False
            or any(receipt[key] != value for key, value in binding(root, protocol, metadata).items())):
        raise ValueError('Evaluation already attempted, or receipt/model/protocol does not match')
    # Exclusive creation prevents two processes from both observing the prior
    # receipt state and starting to score. Keep the marker after any failure.
    with (root / OUTPUT / 'evaluation_attempt.lock').open('x') as marker:
        marker.write(receipt['protocol_sha256'] + '\n')
    receipt.update(state='evaluation_started', evaluation_started_at=now_seoul().isoformat())
    write_json(root / RECEIPT, receipt)
    try:
        if snapshot_hashes(root / COLLECTION) != receipt['source_sha256']:
            raise ValueError('Source changed after collection')
        observations, accounting, evidence = prepare_snapshot(root / COLLECTION, candidate.policy.policy, now_seoul().date())
        result = score(observations, candidate, baseline, accounting)
        if snapshot_hashes(root / COLLECTION) != receipt['source_sha256']:
            raise ValueError('Source changed while scoring')
        verify_protocol(root)
        result.update(artifact_version=VERSION, policy_id=protocol['policy_id'],
                      source_evidence=evidence, protocol_sha256=receipt['protocol_sha256'],
                      candidate_bundle_sha256=metadata['bundle_sha256'],
                      baseline_sha256=receipt['baseline_sha256'], final_evaluation_performed=True,
                      target_period_now_inspected=True, automatic_activation=False,
                      external_target_access_history_verifiable=False)
        write_json(root / OUTPUT / 'aggregate_evaluation.json', result)
        receipt['state'] = 'evaluation_complete'
    except Exception:
        receipt['state'] = 'evaluation_failed'
        write_json(root / RECEIPT, receipt)
        raise RuntimeError('Evaluation failed; target access remains recorded. No same-version rescore or activation.') from None
    write_json(root / RECEIPT, receipt)
    print(json.dumps({'state': receipt['state'], 'eligible_rows': result['eligible_rows'],
                      'excluded_rows': result['excluded_rows'], 'candidate_prices_enabled': False}))
    return result


def preflight(root=ROOT):
    root = Path(root)
    protocol = verify_protocol(root)
    candidate, metadata, _ = models(root)
    allowed = now_seoul().date().isoformat() >= protocol['period']['collection_not_before']
    report = {'checked_on': now_seoul().date().isoformat(), 'artifact_version': VERSION,
              'operation': 'readiness_only_no_target_access',
              'protocol_sha256': file_digest(root / PROTOCOL),
              'candidate_bundle_sha256': metadata['bundle_sha256'], 'models_loadable': True,
              'collection_not_before': protocol['period']['collection_not_before'],
              'real_collection_allowed_by_date': allowed,
              'real_october_targets_collected_read_or_scored': False,
              'target_access_receipt_created': False, 'candidate_prices_enabled': False,
              'prior_access_receipt_present': (root / RECEIPT).exists(),
              'uninspected_status_reset_by_preflight': False,
              'external_target_access_history_verifiable': False}
    path = root / TOOL_REPORT / 'preflight.json'; path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, report)
    print(json.dumps(report))
    return report


def self_check(root=ROOT):
    import test_final_evaluation
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_final_evaluation)
    captured = io.StringIO()
    with redirect_stdout(captured), redirect_stderr(captured):
        result = unittest.TextTestRunner(stream=captured).run(suite)
    report = {'synthetic_fixtures_only': True, 'tests_run': result.testsRun,
              'failures': len(result.failures), 'errors': len(result.errors),
              'all_passed': result.wasSuccessful(), 'real_october_targets_read': False,
              'credentials_or_network_used': False, 'model_training_performed': False,
              'candidate_prices_enabled': False, 'final_evaluation_complete': False}
    path = Path(root) / TOOL_REPORT / 'self_check.json'; path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, report)
    if not result.wasSuccessful(): raise ValueError('Synthetic evaluation checks failed')
    print(json.dumps(report))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    for flag in ('preflight', 'self-check', 'collect', 'evaluate'):
        group.add_argument('--' + flag, action='store_true')
    args = parser.parse_args()
    try:
        if args.preflight: preflight()
        elif args.self_check: self_check()
        elif args.collect: collect_targets()
        else: evaluate_targets()
    except EvaluationNotReady as error:
        parser.exit(1, str(error) + '\n')
    except (ValueError, KeyError, OSError, RuntimeError):
        parser.exit(1, '최종 평가 절차를 중단했습니다. 고정 설정·출처·접근 기록을 확인하세요. 같은 버전을 덮어쓰지 않습니다.\n')
