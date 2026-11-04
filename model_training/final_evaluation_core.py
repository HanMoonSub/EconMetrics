"""Paired holdout accounting. Prediction receives request fields, never labels."""
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
import math
import re

import numpy as np

from candidate_scope_policy import evaluation_screen
from compare_public_features import metrics, PUBLIC_TRADE_COLUMNS

DERIVED = {'area', 'built_year', 'price_manwon', 'contract_date', 'source_csv_row', 'identical_raw_row_flag'}
REQUIRED = {'cdealType', 'cdealDay', 'excluUseAr', 'floor', 'buildYear', 'dealAmount',
            'dealYear', 'dealMonth', 'dealDay', 'sggCd', 'umdCd', 'aptSeq', 'source_month', 'collected_at'}


def normalize(raw, policy):
    period = policy['uninspected_evaluation']
    month = period['start_inclusive'][:7].replace('-', '')
    signatures = Counter(json.dumps({k: v for k, v in row.items() if k not in {'source_month', 'collected_at'}},
                                   sort_keys=True) for row in raw)
    observations, cancelled, flagged = [], 0, 0
    for number, row in enumerate(raw, 2):
        if not REQUIRED <= set(row) or set(row) - PUBLIC_TRADE_COLUMNS or set(row) & DERIVED:
            raise ValueError('Unexpected source schema')
        stamp = datetime.fromisoformat(row['collected_at'])
        if (stamp.tzinfo is None or stamp.utcoffset().total_seconds() != 9 * 3600
                or stamp.date().isoformat() < period['collection_not_before']
                or row['sggCd'] != policy['region_code'] or row['source_month'] != month
                or f"{int(row['dealYear']):04d}{int(row['dealMonth']):02d}" != month
                or not re.fullmatch(r'\d{5}', row['umdCd']) or not row['aptSeq']):
            raise ValueError('Source scope or retrieval date mismatch')
        if row['cdealType'].strip() or row['cdealDay'].strip():
            cancelled += 1
            continue
        day = date(int(row['dealYear']), int(row['dealMonth']), int(row['dealDay']))
        if not period['start_inclusive'] <= day.isoformat() < period['end_exclusive']:
            raise ValueError('Wrong evaluation period')
        try:
            values = {key: Decimal(row[name].replace(',', '').strip()) for key, name in
                      [('area', 'excluUseAr'), ('floor', 'floor'), ('built_year', 'buildYear'), ('price', 'dealAmount')]}
        except InvalidOperation:
            raise ValueError('Invalid numeric source text') from None
        if (not all(value.is_finite() for value in values.values()) or values['area'] <= 0 or values['price'] <= 0
                or values['built_year'] <= 0 or values['built_year'] > day.year
                or any(values[key] != values[key].to_integral_value() for key in ('floor', 'built_year'))):
            raise ValueError('Invalid noncancelled trade values')
        if not all(math.isfinite(float(value)) for value in values.values()):
            raise ValueError('Numeric source value exceeds finite model representation')
        signature = json.dumps({k: v for k, v in row.items() if k not in {'source_month', 'collected_at'}}, sort_keys=True)
        duplicate = signatures[signature] > 1
        flagged += duplicate
        observations.append({'source_row': str(number), 'actual_manwon': float(values['price']),
            'identical_raw_row_flag': duplicate, 'source_dong_code': row['sggCd'] + row['umdCd'],
            'request': {'region_code': row['sggCd'], 'apartment_id': row['aptSeq'], 'as_of_date': day.isoformat(),
                        'area': float(values['area']), 'floor': int(values['floor']), 'built_year': int(values['built_year'])}})
    return observations, {'raw_rows': len(raw), 'cancelled_rows': cancelled, 'clean_rows': len(observations),
                           'identical_clean_rows_flagged': flagged, 'rows_deduplicated': 0,
                           'cancellations_rechecked_in_this_snapshot': True,
                           'revision_history_complete': False}


