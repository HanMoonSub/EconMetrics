"""Date/ID-only reference-age diagnostic; no model fit or price arithmetic."""
from bisect import bisect_left
from collections import defaultdict
import csv
from datetime import date, timedelta
import json
from pathlib import Path

import numpy as np

from candidate_scope_policy import CandidateScopePolicy
from compare_public_features import ROOT
from frozen_candidate import hypothetical_requests
from prepare_history_dataset import OUTPUT


def summarize(queries, dates, pool_end):
    ages, gaps = [], []
    for identifier, day in queries:
        lower = day - timedelta(days=365); upper = min(day - timedelta(days=30), pool_end)
        ordered = dates.get(identifier, [])
        low, high = bisect_left(ordered, lower), bisect_left(ordered, upper)
        if high - low < 3: continue
        ages.append((day - ordered[high - 1]).days)
        gaps.append(max(0, (day - timedelta(days=30) - pool_end).days))
    if not ages:
        return {'supported_queries': 0, 'last_own_reference_age_median_days': None,
                'last_own_reference_age_p90_days': None, 'last_own_reference_older_than_60_days': 0,
                'reference_pool_coverage_gap_median_days': None, 'reference_pool_coverage_gap_max_days': None}
    return {'supported_queries': len(ages),
            'last_own_reference_age_median_days': float(np.median(ages)),
            'last_own_reference_age_p90_days': float(np.percentile(ages, 90)),
            'last_own_reference_older_than_60_days': sum(value > 60 for value in ages),
            'reference_pool_coverage_gap_median_days': float(np.median(gaps)),
            'reference_pool_coverage_gap_max_days': max(gaps)}


def run(root=ROOT):
    root = Path(root); rows = []
    with (root / OUTPUT).open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            if row['aptSeq'] != '43113-51':
                rows.append((row['aptSeq'], date.fromisoformat(row['contract_date'])))
    training = [(identifier, day) for identifier, day in rows if day < date(2026,4,1)]
    held = [(identifier, day) for identifier, day in rows if date(2026,5,1) <= day < date(2026,7,1)]
    train_dates, all_dates = defaultdict(list), defaultdict(list)
    for identifier, day in rows:
        if day < date(2026,10,1): all_dates[identifier].append(day)
        if day < date(2026,4,1): train_dates[identifier].append(day)
    for mapping in (train_dates, all_dates):
        for dates in mapping.values(): dates.sort()
    policy = CandidateScopePolicy(root)
    requests = hypothetical_requests(policy)
    planned = [(r['apartment_id'], date.fromisoformat(r['as_of_date'])) for r in requests
               if policy.assess(r)['research_scope_eligible']]
    report = {'training_date_queries': summarize(training, train_dates, date(2026,4,1)),
              'may_june_validation_queries': summarize(held, train_dates, date(2026,4,1)),
              'planned_october_hypothetical_requests': summarize(planned, all_dates, date(2026,10,1)),
              'planned_queries_are_not_observed_october_trades': True,
              'price_values_used': False, 'models_fitted_loaded_or_scored': False,
              'actual_october_trade_rows_read': False, 'restricted_inputs_read': False,
              'interpretation': 'A reference-availability design difference, not an accuracy comparison or proof of why errors increased.'}
    folder = root / 'reports/regularization_20261103'; folder.mkdir(parents=True,exist_ok=True)
    (folder/'reference_age.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report))
    return report


if __name__ == '__main__': run()
