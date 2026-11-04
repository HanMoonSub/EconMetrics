"""Independent availability/statistics and paired-result accounting checks."""
from calendar import monthrange
from datetime import date, timedelta
import hashlib
import json
import math
from pathlib import Path
import statistics

import numpy as np
import pandas as pd

from asof_reference_features import asof_features
from candidate_scope_policy import file_digest
from compare_context_features import development_data
from compare_public_features import ROOT, TARGET, read_rows
from compare_segmented_models import attach_roads
from prepare_history_dataset import OUTPUT
from prepare_public_road_attributes import ROAD_FILE


def assumed_day(contract, mode):
    if mode == 'contract_lag': return contract + timedelta(days=31)
    return date(contract.year, contract.month, monthrange(contract.year, contract.month)[1]) + timedelta(days=31)


def audit(root=ROOT):
    root = Path(root); folder = root / 'reports/reference_updates_20261103'
    p = json.loads((root / 'model_training/reference_update_protocol_20261103.json').read_text())
    r = json.loads((folder / 'validation.json').read_text())
    source = read_rows(root / OUTPUT)
    data, _, _ = development_data(source, p)
    data = attach_roads(data, read_rows(root / ROAD_FILE), [row['source_csv_row'] for row in source])
    records = data.to_dict('records')
    query = data.iloc[::max(1, len(data)//36)].drop(columns=TARGET).copy()
    checked = 0
    for mode in ('contract_lag', 'monthly_mature'):
        observed, _ = asof_features(data, query, p, mode)
        for index, q in query.iterrows():
            day = q['contract_date'].date(); low = day - timedelta(days=365); high = day - timedelta(days=30)
            eligible = [row for row in records if low <= row['contract_date'].date() < high
                        and assumed_day(row['contract_date'].date(), mode) <= day]
            own = [row for row in eligible if row['aptSeq'] == q['aptSeq']]
            peer = [row for row in eligible if row['aptSeq'] != q['aptSeq'] and q['public_road_code']
                    and row['public_road_code'] == q['public_road_code']
                    and q['area'] * .8 <= row['area'] <= q['area'] * 1.2
                    and abs(row['built_year'] - q['built_year']) <= 10]
            if (observed.loc[index,'hist_complex_count'] != len(own)
                    or observed.loc[index,'peer_road_count'] != len(peer)
                    or observed.loc[index,'peer_road_complexes'] != len({row['aptSeq'] for row in peer})):
                raise ValueError('Independent available-row count mismatch')
            expected = statistics.median(row[TARGET]/row['area'] for row in own) if len(own) >= 3 else np.nan
            actual = observed.loc[index,'hist_complex_ppsm_median']
            if not (pd.isna(expected) and pd.isna(actual)) and not math.isclose(expected, actual, abs_tol=1e-10):
                raise ValueError('Independent own unit-price median mismatch')
            checked += 1
    for fold in r['folds']:
        start = date.fromisoformat(fold['partition']['validation_start']); cutoff = start - timedelta(days=30)
        monthly = [row for row in records if row['contract_date'].date() < cutoff
                   and assumed_day(row['contract_date'].date(),'monthly_mature') <= start]
        fingerprint = hashlib.sha256('\n'.join(sorted(row['source_csv_row'] for row in monthly)).encode()).hexdigest()
        if (len(monthly) != fold['partition']['monthly_training_rows']
                or fingerprint != fold['partition']['monthly_training_row_set_sha256']
                or fold['partition']['monthly_max_assumed_label_availability'] > start.isoformat()):
            raise ValueError('Monthly training label availability mismatch')
    prior = json.loads((root / 'reports/context_comparison_20261103/validation.json').read_text())
    if prior['temporal']['evaluation_row_set_sha256'] != r['evaluation_row_set_sha256']:
        raise ValueError('Development evaluation cohort changed')
    for name, result in r['results'].items():
        pooled = result['pooled']; parts = result['per_id']
        for items in (parts, [f['results'][name] for f in r['folds']]):
            if (sum(x['rows'] for x in items) != pooled['rows']
                    or sum(x['within_10_percent_count'] for x in items) != pooled['within_10_percent_count']
                    or not math.isclose(sum(x['rows'] * x['mae_manwon'] for x in items) / pooled['rows'], pooled['mae_manwon'], abs_tol=1e-9)):
                raise ValueError('Independent result arithmetic mismatch')
    for prefix, pair in r['within_assumption_comparisons'].items():
        fixed = r['results'][prefix+'_fixed']['pooled']; updated = r['results'][prefix+'_updated']['pooled']
        expected = 1 - updated['mae_manwon']/fixed['mae_manwon']
        if not math.isclose(expected, pair['relative_pooled_mae_reduction'], abs_tol=1e-12):
            raise ValueError('Paired effect arithmetic mismatch')
        common = pair['common_supported']
        if common['fixed']['rows'] != common['updated']['rows'] or common['rows'] != common['fixed']['rows']:
            raise ValueError('Supported intersection cohort mismatch')
    for name, expected in r['protected_files_sha256'].items():
        if file_digest(root/name) != expected: raise ValueError('Existing model or policy changed')
    report = {'independent_available_query_checks': checked, 'mismatches': 0,
              'monthly_training_partitions_checked': len(r['folds']), 'paired_result_conditions_checked': len(r['results']),
              'evaluation_rows_per_condition': r['validation_rows'], 'same_prior_cohort_verified': True,
              'protected_model_and_policy_hashes_match': True, 'models_fitted_in_this_audit': False,
              'october_targets_read': False, 'historical_availability_vintages_proven': False,
              'validation_sha256': file_digest(folder/'validation.json')}
    (folder/'independent_checks.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report))
    return report


if __name__ == '__main__': audit()
