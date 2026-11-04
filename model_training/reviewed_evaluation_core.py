"""Score sealed, previously saved forecasts. Never imports or calls a model.

This release exercises outcome adjudication only with synthetic fixtures.
Source completeness and transaction linkage need a separately reviewed adapter.
"""
from collections import Counter
from datetime import date, datetime, timedelta
import math

from compare_public_features import metrics

REQUEST_FIELDS = {'region_code', 'apartment_id', 'as_of_date', 'area', 'floor', 'built_year'}
STATUSES = {'matched', 'unmatched', 'cancelled', 'ambiguous'}


def stamp(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() != timedelta(hours=9):
        raise ValueError('Seoul timestamp with timezone required')
    return result


def positive(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError('Finite positive price required')
    return value


def validate_request(request):
    if not isinstance(request, dict) or set(request) != REQUEST_FIELDS:
        raise ValueError('Only six price-free request fields accepted')
    day = date.fromisoformat(request['as_of_date'])
    if day.isoformat() != request['as_of_date']:
        raise ValueError('Canonical date required')
    if request['region_code'] != '43113' or not isinstance(request['apartment_id'], str) or not request['apartment_id']:
        raise ValueError('Invalid region or apartment ID')
    for key in ('area', 'floor', 'built_year'):
        value = request[key]
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                or key != 'area' and not isinstance(value, int)):
            raise ValueError('Invalid request feature')
    return day


def score_saved(events, outcomes, seal, protocol):
    """Paired request-cohort diagnostic, not October/population final evaluation.

    Every registered request needs an outcome status, including blocked requests.
    Callers must validate the immutable on-disk seal before calling this function.
    No inference, reference refresh, model selection or automatic activation here.
    """
    if (seal['protocol_id'] != protocol['protocol_id']
            or seal['event_count'] != len(events)
            or not stamp(protocol['recorded_at']) <= stamp(seal['sealed_at'])
            or stamp(seal['sealed_at']).date().isoformat() < protocol['forecast_end_exclusive']):
        raise ValueError('Cohort seal or protocol mismatch')
    if set(outcomes) != {'first_access_at', 'rows', 'synthetic_fixture_only'}:
        raise ValueError('Unexpected outcome schema')
    if outcomes['synthetic_fixture_only'] is not True:
        raise ValueError('Real outcome adapter has not been reviewed in this release')
    access = stamp(outcomes['first_access_at'])
    if access <= stamp(seal['sealed_at']) or access.date().isoformat() < protocol['outcomes_not_before']:
        raise ValueError('Labels accessed before cohort sealed or maturity buffer')
    by_id = {event['event_id']: event for event in events}
    labels = {row['event_id']: row for row in outcomes['rows']}
    if len(by_id) != len(events) or len(labels) != len(outcomes['rows']) or set(labels) != set(by_id):
        raise ValueError('Missing, duplicate or extra cohort outcomes')
    actual, candidate, baseline, ids = [], [], [], []
    statuses, exclusions, warnings, locators = Counter(), Counter(), Counter(), set()
    excluded_ids = Counter()
    for identifier, event in by_id.items():
        request = event['request']; day = validate_request(request)
        made = stamp(event['recorded_at'])
        if (not stamp(protocol['recorded_at']) <= made <= stamp(seal['sealed_at'])
                or made.date() != day
                or not protocol['forecast_start_inclusive'] <= day.isoformat() < protocol['forecast_end_exclusive']):
            raise ValueError('Backdated or out-of-period forecast')
        row = labels[identifier]
        if set(row) != {'event_id', 'status', 'match'} or row['status'] not in STATUSES:
            raise ValueError('Invalid outcome status')
        statuses[row['status']] += 1
        checks = event['input_checks']
        warnings.update(checks['warnings'])
        if not checks['input_checks_passed']:
            if (event['candidate_manwon'] is not None or event['baseline_manwon'] is not None
                    or row['status'] == 'matched' or row['match'] is not None):
                raise ValueError('Blocked request has a price or matched label')
            exclusions.update(checks['blocking_reasons'])
            excluded_ids[request['apartment_id']] += 1
            continue
        if checks['blocking_reasons'] or checks['own_trade_rows'] is None or checks['own_trade_rows'] < 3:
            raise ValueError('Unsupported saved forecast')
        positive(event['candidate_manwon']); positive(event['baseline_manwon'])
        if row['status'] != 'matched':
            if row['match'] is not None:
                raise ValueError('Unmatched status carries a target')
            exclusions['outcome_' + row['status']] += 1
            excluded_ids[request['apartment_id']] += 1
            continue
        match = row['match']
        if set(match) != {'request_features', 'contract_date', 'actual_manwon', 'source_locator', 'identical_raw_row_flag'}:
            raise ValueError('Unexpected matched target fields')
        expected = {k: v for k, v in request.items() if k != 'as_of_date'}
        target_day = date.fromisoformat(match['contract_date'])
        if (match['request_features'] != expected or not day < target_day <= day + timedelta(days=protocol['horizon_days'])
                or target_day.isoformat() != match['contract_date']
                or match['identical_raw_row_flag'] is not False
                or not isinstance(match['source_locator'], str) or not match['source_locator']
                or match['source_locator'] in locators):
            raise ValueError('Unproven, repeated or mismatched outcome linkage')
        locators.add(match['source_locator'])  # source position, never an aptSeq transaction ID
        actual.append(positive(match['actual_manwon']))
        candidate.append(event['candidate_manwon']); baseline.append(event['baseline_manwon'])
        ids.append(request['apartment_id'])
    paired = {'candidate': metrics(actual, candidate), 'baseline': metrics(actual, baseline)} if actual else None
    per_id = []
    for identifier in sorted(set(ids)):
        indices = [i for i, value in enumerate(ids) if value == identifier]
        per_id.append({'apartment_id': identifier, **{name: metrics([actual[i] for i in indices],
            [values[i] for i in indices]) for name, values in [('candidate', candidate), ('baseline', baseline)]}})
    rule = protocol['screen']
    reduction = (1 - paired['candidate']['mae_manwon'] / paired['baseline']['mae_manwon']
                 if paired and paired['baseline']['mae_manwon'] > 0 else None)
    checks = {'minimum_rows': len(actual) >= rule['minimum_matched_requests'],
              'minimum_ids': len(set(ids)) >= rule['minimum_distinct_ids'],
              'within_10_percent': bool(paired and paired['candidate']['within_10_percent_rate'] >= rule['minimum_within_10_percent_rate']),
              'relative_mae_reduction': reduction is not None and reduction >= rule['minimum_relative_mae_reduction']}
    return {'synthetic_fixture_only': True, 'evaluation_kind': 'prospective_request_cohort_fixture',
            'registered_requests': len(events), 'saved_forecasts': sum(e['candidate_manwon'] is not None for e in events),
            'matched_requests': len(actual), 'excluded_requests': len(events) - len(actual),
            'coverage_of_registered_requests': len(actual) / len(events) if events else None,
            'outcome_status_counts': dict(statuses), 'exclusion_reason_counts': dict(exclusions),
            'excluded_id_counts': dict(excluded_ids), 'warning_counts': dict(warnings),
            'paired_same_row_results': paired, 'per_id_results': per_id,
            'relative_mae_reduction': reduction, 'engineering_screen_checks': checks,
            'meets_fixture_screen': all(checks.values()), 'qualifies_for_model_adoption': False,
            'serving_enabled': False, 'final_evaluation_complete': False,
            'interpretation': 'Synthetic request-cohort arithmetic only; no population accuracy, significance or causal claim.'}
