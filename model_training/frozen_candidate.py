"""Local, research-only candidate persistence and policy-gated batch inference.

Only load artifacts made by this repository's training command. No HTTP route
imports this module, and no method enables a serving price.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform

import joblib
import numpy as np
import pandas as pd
import sklearn

from candidate_scope_policy import CandidateScopePolicy, file_digest
from compare_public_features import ROOT, TARGET
from past_trade_features import HistoryConfig, PastTradeIndex
from peer_trade_features import PeerTradeIndex
from segmented_trade_models import COLD_NUMERIC, WARM_NUMERIC, fit_ratio, with_anchors

PLAN = 'model_training/frozen_candidate_plan_20261103.json'
PLAN_LOCK = 'reports/frozen_candidate_20261103/plan_lock.json'
OUTPUT = 'outputs/frozen_candidate_20261103'
VERSION = 'split-residual-20261103-policy-20261102'


def runtime():
    return {'python': platform.python_version(), 'scikit_learn': sklearn.__version__,
            'numpy': np.__version__, 'pandas': pd.__version__, 'joblib': joblib.__version__}


def verify_plan(root):
    root = Path(root)
    lock = json.loads((root / PLAN_LOCK).read_text())
    if (lock['plan_sha256'] != file_digest(root / PLAN)
            or lock['recorded_before_uninspected_targets'] is not True
            or lock['october_targets_read'] is not False):
        raise ValueError('Artifact plan changed after recording')
    plan = json.loads((root / PLAN).read_text())
    policy = CandidateScopePolicy(root)
    p = policy.policy
    if (plan['artifact_version'] != VERSION or plan['policy_id'] != p['policy_id']
            or plan['reference'] != p['reference'] or plan['serving_prices_enabled'] is not False
            or plan['october_targets_allowed'] is not False
            or plan['road_lookup'] != 'unique_nonempty_code_in_eligible_own_history_else_missing'
            or plan['fit_references'] != 'training_rows_only'
            or plan['prior_evaluated_periods_reused_as_new_scores'] is not False):
        raise ValueError('Research artifact plan changed')
    original = json.loads((root / 'model_training/segmented_protocol_20261102.json').read_text())
    for key in ('forest', 'history_features', 'peer_features', 'minimum_warm_training_rows'):
        if plan['model'][key] != original[key]:
            raise ValueError('Frozen model settings changed')
    for name, expected in plan['inputs_sha256'].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()) or file_digest(path) != expected:
            raise ValueError('Pinned artifact input or code changed')
    return plan, policy


def feature_frame(reference, query, protocol):
    config = HistoryConfig(**protocol['history_features'])
    own = PastTradeIndex(reference, config)
    peer = PeerTradeIndex(reference, config, protocol['peer_features'])
    return pd.concat([query, own.transform(query), peer.transform(query)], axis=1)


def fit_split(features, protocol):
    fallback = float(np.median(features[TARGET] / features['area']))
    warm, cold, mask = with_anchors(features, fallback, protocol['history_features']['minimum_complex_trades'])
    cold_anchor = (cold['area'] * cold['model_anchor_ppsm']).to_numpy()
    cold_model = fit_ratio(cold, cold_anchor, COLD_NUMERIC, protocol['forest'])
    if int(mask.sum()) < protocol['minimum_warm_training_rows']:
        raise ValueError('Final warm-path training support is insufficient')
    warm_anchor = (warm['area'] * warm['model_anchor_ppsm']).to_numpy()
    warm_model = fit_ratio(warm.loc[mask], warm_anchor[mask], WARM_NUMERIC, protocol['forest'])
    return {'warm_model': warm_model, 'cold_model': cold_model, 'fallback_ppsm': fallback,
            'protocol': protocol}, int(mask.sum())


def predict_prepared(bundle, query):
    warm, cold, mask = with_anchors(query, bundle['fallback_ppsm'],
                                   bundle['protocol']['history_features']['minimum_complex_trades'])
    result = np.empty(len(query), dtype=float)
    for chosen, frame, model, columns in ((mask, warm, bundle['warm_model'], WARM_NUMERIC),
                                          (~mask, cold, bundle['cold_model'], COLD_NUMERIC)):
        if chosen.any():
            anchor = (frame.loc[chosen, 'area'] * frame.loc[chosen, 'model_anchor_ppsm']).to_numpy()
            result[chosen] = model.predict(frame.loc[chosen, columns + ['dong_code']]) * anchor
    if not np.isfinite(result).all() or (result <= 0).any():
        raise ValueError('Invalid research price reconstruction')
    return result


class ResearchCandidate:
    def __init__(self, bundle, policy):
        self.bundle = bundle
        self.policy = policy
        reference = bundle['reference_rows']
        if (len(reference) != policy.policy['source_eligible_reference_rows']
                or reference['aptSeq'].isin(policy.policy['scope']['known_conflict_ids']).any()
                or reference['contract_date'].ge(policy.policy['reference']['pool_end_exclusive']).any()):
            raise ValueError('Artifact reference scope mismatch')
        config = HistoryConfig(**bundle['protocol']['history_features'])
        self.own = PastTradeIndex(reference, config)
        self.peer = PeerTradeIndex(reference, config, bundle['protocol']['peer_features'])

    def predict_research(self, requests):
        results, queries, positions = [], [], []
        reference = self.bundle['reference_rows']
        for position, request in enumerate(requests):
            scope = self.policy.assess(request)
            result = {'scope': scope, 'research_prediction_manwon': None,
                      'candidate_price_available': False, 'research_only': True,
                      'artifact_version': VERSION, 'road_lookup_status': None}
            results.append(result)
            if not scope['research_scope_eligible']:
                continue
            day = pd.Timestamp(request['as_of_date'])
            lower = day - pd.Timedelta(days=self.policy.policy['reference']['lookback_days'])
            upper = day - pd.Timedelta(days=self.policy.policy['reference']['minimum_age_days'])
            own = reference[reference['aptSeq'].eq(request['apartment_id'])
                            & reference['contract_date'].ge(lower) & reference['contract_date'].lt(upper)]
            if len(own) != scope['own_trade_rows']:
                raise ValueError('Artifact and frozen policy history counts disagree')
            codes = set(own['public_road_code']) - {''}
            road = next(iter(codes)) if len(codes) == 1 else ''
            result['road_lookup_status'] = ('unique_past_code' if road else
                                            'ambiguous_past_codes' if len(codes) > 1 else 'missing_past_code')
            item = self.policy.items[request['apartment_id']]
            queries.append({'contract_date': day, 'source_csv_row': 'research-request-' + str(position),
                            'aptSeq': request['apartment_id'], 'sggCd': request['region_code'],
                            'dong_code': item['dong_code'], 'public_road_code': road,
                            **{key: request[key] for key in ('area', 'floor', 'built_year')}})
            positions.append(position)
        if queries:
            frame = pd.DataFrame(queries)
            prepared = pd.concat([frame, self.own.transform(frame), self.peer.transform(frame)], axis=1)
            if prepared['hist_complex_count'].lt(self.policy.policy['reference']['minimum_own_rows']).any():
                raise ValueError('Unsupported query bypassed the scope gate')
            prices = predict_prepared(self.bundle, prepared)
            for position, price in zip(positions, prices):
                results[position]['research_prediction_manwon'] = float(price)
        return results


def hypothetical_requests(policy):
    # Existing pre-September physical inputs, not actual October transactions.
    requests = []
    for identifier, item in sorted(policy.items.items()):
        rows = [row for row in policy.rows if row['aptSeq'] == identifier]
        area = float(np.median([float(row['area']) for row in rows])) if rows else 80.0
        floor = int(np.median([int(row['floor']) for row in rows])) if rows else 10
        for day in ('2026-10-01', '2026-10-31'):
            requests.append({'region_code': '43113', 'apartment_id': identifier, 'as_of_date': day,
                             'area': area, 'floor': floor, 'built_year': item['built_year']})
    return requests


def prediction_fingerprint(results):
    return hashlib.sha256(json.dumps(results, sort_keys=True, allow_nan=False).encode()).hexdigest()


def load_candidate(root=ROOT):
    root = Path(root)
    plan, policy = verify_plan(root)
    folder = root / OUTPUT
    metadata = json.loads((folder / 'metadata.json').read_text())
    if (metadata['artifact_version'] != VERSION or metadata['runtime'] != runtime()
            or metadata['plan_sha256'] != file_digest(root / PLAN)
            or metadata['serving_prices_enabled'] is not False
            or metadata['final_evaluation_complete'] is not False):
        raise ValueError('Artifact metadata or runtime mismatch')
    path = folder / 'candidate.joblib'
    if hashlib.sha256(path.read_bytes()).hexdigest() != metadata['bundle_sha256']:
        raise ValueError('Candidate file hash mismatch; stopped before deserialization')
    bundle = joblib.load(path)
    if bundle['protocol'] != plan['model']:
        raise ValueError('Serialized model settings disagree with plan')
    return ResearchCandidate(bundle, policy), metadata


def verify_reload(root=ROOT):
    root = Path(root)
    candidate, metadata = load_candidate(root)
    requests = hypothetical_requests(candidate.policy)
    results = candidate.predict_research(requests)
    actual = prediction_fingerprint(results)
    if actual != metadata['pre_save_prediction_sha256']:
        raise ValueError('Fresh-process reload predictions differ')
    report = {'artifact_version': VERSION, 'hypothetical_requests': len(requests),
              'eligible_research_requests': sum(item['research_prediction_manwon'] is not None for item in results),
              'fresh_process_prediction_sha256': actual, 'exact_reload_match': True,
              'serving_prices_enabled': False, 'final_evaluation_complete': False,
              'actual_october_trade_rows_read': False, 'restricted_inputs_read': False}
    output = root / 'reports/frozen_candidate_20261103/reload_validation.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true', required=True)
    parser.parse_args()
    try:
        verify_reload()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Research candidate reload stopped; no source rows or predictions printed.') from None
