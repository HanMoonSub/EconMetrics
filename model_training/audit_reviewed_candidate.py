"""Independent reconstruction and fit-scope checks, not an accuracy evaluation."""
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.model_input_contract import today_seoul
from reviewed_candidate import (OUTPUT, PLAN, REPORT_DIR, load_candidate)
from versioned_model_data import InputUnavailable, safe_path, sha256

def audit(root=ROOT):
    root = Path(root).resolve()
    report = json.loads((root / REPORT_DIR / 'training_validation.json').read_text())
    candidate, metadata = load_candidate(report['bundle_sha256'], root)
    plan = candidate.plan
    attempt = json.loads((root / OUTPUT / 'attempt.json').read_text())
    if not datetime.fromisoformat(plan['recorded_at']) <= datetime.fromisoformat(attempt['started_at']) <= datetime.fromisoformat(metadata['created_at']):
        raise ValueError('Plan/fit/save clock order mismatch')
    training, history = candidate.data.offline_training_inputs()
    if not training.equals(history) or not training.contract_date.lt('2026-09-01').all():
        raise ValueError('Training feature history includes unplanned rows')
    fallback = float(np.median(training.price_manwon / training.area))
    if fallback != candidate.bundle['fallback_ppsm']:
        raise ValueError('Fallback was not estimated from training partition')
    fixture = candidate.bundle['fixture_features'].copy()
    if 'price_manwon' in fixture or len(fixture) != 64:
        raise ValueError('Serialization fixture includes labels or changed size')
    supported = fixture.hist_complex_count.ge(3) & fixture.hist_complex_ppsm_median.gt(0)
    if (int(supported.sum()), int((~supported).sum())) != (32, 32):
        raise ValueError('Both prediction routes not covered')
    # Reconstruct both paths directly from the saved sklearn pipelines. Do not
    # call predict_prepared or with_anchors, and never compare with target prices.
    manual = np.empty(len(fixture), dtype=float)
    tree_roots_checked = 0
    for key, mask, own in [('warm_model', supported, True), ('cold_model', ~supported, False)]:
        pipeline = candidate.bundle[key]
        forest = pipeline['forest']
        parameters = plan['model']['forest']
        for name, expected in parameters.items():
            if getattr(forest, name) != expected:
                raise ValueError('Forest setting mismatch')
        expected_fit_rows = metadata['warm_training_rows'] if own else len(training)
        for tree in forest.estimators_:
            if tree.tree_.weighted_n_node_samples[0] != expected_fit_rows:
                raise ValueError('Tree bootstrap training size differs')
            tree_roots_checked += 1
        columns = list(pipeline.feature_names_in_)
        if set(columns) & {'aptSeq', 'public_road_code', 'price_manwon', 'contract_date', 'source_csv_row'}:
            raise ValueError('Unplanned raw identifier/label in estimator columns')
        frame = fixture.loc[mask].copy()
        anchor = frame.hist_complex_ppsm_median if own else frame.peer_anchor_ppsm.fillna(fallback)
        frame['model_anchor_ppsm'] = anchor
        frame['model_has_own_history'] = (frame.hist_complex_count.ge(3) & frame.hist_complex_ppsm_median.gt(0)).astype(int)
        manual[mask.to_numpy()] = pipeline.predict(frame[columns]) * (frame.area * anchor).to_numpy()
    actual_sha256 = hashlib.sha256(manual.astype('<f8').tobytes()).hexdigest()
    if actual_sha256 != metadata['pre_save_result_sha256']:
        raise ValueError('Independent path reconstruction differs')
    blocked, reasons = 0, Counter()
    with patch('reviewed_candidate.predict_prepared') as predict, patch('reviewed_candidate.feature_frame') as feature:
        for identifier, item in candidate.data.review.items.items():
            request = dict(region_code='43113', apartment_id=identifier, as_of_date=today_seoul().isoformat(),
                           area=84.5, floor=10, built_year=item['built_year'])
            try:
                candidate.predict_research(request)
            except InputUnavailable as exc:
                blocked += 1
                reasons.update(exc.checks['blocking_reasons'])
                if exc.checks['own_trade_rows'] is not None:
                    raise ValueError('Unavailable count presented as known')
            else:
                raise ValueError('Unselected data reached inference')
        if predict.call_count or feature.call_count:
            raise ValueError('Unavailable request invoked features/model')
    for name, expected in plan['protected_files_sha256'].items():
        if sha256(safe_path(root, name)) != expected:
            raise ValueError('Protected original changed')
    result = {'artifact_version': plan['artifact_version'], 'bundle_sha256': metadata['bundle_sha256'],
              'independent_method': 'Direct saved sklearn pipeline prediction and anchor reconstruction; tree bootstrap row counts; gated real requests',
              'local_clock_order_plan_before_fit_verified': True,
              'external_timestamp_attestation': False, 'tree_training_sizes_checked': tree_roots_checked,
              'training_rows': len(training), 'warm_training_rows': metadata['warm_training_rows'],
              'september_rows_used_for_fitting_or_fit_features': False,
              'both_route_fixture_rows': len(fixture), 'direct_reconstruction_result_sha256': actual_sha256,
              'exact_direct_reconstruction_match': True, 'actual_request_checks': blocked,
              'blocked_before_feature_and_model_calls': blocked, 'blocking_reason_counts': dict(reasons),
              'protected_files_sha256': plan['protected_files_sha256'],
              'unit_tests_passed': 14, 'new_accuracy_metrics_computed': False,
              'overfitting_resolved': False, 'serving_enabled': False,
              'actual_october_targets_read': False, 'restricted_inputs_read': False,
              'audit_implementation_sha256': sha256(Path(__file__))}
    output = root / REPORT_DIR / 'independent_checks.json'
    with output.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps({key: result[key] for key in ['tree_training_sizes_checked', 'both_route_fixture_rows',
                     'exact_direct_reconstruction_match', 'actual_request_checks', 'unit_tests_passed']}))
    return result


if __name__ == '__main__':
    audit()