def score(observations, candidate, baseline_predict, accounting, synthetic=False):
    if accounting['clean_rows'] != len(observations) or accounting['raw_rows'] != len(observations) + accounting['cancelled_rows']:
        raise ValueError('Raw/clean/cancelled accounting mismatch')
    requests = [dict(row['request']) for row in observations]
    results = candidate.predict_research(requests)
    if len(results) != len(requests):
        raise ValueError('Candidate omitted evaluation rows')
    eligible, excluded, reasons, warning_counts = [], [], Counter(), Counter()
    history, dong_conflicts = Counter(), 0
    for index, (request, result) in enumerate(zip(requests, results)):
        expected = candidate.policy.assess(request)
        if (result['scope'] != expected or result['candidate_price_available'] is not False
                or result['research_only'] is not True):
            raise ValueError('Candidate changed scope or enabled serving prices')
        count = expected['own_trade_rows']
        history['unknown' if count is None else str(count) if count < 3 else '3_or_more'] += 1
        warning_counts.update(expected['warnings'])
        item = candidate.policy.items.get(request['apartment_id'])
        if item and item['dong_code'] != observations[index]['source_dong_code']:
            dong_conflicts += 1
        prediction = result['research_prediction_manwon']
        if expected['research_scope_eligible']:
            if prediction is None or not math.isfinite(prediction) or prediction <= 0:
                raise ValueError('Eligible candidate prediction missing or invalid')
            eligible.append(index)
        else:
            if prediction is not None:
                raise ValueError('Excluded candidate has a prediction')
            excluded.append(index); reasons.update(expected['blocking_reasons'])
    baseline = np.asarray(baseline_predict([requests[i] for i in eligible]), dtype=float) if eligible else np.array([])
    if baseline.shape != (len(eligible),) or not np.isfinite(baseline).all() or (baseline <= 0).any():
        raise ValueError('Invalid same-row baseline predictions')
    actual = np.array([observations[i]['actual_manwon'] for i in eligible])
    prediction = np.array([results[i]['research_prediction_manwon'] for i in eligible])
    ids = np.array([requests[i]['apartment_id'] for i in eligible])
    paired = {'candidate': metrics(actual, prediction), 'baseline': metrics(actual, baseline)} if eligible else None
    per_id = []
    for identifier in sorted(set(ids)):
        mask = ids == identifier
        per_id.append({'apartment_id': identifier, 'candidate': metrics(actual[mask], prediction[mask]),
                       'baseline': metrics(actual[mask], baseline[mask])})
    excluded_ids = Counter(requests[i]['apartment_id'] for i in excluded)
    excluded_rows = [{'apartment_id': identifier, 'rows': excluded_ids[identifier],
                      'blocking_reason_counts': dict(Counter(reason for i in excluded
                          if requests[i]['apartment_id'] == identifier for reason in results[i]['scope']['blocking_reasons']))}
                     for identifier in sorted(excluded_ids)]
    policy = candidate.policy.policy; period = policy['uninspected_evaluation']
    summary = {'eligible_rows': len(eligible), 'distinct_ids': len(set(ids)),
               'within_10_count': paired['candidate']['within_10_percent_count'] if paired else 0,
               'candidate_mae': paired['candidate']['mae_manwon'] if paired else 0.,
               'baseline_mae': paired['baseline']['mae_manwon'] if paired else 0.,
               'same_rows_compared': True, 'per_id_report_present': True, 'excluded_cohort_report_present': True,
               'period_start': period['start_inclusive'], 'period_end_exclusive': period['end_exclusive'],
               'policy_id': policy['policy_id']}
    screen = evaluation_screen(summary, policy)
    data_review = []
    if accounting['identical_clean_rows_flagged']: data_review.append('identical_rows_require_review')
    if dong_conflicts: data_review.append('catalog_dong_disagreement_requires_review')
    return {'synthetic_fixture_only': synthetic, 'period': [period['start_inclusive'], period['end_exclusive']],
            'accounting': accounting, 'eligible_rows': len(eligible), 'excluded_rows': len(excluded),
            'eligible_fraction_of_clean_rows': len(eligible) / len(observations) if observations else None,
            'distinct_eligible_ids': len(set(ids)), 'paired_same_row_results': paired, 'per_id_results': per_id,
            'excluded_id_results': excluded_rows, 'blocking_reason_counts': dict(reasons),
            'warning_counts': dict(warning_counts), 'history_support_counts': dict(history),
            'catalog_dong_disagreement_rows': dong_conflicts,
            'screen_summary': summary, 'research_screen': screen, 'data_review_reasons': data_review,
            'qualifies_for_manual_review': screen['meets_research_screen'] and not data_review and not synthetic,
            'candidate_prices_enabled': False, 'per_trade_predictions_written': False,
            'interpretation': 'Aggregate screen only. No automatic deployment or inference of causal effects.'}
