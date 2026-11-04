"""Independent source-date and aggregate arithmetic checks; no model fitting."""
import csv
from datetime import date
import hashlib
import json
import math
from pathlib import Path

import pandas as pd

from compare_context_features import PROTOCOL, REPORT, PROTECTED, ROOT, sha
from compare_history_features import RATES, join_rates
from contextual_trade_models import CALENDAR, calendar_features
from prepare_history_dataset import OUTPUT


def rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def audit(root=ROOT):
    root = Path(root)
    protocol = json.loads((root / PROTOCOL).read_text())
    result = json.loads((root / REPORT / 'validation.json').read_text())
    lock = json.loads((root / REPORT / 'protocol_lock.json').read_text())
    if lock['protocol_sha256'] != sha(root, PROTOCOL) or result['protocol_sha256'] != sha(root, PROTOCOL):
        raise ValueError('Experiment and pre-run lock disagree')
    source = rows(root / OUTPUT)
    selected = [row for row in source if '2024-01-01' <= row['contract_date'] < '2026-07-01'
                and row['aptSeq'] != '43113-51']
    query = pd.DataFrame([{key: row[key] for key in ('contract_date', 'built_year')} for row in selected])
    query['contract_date'] = pd.to_datetime(query['contract_date'])
    query['built_year'] = pd.to_numeric(query['built_year'])
    rates = rows(root / RATES)
    computed = calendar_features(join_rates(query, rates))
    differences = []
    for index, row in enumerate(selected):
        day = date.fromisoformat(row['contract_date'])
        prior = [event for event in rates if event['change_date'] < row['contract_date']]
        chosen = max(prior, key=lambda event: event['change_date'])
        angle = math.tau * (day.month - 1) / 12
        expected = [(day - date(2024, 1, 1)).days, math.sin(angle), math.cos(angle),
                    day.year - int(row['built_year']), float(chosen['value_pct'])]
        actual = [computed.iloc[index][name] for name in CALENDAR + ['base_rate_pct']]
        differences.extend(abs(a - b) for a, b in zip(actual, expected))
    if max(differences) > 1e-12:
        raise ValueError('Independent rate/calendar calculation mismatch')
    temporal = result['temporal']; aggregate_checks = 0
    expected_evaluation = [row for row in selected if row['contract_date'] >= '2025-01-01']
    for name in protocol['candidates']:
        value = temporal['results'][name]
        total = value['pooled']; grouped = value['per_id_aggregate']; folds = value['folds']
        if total['rows'] != len(expected_evaluation) or sum(item['rows'] for item in grouped) != total['rows']:
            raise ValueError('Evaluation count mismatch')
        if sum(item['within_10_percent_count'] for item in grouped) != total['within_10_percent_count']:
            raise ValueError('Per-ID success counts mismatch')
        if sum(item['within_10_percent_count'] for item in folds) != total['within_10_percent_count']:
            raise ValueError('Per-window success counts mismatch')
        for units in (grouped, folds):
            weighted = sum(item['mae_manwon'] * item['rows'] for item in units) / total['rows']
            if not math.isclose(weighted, total['mae_manwon'], rel_tol=1e-12, abs_tol=1e-9):
                raise ValueError('Aggregate MAE arithmetic mismatch')
        for (start, end), fold in zip(protocol['validation_windows'], folds):
            expected = sum(start <= row['contract_date'] < end for row in selected)
            if fold['rows'] != expected:
                raise ValueError('Independent window coverage mismatch')
        base = temporal['results']['split_residual']
        if name != 'split_residual':
            rule = protocol['advance_rule']
            expected = (1 - total['mae_manwon'] / base['pooled']['mae_manwon'] >= rule['minimum_relative_mae_reduction']
                        and all(a['mae_manwon'] < b['mae_manwon'] for a, b in zip(folds, base['folds']))
                        and total['within_10_percent_rate'] >= base['pooled']['within_10_percent_rate'])
            if result['screening'][name]['advance_for_further_research'] != expected:
                raise ValueError('Independent screen calculation mismatch')
        aggregate_checks += 1
    if result['development_rows'] != len(selected):
        raise ValueError('Development source selection mismatch')
    for name in PROTECTED:
        if sha(root, name) != result['protected_artifacts_sha256'][name]:
            raise ValueError('Protected model or frozen policy changed')
    report = {'development_rows_checked': len(selected),
              'evaluation_rows_checked_per_candidate': len(expected_evaluation),
              'rate_and_calendar_values_checked': len(differences),
              'max_absolute_feature_difference': float(max(differences)),
              'candidate_aggregate_and_screen_checks': aggregate_checks,
              'protocol_matches_pre_run_lock': True,
              'protected_artifacts_unchanged': True,
              'models_fitted_or_loaded_in_this_audit': False,
              'reserved_target_values_parsed': False,
              'restricted_inputs_read': False,
              'validation_sha256': sha(root, REPORT + '/validation.json')}
    (root / REPORT / 'independent_checks.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))
    return report


if __name__ == '__main__': audit()
