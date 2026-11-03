"""Fit the retained candidate once; preserve policy, baseline and October holdout."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import numpy as np

from candidate_scope_policy import file_digest
from compare_public_features import ROOT, TARGET, read_rows, validate_trades
from compare_segmented_models import attach_roads
from frozen_candidate import (OUTPUT, PLAN, VERSION, ResearchCandidate, feature_frame, fit_split,
                               hypothetical_requests, prediction_fingerprint, runtime, verify_plan)
from prepare_history_dataset import OUTPUT as TRADES
from prepare_public_road_attributes import ROAD_FILE

PROTECTED = ('backend/model.pkl', 'backend/metadata.json',
             'model_training/candidate_scope_policy_20261102.json',
             'reports/model_scope_policy_20261102/freeze_manifest.json')
REPORT = 'reports/frozen_candidate_20261103/training_validation.json'


def source_data(root, policy):
    p = policy.policy
    source = read_rows(Path(root) / TRADES)
    if any(not p['reference']['start_inclusive'] <= row['contract_date'] < p['reference']['pool_end_exclusive']
           for row in source):
        raise ValueError('Unexpected source period; no October targets may be parsed')
    selected = [row for row in source if row['aptSeq'] not in p['scope']['excluded_from_training_and_reference_ids']]
    reference = validate_trades(selected, {'region_code': p['region_code'],
        'development_start': p['reference']['start_inclusive'],
        'reserved_end_exclusive': p['reference']['pool_end_exclusive']})
    reference['dong_code'] = reference['sggCd'] + reference['umdCd']
    reference = attach_roads(reference, read_rows(Path(root) / ROAD_FILE), [row['source_csv_row'] for row in source])
    training = reference[reference['contract_date'].lt(p['reference']['training_end_exclusive'])].copy()
    if len(training) != p['source_eligible_training_rows'] or len(reference) != p['source_eligible_reference_rows']:
        raise ValueError('Frozen row counts disagree with selected source')
    return training, reference


def complexity(bundle):
    result = {}
    for key in ('warm_model', 'cold_model'):
        model = bundle[key]['forest']
        depths = [tree.tree_.max_depth for tree in model.estimators_]
        result[key] = {'trees': len(depths), 'max_depth': int(max(depths)),
                       'median_depth': float(np.median(depths)),
                       'min_samples_leaf': model.min_samples_leaf}
    return result


def run(root=ROOT):
    root = Path(root)
    if (root / OUTPUT).exists() or (root / REPORT).exists():
        raise ValueError('Artifact/result already exists; no retraining or overwriting')
    plan, policy = verify_plan(root)
    before = {name: file_digest(root / name) for name in PROTECTED}
    training, reference = source_data(root, policy)
    # Only pre-September training rows create features for fitting. September
    # reference prices are attached to the serialized artifact after fitting.
    features = feature_frame(training, training, plan['model'])
    bundle, warm_rows = fit_split(features, plan['model'])
    columns = ['contract_date', 'source_csv_row', 'aptSeq', 'dong_code', 'sggCd',
               'area', 'floor', 'built_year', TARGET, 'public_road_code']
    bundle['reference_rows'] = reference[columns].copy()
    candidate = ResearchCandidate(bundle, policy)
    requests = hypothetical_requests(policy)
    results = candidate.predict_research(requests)
    fingerprint = prediction_fingerprint(results)
    verify_plan(root)
    if before != {name: file_digest(root / name) for name in PROTECTED}:
        raise ValueError('Protected model/policy changed')
    folder = root / OUTPUT
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / 'candidate.joblib'
    joblib.dump(bundle, path, compress=3)
    metadata = {'artifact_version': VERSION, 'policy_id': policy.policy['policy_id'],
                'created_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
                'runtime': runtime(), 'plan_sha256': file_digest(root / PLAN),
                'bundle_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                'training_rows': len(training), 'warm_training_rows': warm_rows,
                'reference_rows': len(reference),
                'training_end_exclusive': policy.policy['reference']['training_end_exclusive'],
                'reference_end_exclusive': policy.policy['reference']['pool_end_exclusive'],
                'training_feature_reference_rows': len(training),
                'pre_save_prediction_sha256': fingerprint,
                'serving_prices_enabled': False, 'final_evaluation_complete': False,
                'october_targets_read': False}
    (folder / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
    report = {**metadata, 'forest_complexity': complexity(bundle),
              'hypothetical_requests': len(requests),
              'eligible_research_requests': sum(item['research_prediction_manwon'] is not None for item in results),
              'blocked_requests_have_no_prediction': all(item['research_prediction_manwon'] is None
                  for item in results if not item['scope']['research_scope_eligible']),
              'serving_prices_available_in_any_response': any(item['candidate_price_available'] for item in results),
              'existing_artifacts_sha256': before, 'existing_artifacts_unchanged': True,
              'restricted_inputs_read': False, 'new_accuracy_metrics_computed': False,
              'model_location': OUTPUT + '/candidate.joblib',
              'model_or_reference_rows_published': False,
              'prior_scored_july_august_prices_used_for_fitting_after_settings_frozen': True,
              'september_prices_used_only_as_past_query_references': True,
              'interpretation': 'Artifact preparation only. Synthetic requests are not October trades or accuracy evidence.'}
    target = root / REPORT
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'artifact_version': VERSION, 'training_rows': len(training),
                      'reference_rows': len(reference), 'hypothetical_requests': len(requests),
                      'serving_prices_enabled': False}))
    return report


if __name__ == '__main__':
    try:
        run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Frozen candidate training stopped; verify pinned inputs or read the saved artifact. Source rows withheld.') from None
