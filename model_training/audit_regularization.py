"""Independent aggregate/selection arithmetic and frozen-artifact checks."""
import json
import math
from pathlib import Path
import statistics

from candidate_scope_policy import file_digest
from compare_public_features import ROOT


def audit(root=ROOT):
    root = Path(root); folder = root / 'reports/regularization_20261103'
    p = json.loads((root / 'model_training/regularization_protocol_20261103.json').read_text())
    r = json.loads((folder / 'validation.json').read_text())
    prior = json.loads((root / 'reports/context_comparison_20261103/validation.json').read_text())
    if r['evaluation_row_set_sha256'] != prior['temporal']['evaluation_row_set_sha256']:
        raise ValueError('Paired evaluation row sets differ')
    rules = p['selection_rule']; results = r['results']; base = results['baseline']
    gap = lambda value: statistics.mean(max(0, f['supported_validation_mae'] - f['supported_train_mae']) for f in value['folds'])
    passing = []
    for name, value in results.items():
        pooled = value['pooled']; folds = value['folds']; per_id = value['per_id']
        if sum(x['validation']['rows'] for x in folds) != pooled['rows'] or sum(x['rows'] for x in per_id) != pooled['rows']:
            raise ValueError('Aggregate row count mismatch')
        for parts in (per_id, [x['validation'] for x in folds]):
            mae = sum(x['mae_manwon'] * x['rows'] for x in parts) / pooled['rows']
            if not math.isclose(mae, pooled['mae_manwon'], abs_tol=1e-9): raise ValueError('Aggregate MAE mismatch')
            if sum(x['within_10_percent_count'] for x in parts) != pooled['within_10_percent_count']:
                raise ValueError('Within-ten counts mismatch')
        for fold in folds:
            for forest in fold['complexity'].values():
                configured = p['configurations'][name]
                if forest['trees'] != 300 or forest['min_samples_leaf'] != configured['min_samples_leaf']:
                    raise ValueError('Fitted forest configuration mismatch')
                if configured['max_depth'] is not None and forest['max_depth'] > configured['max_depth']:
                    raise ValueError('Actual fitted depth exceeds declared cap')
        if name == 'baseline': continue
        reduction = 1 - gap(value) / gap(base)
        good_windows = sum(f['validation']['mae_manwon'] <= b['validation']['mae_manwon'] * rules['noninferior_window_mae_ratio']
                           for f, b in zip(value['folds'], base['folds']))
        expected = (pooled['mae_manwon'] <= base['pooled']['mae_manwon']
                    and pooled['within_10_percent_rate'] >= base['pooled']['within_10_percent_rate']
                    and value['supported']['mae_manwon'] <= base['supported']['mae_manwon']
                    and reduction >= rules['minimum_mean_supported_gap_reduction']
                    and good_windows >= rules['minimum_noninferior_windows']
                    and max(f['validation']['mae_manwon'] for f in folds) <=
                        max(f['validation']['mae_manwon'] for f in base['folds']) * rules['maximum_worst_window_mae_ratio'])
        recorded = r['decision']['candidate_checks'][name]
        if expected != recorded['qualifies_for_further_research'] or not math.isclose(reduction, recorded['mean_supported_gap_reduction'], abs_tol=1e-12):
            raise ValueError('Independent selection/gap arithmetic mismatch')
        if expected: passing.append(name)
    selected = min(passing, key=lambda name: results[name]['pooled']['mae_manwon']) if passing else 'baseline'
    if selected != r['decision']['selected_for_further_research']: raise ValueError('Selected model mismatch')
    for name, expected in r['protected_files_sha256'].items():
        if file_digest(root / name) != expected: raise ValueError('Protected candidate or policy changed')
    checks = {'candidate_aggregate_checks': len(results), 'folds_per_candidate': len(base['folds']),
              'evaluation_rows_per_candidate': base['pooled']['rows'],
              'evaluation_row_set_matches_prior': True, 'independent_decision_matches': True,
              'actual_depth_caps_verified': True, 'protected_artifacts_unchanged': True,
              'models_fitted_or_scored_in_this_audit': False, 'october_targets_read': False,
              'validation_sha256': file_digest(folder / 'validation.json')}
    (folder / 'independent_checks.json').write_text(json.dumps(checks, indent=2) + '\n')
    print(json.dumps(checks))
    return checks


if __name__ == '__main__': audit()
