"""Frozen scope/update checks; no inference, target scoring, or activation.

Assessment inputs are proposed request features. Support counts, source flags,
and bounds are computed from pinned local sources, never client assertions.
"""
import calendar
import csv
from datetime import date, timedelta
import hashlib
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
POLICY = 'model_training/candidate_scope_policy_20261102.json'
LOCK = 'reports/model_scope_policy_20261102/freeze_manifest.json'
FIELDS = {'region_code', 'apartment_id', 'as_of_date', 'area', 'floor', 'built_year'}


def file_digest(path):
    path = Path(path); raw = path.read_bytes()
    return hashlib.sha256(raw.replace(b'\r\n', b'\n') if path.suffix == '.csv' else raw).hexdigest()


def monthly_plan(year, month):
    if isinstance(year, bool) or isinstance(month, bool) or not isinstance(year, int) or not isinstance(month, int):
        raise ValueError('Integer year/month required')
    start = date(year, month, 1)
    end = date(year, month, calendar.monthrange(year, month)[1])
    return {'month': start.strftime('%Y-%m'), 'month_end': end.isoformat(),
            'collection_eligible_on': (end + timedelta(days=30)).isoformat(),
            'automatic_collection_scheduled': False, 'automatic_retraining': False,
            'automatic_activation': False, 'reporting_completeness_guaranteed': False}


class CandidateScopePolicy:
    def __init__(self, root=ROOT):
        self.root = Path(root).resolve()
        raw = (self.root / POLICY).read_bytes()
        lock = json.loads((self.root / LOCK).read_text())
        if hashlib.sha256(raw).hexdigest() != lock['policy_sha256']:
            raise ValueError('Frozen policy changed')
        self.policy = json.loads(raw)
        p = self.policy
        if (p['policy_id'] != 'final-evaluation-scope-20261102' or p['state'] != 'research_only'
                or p['candidate'] != 'split_residual' or p['region_code'] != '43113'
                or p['candidate_prices_enabled'] or p['restricted_inputs_allowed']
                or p['update']['automatic_activation'] or p['update']['automatic_retraining']):
            raise ValueError('Only the recorded research policy can be loaded')
        if (p['update']['collection_delay_days_after_month_end'] != 30
                or p['update']['immutable_snapshots'] is not True):
            raise ValueError('Snapshot update rules changed')
        required_sources = {'data/processed/trades_expanded_20261031.csv',
            'data/processed/apartment_catalog_reviewed_20261102.json',
            'model_training/segmented_protocol_20261102.json',
            'reports/building_review_20261027/trade_register_review.csv', 'backend/model.pkl','backend/metadata.json'}
        if set(p['inputs_sha256']) != required_sources:
            raise ValueError('Missing or unexpected policy source')
        for name, expected in p['inputs_sha256'].items():
            path = (self.root / name).resolve()
            if not path.is_relative_to(self.root) or file_digest(path) != expected:
                raise ValueError('Pinned policy source mismatch')
        self.verify_source_rules()

    def verify_source_rules(self):
        p = self.policy
        ref = p['reference']
        original = json.loads((self.root/'model_training/segmented_protocol_20261102.json').read_text())
        if (ref != {'start_inclusive':'2024-01-01','training_end_exclusive':'2026-09-01','pool_end_exclusive':'2026-10-01',
                    'lookback_days':365,'minimum_age_days':30,'minimum_own_rows':3}
                or original['history_features']['minimum_complex_trades'] != ref['minimum_own_rows']):
            raise ValueError('History rules changed without a new policy')
        period = p['uninspected_evaluation']
        if (period['start_inclusive'] != '2026-10-01' or period['end_exclusive'] != '2026-11-01'
                or period['collection_not_before'] != monthly_plan(2026,10)['collection_eligible_on']
                or period['targets_read'] or p['previous_evaluation_period']['reuse_as_final_score'] is not False
                or p['previous_evaluation_period']['may_refit_or_reference_only_after_settings_frozen'] is not True):
            raise ValueError('Uninspected evaluation period changed')
        with (self.root/'reports/building_review_20261027/trade_register_review.csv').open(encoding='utf-8-sig') as handle:
            conflicts = {r['aptSeq'] for r in csv.DictReader(handle) if r['building_review_status']=='review_source_conflict'}
        if conflicts != set(p['scope']['known_conflict_ids']):
            raise ValueError('Known conflict exclusions disagree with evidence')
        if conflicts != set(p['scope']['excluded_from_training_and_reference_ids']):
            raise ValueError('Known conflicts must also be removed from candidate training/reference pools')
        catalog = json.loads((self.root/'data/processed/apartment_catalog_reviewed_20261102.json').read_text())
        self.items = {r['apartment_id']:r for r in catalog['items']}
        if len(self.items) != len(catalog['items']):
            raise ValueError('Repeated public ID in policy catalog')
        self.dates = {key:[] for key in self.items}
        self.rows = []
        # No October rows exist in this source. Read dates, IDs, and physical
        # inputs only; previously evaluated price strings are not parsed here.
        with (self.root/'data/processed/trades_expanded_20261031.csv').open(encoding='utf-8-sig') as handle:
            for row in csv.DictReader(handle):
                if not ref['start_inclusive'] <= row['contract_date'] < ref['pool_end_exclusive']:
                    continue
                if row['sggCd'] != p['region_code'] or row['aptSeq'] not in self.items or row['cdealType'] or row['cdealDay']:
                    raise ValueError('Invalid reference identity/cancellation')
                if row['aptSeq'] in conflicts:
                    continue
                self.dates[row['aptSeq']].append(date.fromisoformat(row['contract_date']))
                if row['contract_date'] < ref['training_end_exclusive']:
                    self.rows.append({key:row[key] for key in ['aptSeq','area','floor','built_year']})
        for field, bounds in p['scope']['feature_bounds'].items():
            values = [float(r[field]) for r in self.rows]
            if min(values) != bounds['min'] or max(values) != bounds['max']:
                raise ValueError('Frozen physical feature bounds disagree with training source')
        if len(self.rows) != p['source_eligible_training_rows']:
            raise ValueError('Frozen training-source row count changed')
        if sum(map(len,self.dates.values())) != p['source_eligible_reference_rows']:
            raise ValueError('Frozen reference row count changed')

    def assess(self, request):
        if set(request) != FIELDS:
            raise ValueError('Only proposed public-ID request fields are accepted')
        p = self.policy; reasons, warnings = [], []
        if request['region_code'] != p['region_code']:
            reasons.append('outside_region')
        identifier = request['apartment_id']
        if not isinstance(identifier, str) or identifier not in self.items:
            return self.result(reasons+['unknown_apartment'], warnings)
        item = self.items[identifier]
        if item['selection_status'] != 'selectable':
            reasons.append('identity_review_required')
        if identifier in p['scope']['known_conflict_ids']:
            reasons.append('known_identity_source_conflict')
        if item['identity_review_status'] == 'selection_group_reviewed_year_unavailable':
            warnings.append('approval_year_unverified_keep_reported_year')
        elif item['identity_review_status'] == 'not_individually_reviewed':
            warnings.append('physical_identity_not_individually_verified')
        try:
            if not isinstance(request['as_of_date'],str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',request['as_of_date']):
                raise ValueError('Noncanonical date')
            day = date.fromisoformat(request['as_of_date'])
        except (ValueError, TypeError):
            return self.result(reasons+['invalid_date'], warnings)
        period = p['uninspected_evaluation']
        if not period['start_inclusive'] <= day.isoformat() < period['end_exclusive']:
            reasons.append('outside_planned_evaluation_period')
        for key in ['area','floor','built_year']:
            value = request[key]
            valid = (isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)
                     and (key=='area' or isinstance(value,int)))
            if not valid:
                reasons.append('invalid_'+key);continue
            bounds = p['scope']['feature_bounds'][key]
            if not bounds['min'] <= value <= bounds['max']:
                reasons.append('outside_training_'+key)
        if request['built_year'] != item['built_year']:
            reasons.append('reported_year_mismatch')
        ref = p['reference']; lower = day-timedelta(days=ref['lookback_days'])
        upper = day-timedelta(days=ref['minimum_age_days'])
        pool_end = date.fromisoformat(ref['pool_end_exclusive'])
        count = sum(lower <= observed < upper and observed < pool_end for observed in self.dates[identifier])
        if count < ref['minimum_own_rows']:
            reasons.append('insufficient_own_history')
        gap = max(0,(upper-date.fromisoformat(ref['pool_end_exclusive'])).days)
        if gap:
            warnings.append('frozen_reference_gap_research_only')
        return self.result(reasons,warnings,count,gap)

    def result(self,reasons,warnings,count=None,gap=None):
        return {'policy_id':self.policy['policy_id'],'research_scope_eligible':not reasons,
                'blocking_reasons':sorted(set(reasons)),'warnings':sorted(set(warnings)),
                'own_trade_rows':count,'reference_coverage_gap_days':gap,
                'candidate_price_available':False,
                'serving_block_reasons':['new_period_evaluation_pending','candidate_not_integrated']
                    + (['reference_refresh_required'] if gap else []),
                'interpretation':'Technical scope only; no accuracy, confidence, or deployment approval.'}


