"""Source-only scope preflight with hypothetical October dates, never targets."""
import argparse
from collections import Counter
import csv
from datetime import date, timedelta
import hashlib
import json

from candidate_scope_policy import CandidateScopePolicy, ROOT, POLICY, monthly_plan

REPORT = 'reports/model_scope_policy_20261102/preflight.json'


def run(root=ROOT):
    output = root / REPORT
    if output.exists():
        raise ValueError('Read the archived preflight; results cannot be overwritten')
    checker = CandidateScopePolicy(root)
    representatives, refs, excluded = {}, [], 0
    with (root/'data/processed/trades_expanded_20261031.csv').open(encoding='utf-8-sig') as handle:
        for row in csv.DictReader(handle):
            if row['contract_date'] >= checker.policy['reference']['pool_end_exclusive']:
                excluded += 1;continue
            identifier = row['aptSeq']
            if row['contract_date'] < checker.policy['reference']['training_end_exclusive']:
                representatives.setdefault(identifier, {'area':float(row['area']), 'floor':int(row['floor']),
                                                          'built_year':int(row['built_year'])})
            if identifier not in checker.policy['scope']['known_conflict_ids']:
                refs.append((identifier,date.fromisoformat(row['contract_date'])))
    if set(representatives) != set(checker.items):
        raise ValueError('Representative source IDs differ from catalog')
    periods, compared = [], 0
    for day in [date(2026,10,1),date(2026,10,31)]:
        reasons, warnings = Counter(), Counter()
        eligible = 0
        for identifier, fields in representatives.items():
            request = {'region_code':'43113','apartment_id':identifier,'as_of_date':day.isoformat(),**fields}
            result = checker.assess(request)
            lower, upper = day-timedelta(days=365), day-timedelta(days=30)
            expected = sum(key==identifier and lower<=observed<upper for key,observed in refs)
            if result['own_trade_rows'] != expected or result['candidate_price_available']:
                raise ValueError('Independent preflight count or activation guard mismatch')
            compared += 1;eligible += int(result['research_scope_eligible'])
            reasons.update(result['blocking_reasons']);warnings.update(result['warnings'])
        periods.append({'hypothetical_date':day.isoformat(),'requests':len(representatives),
                        'research_scope_eligible':eligible,'research_scope_ineligible':len(representatives)-eligible,
                        'blocking_reason_counts':dict(reasons),'warning_counts':dict(warnings),
                        'candidate_prices_available':0})
    report = {'policy_id':checker.policy['policy_id'],
              'policy_sha256':hashlib.sha256((root/POLICY).read_bytes()).hexdigest(),
              'interpretation':'378 hypothetical requests using pre-September feature examples and October dates. Not actual October trades, model predictions, or accuracy evaluation.',
              'hypothetical_request_checks':compared,'independent_history_count_mismatches':0,
              'reference_rows_after_conflict_exclusion':len(refs),'rows_outside_reference_pool_excluded':excluded,
              'periods':periods,'monthly_collection_plans':[monthly_plan(2026,m) for m in [10,11,12]],
              'october_targets_read':False,'predictions_computed':False,'models_trained':False,
              'production_activated':False,'restricted_inputs_read':False,
              'per_apartment_or_transaction_outputs_written':False}
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print('Hypothetical scope checks:',compared,'; independent count mismatches: 0; prices enabled: 0')
    for period in periods:
        print(period['hypothetical_date'],'research-scope eligible:',period['research_scope_eligible'], '/',period['requests'])
    return report


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        run()
    except (ValueError,KeyError,OSError,TypeError):
        raise SystemExit('Scope preflight stopped: verify frozen policy and source hashes; no source rows printed.') from None
