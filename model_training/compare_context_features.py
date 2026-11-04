"""Frozen public-context comparison on previously inspected development dates.

No project stages with unverified historical availability enter fitting. No
July-September price use, October collection, model export, or API activation.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from compare_history_features import RATES, join_rates
from compare_public_features import ROOT, TARGET, metrics, read_rows, screen, validate_trades, windows
from compare_segmented_models import attach_roads
from contextual_trade_models import EXTRA, calendar_features, predict_contextual
from evaluate_frozen_candidate import stress_partitions
from prepare_history_dataset import OUTPUT
from prepare_public_road_attributes import ROAD_FILE, MANIFEST as ROAD_MANIFEST
from segmented_trade_models import frames

PROTOCOL = 'model_training/context_feature_protocol_20261103.json'
REPORT = 'reports/context_comparison_20261103'
EVENT_REGISTRY = 'data/external/project_events_20261103/registry.json'
EVENT_MANIFEST = 'data/external/project_events_20261103/source_manifest.json'
SCOPE = 'model_training/candidate_scope_policy_20261102.json'
INPUTS = {OUTPUT, ROAD_FILE, ROAD_MANIFEST, RATES,
          'data/external/macro_expanded_20261031/collection_manifest.json',
          EVENT_REGISTRY, EVENT_MANIFEST, SCOPE, 'model_training/segmented_protocol_20261102.json'}
CODE = ('model_training/contextual_trade_models.py', 'model_training/compare_context_features.py',
        'model_training/segmented_trade_models.py', 'model_training/peer_trade_features.py',
        'model_training/past_trade_features.py', 'model_training/compare_public_features.py',
        'model_training/compare_past_trade_features.py', 'model_training/compare_segmented_models.py',
        'model_training/compare_history_features.py', 'model_training/evaluate_frozen_candidate.py')
PROTECTED = ('backend/model.pkl', 'backend/metadata.json', SCOPE,
             'reports/model_scope_policy_20261102/freeze_manifest.json')


def sha(root, name):
    return hashlib.sha256((Path(root) / name).read_bytes()).hexdigest()


def verify_protocol(root, protocol):
    original = json.loads((Path(root) / 'model_training/segmented_protocol_20261102.json').read_text())
    required = ('region_code', 'development_start', 'development_end_exclusive', 'reserved_end_exclusive',
                'validation_windows', 'training_gap_days', 'history_features', 'peer_features',
                'minimum_warm_training_rows', 'forest', 'advance_rule', 'stress')
    if any(protocol[key] != original[key] for key in required):
        raise ValueError('Baseline comparison settings changed')
    if (protocol['candidates'] != list(EXTRA) or protocol['primary_comparator'] != 'split_residual'
            or protocol['excluded_identity_ids'] != ['43113-51']
            or protocol['event_features_allowed'] is not False
            or protocol['run_group_stress'] != 'baseline_and_screen_passers_only'
            or any(protocol[k] for k in ('score_reserved_rows', 'use_reserved_rows_as_reference',
                    'write_per_trade_features_or_predictions', 'serialize_models', 'change_serving_model'))
            or set(protocol['inputs_sha256']) != INPUTS
            or set(protocol['source_code_sha256']) != set(CODE)):
        raise ValueError('Only the pinned development ablation is permitted')
    for mapping in ('inputs_sha256', 'source_code_sha256'):
        for name, digest in protocol[mapping].items():
            if sha(root, name) != digest:
                raise ValueError('Pinned input or implementation changed')
    scope = json.loads((Path(root) / SCOPE).read_text())
    if protocol['excluded_identity_ids'] != scope['scope']['excluded_from_training_and_reference_ids']:
        raise ValueError('Identity exclusions disagree with frozen scope')


def event_eligibility(root):
    manifest = json.loads((Path(root) / EVENT_MANIFEST).read_text())
    registry = json.loads((Path(root) / EVENT_REGISTRY).read_text())
    if sha(root, EVENT_REGISTRY) != manifest['registry_sha256']:
        raise ValueError('Event registry provenance changed')
    if manifest['historical_first_publication_or_revision_history_verified'] is not False:
        raise ValueError('Revised event evidence needs a new experiment protocol')
    return {'status': 'excluded_from_model_comparison', 'registered_events': len(registry['events']),
            'historical_first_publication_or_revision_history_verified': False,
            'reason': 'Displayed dates do not establish historical first publication or revisions; no verified apartment-specific exposure.',
            'event_columns_fitted': []}


def development_data(rows, protocol):
    selected, reserved, excluded = [], 0, 0
    for row in rows:
        when = row['contract_date']
        # Selection uses date and ID only, before parsing any target.
        if not protocol['development_start'] <= when < protocol['reserved_end_exclusive']:
            raise ValueError('Source outside fixed pre-October inventory')
        if when >= protocol['development_end_exclusive']:
            reserved += 1
        elif row['aptSeq'] in protocol['excluded_identity_ids']:
            excluded += 1
        else:
            selected.append(row)
    data = validate_trades(selected, protocol)
    data['dong_code'] = data['sggCd'] + data['umdCd']
    return data, reserved, excluded


def evaluate(data, protocol, candidates, stress=False):
    pooled = {name: {'actual': [], 'prediction': [], 'supported': [], 'inside_bounds': [], 'ids': []}
              for name in candidates}
    folds, seen = [], set()
    if stress:
        partitions = (({'group': group}, train, held)
                      for group, train, held in stress_partitions(data, protocol['stress']))
    else:
        partitions = (({'validation_start': start}, train, held) for start, train, held in windows(data, protocol))
    for label, training, evaluation in partitions:
        if (set(training['aptSeq']) | set(evaluation['aptSeq'])) & set(protocol['excluded_identity_ids']):
            raise ValueError('Known identity conflict entered a partition')
        if stress and set(training['aptSeq']) & set(evaluation['aptSeq']):
            raise ValueError('Held identifier entered model or reference training')
        ids = set(evaluation['source_csv_row'])
        if seen & ids:
            raise ValueError('Evaluation row scored twice')
        seen.update(ids)
        actual = evaluation[TARGET].to_numpy()
        # Prediction functions receive no query price column.
        train, held = frames(training, evaluation.drop(columns=TARGET), protocol)
        supported = held['hist_complex_count'].ge(protocol['history_features']['minimum_complex_trades']).to_numpy()
        if stress and supported.any():
            raise ValueError('Held ID leaked into the own-history reference pool')
        bounds = np.ones(len(held), dtype=bool)
        for field in ('area', 'floor', 'built_year'):
            bounds &= held[field].between(training[field].min(), training[field].max()).to_numpy()
        fold = {'partition': {**label, 'train_rows': len(training), 'evaluation_rows': len(held),
                              'train_end': training['contract_date'].max().date().isoformat(),
                              'evaluation_end': held['contract_date'].max().date().isoformat()}, 'results': {}}
        for name in candidates:
            prediction, routing = predict_contextual(train, held, protocol, name)
            fold['results'][name] = metrics(actual, prediction)
            fold.setdefault('routing', {})[name] = routing
            value = pooled[name]
            value['actual'].extend(actual); value['prediction'].extend(prediction)
            value['supported'].extend(supported); value['inside_bounds'].extend(bounds)
            value['ids'].extend(held['aptSeq'])
        folds.append(fold)
        print('Completed', 'identifier stress' if stress else 'development window', label, flush=True)
    expected = data[data['contract_date'].ge(protocol['stress']['evaluation_start'])
                    & data['contract_date'].lt(protocol['stress']['evaluation_end_exclusive'])] if stress else data[
        data['contract_date'].ge(protocol['validation_windows'][0][0])
        & data['contract_date'].lt(protocol['development_end_exclusive'])]
    if seen != set(expected['source_csv_row']):
        raise ValueError('Evaluation coverage mismatch')
    results = {}
    for name, value in pooled.items():
        actual = np.asarray(value['actual']); prediction = np.asarray(value['prediction'])
        supported = np.asarray(value['supported']); within = np.asarray(value['inside_bounds'])
        groups = {}
        for key, mask in (('own_history_ge_3', supported), ('own_history_lt_3', ~supported),
                          ('supported_and_in_fold_training_bounds', supported & within),
                          ('outside_fold_training_bounds', ~within)):
            groups[key] = metrics(actual[mask], prediction[mask]) if mask.any() else None
        per_id = []
        id_values = np.asarray(value['ids'])
        for identifier in sorted(set(value['ids'])):
            mask = id_values == identifier
            per_id.append({'apartment_id': identifier, **metrics(actual[mask], prediction[mask])})
        results[name] = {'pooled': metrics(actual, prediction), 'groups': groups,
                         'per_id_aggregate': per_id,
                         'folds': [{**fold['partition'], **fold['results'][name]} for fold in folds]}
    return {'results': results, 'partitions': folds,
            'distinct_ids': len(set(next(iter(pooled.values()))['ids'])),
            'evaluation_row_set_sha256': hashlib.sha256('\n'.join(sorted(seen)).encode()).hexdigest()}


def run(root=ROOT):
    root = Path(root); output = root / REPORT / 'validation.json'
    if output.exists():
        raise ValueError('Read the recorded comparison; no result overwrites')
    protocol = json.loads((root / PROTOCOL).read_text())
    protocol_digest = sha(root, PROTOCOL)
    verify_protocol(root, protocol)
    eligibility = event_eligibility(root)
    before = {name: sha(root, name) for name in PROTECTED}
    source = read_rows(root / OUTPUT)
    data, reserved, excluded = development_data(source, protocol)
    data = attach_roads(data, read_rows(root / ROAD_FILE), [row['source_csv_row'] for row in source])
    data = calendar_features(join_rates(data, read_rows(root / RATES)))
    rate_violations = int(data['rate_available_from'].gt(data['contract_date']).sum())
    if rate_violations:
        raise ValueError('Future rate attached to a query')
    temporal = evaluate(data, protocol, protocol['candidates'])
    screening = screen({'baseline': temporal['results']['split_residual'],
                         **{k: v for k, v in temporal['results'].items() if k != 'split_residual'}}, protocol)
    passers = [name for name, value in screening.items() if value['advance_for_further_research']]
    group = evaluate(data, protocol, ['split_residual'] + passers, stress=True) if passers else None
    if passers:
        decision = {'status': 'additional_review_required', 'screen_passers': passers,
                    'production_policy_changed': False,
                    'reason': 'Development screen alone cannot replace the frozen candidate or enable prices.'}
    else:
        decision = {'status': 'retain_existing_split_residual', 'screen_passers': [],
                    'production_policy_changed': False,
                    'reason': 'No added-context candidate met the predefined development improvement screen.'}
    verify_protocol(root, protocol)
    if before != {name: sha(root, name) for name in PROTECTED} or sha(root, PROTOCOL) != protocol_digest:
        raise ValueError('Protected artifact or experiment protocol changed')
    report = {'protocol': protocol, 'protocol_sha256': protocol_digest,
              'sklearn_version': sklearn.__version__, 'development_rows': len(data),
              'development_identity_conflict_rows_excluded': excluded,
              'july_september_rows_not_fitted_referenced_or_scored': reserved,
              'event_eligibility': eligibility, 'rate_same_day_or_future_violations': rate_violations,
              'development_rate_levels': sorted(data['base_rate_pct'].unique().tolist()),
              'temporal': temporal, 'screening': screening, 'group_stress': group,
              'group_stress_skip_reason': None if group else 'No candidate passed the predeclared temporal screen.',
              'decision': decision, 'protected_artifacts_sha256': before,
              'protected_artifacts_unchanged': True, 'restricted_inputs_read': False,
              'model_files_written': False, 'per_trade_features_or_predictions_written': False,
              'october_targets_read': False, 'causal_effect_estimated': False,
              'limits': ['Previously inspected development dates, not a new blind final evaluation.',
                         'Excluded-ID paired baseline differs from the earlier all-ID experiment.',
                         'Contemporaneous rates, calendar and age are associations, not causal effects.',
                         'Random forests do not guarantee extrapolation to future time or rate levels.',
                         'Contract-date buffers do not establish actual historical reporting/revision availability.',
                         'Repeated and correlated transactions do not imply independent sample size.',
                         'Per-ID error reports are retrospective aggregates, not price guarantees.',
                         'No additional hyperparameter search or deployment is authorized by this screen.']}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    for name, value in temporal['results'].items():
        print(name, 'MAE', round(value['pooled']['mae_manwon'], 3),
              'within10', round(value['pooled']['within_10_percent_rate'] * 100, 2), flush=True)
    print('Decision:', decision['status'], flush=True)
    return report


if __name__ == '__main__':
    try:
        run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Context comparison stopped; verify fixed inputs or read the recorded result. Source rows withheld.') from None