def evaluation_screen(summary, policy):
    """Screen future aggregate evidence; this function can never enable prices."""
    gate = policy['uninspected_evaluation']; reasons=[]
    required={'eligible_rows','distinct_ids','within_10_count','candidate_mae','baseline_mae',
              'same_rows_compared','per_id_report_present','excluded_cohort_report_present',
              'period_start','period_end_exclusive','policy_id'}
    if set(summary)!=required:
        raise ValueError('Incomplete future evaluation summary')
    for key in ['eligible_rows','distinct_ids','within_10_count']:
        if type(summary[key]) is not int or summary[key]<0:
            raise ValueError('Invalid evaluation counts')
    rows=summary['eligible_rows']
    if summary['within_10_count']>rows or summary['distinct_ids']>rows:
        raise ValueError('Inconsistent evaluation counts')
    for key in ['candidate_mae','baseline_mae']:
        v=summary[key]
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0:
            raise ValueError('Invalid evaluation error')
    if summary['policy_id']!=policy['policy_id'] or (summary['period_start'],summary['period_end_exclusive'])!=(gate['start_inclusive'],gate['end_exclusive']):
        reasons.append('wrong_policy_or_period')
    if rows<gate['minimum_eligible_trades'] or summary['distinct_ids']<gate['minimum_distinct_ids']:
        reasons.append('insufficient_evaluation_support')
    if not rows or summary['within_10_count']/rows<gate['minimum_within_10_percent_rate']:
        reasons.append('within_10_below_screen')
    if summary['baseline_mae']<=0 or 1-summary['candidate_mae']/summary['baseline_mae']<gate['minimum_relative_mae_reduction']:
        reasons.append('mae_reduction_below_screen')
    if any(summary[key] is not True for key in ['same_rows_compared','per_id_report_present','excluded_cohort_report_present']):
        reasons.append('missing_comparable_or_subgroup_report')
    return {'meets_research_screen':not reasons,'blocking_reasons':reasons,'candidate_price_available':False}
