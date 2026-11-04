"""Audit feature eligibility and compare public features in development windows.

Reads only repository public trade/macro inputs. Writes aggregate reports only;
never reads restricted spatial rows or serializes a fitted model.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from build_macro_features import ADDED, enrich

ROOT = Path(__file__).resolve().parents[1]
BASE = ['area', 'floor', 'built_year']
MARKET = ['macro_heungdeok_apt_sale_mom_pct', 'macro_heungdeok_apt_sale_3m_pct']
TARGET = 'price_manwon'
TRADE_PATH = 'model_training/data/apt_trade_heungdeok_clean.csv'
RATES_PATH = 'data/external/macro_20261029/bok_rate_events.csv'
MARKET_PATH = 'data/external/macro_20261029/heungdeok_market_events.csv'
PROTOCOL_PATH = 'model_training/feature_experiment_protocol.json'
PUBLIC_TRADE_COLUMNS = set('''aptDong aptNm aptSeq bonbun bubun buildYear buyerGbn
cdealDay cdealType dealAmount dealDay dealMonth dealYear dealingGbn estateAgentSggNm
excluUseAr floor jibun landCd landLeaseholdGbn rgstDate roadNm roadNmBonbun roadNmBubun
roadNmCd roadNmSeq roadNmSggCd roadNmbCd sggCd slerGbn umdCd umdNm source_month
collected_at area built_year price_manwon contract_date source_csv_row identical_raw_row_flag'''.split())


def read_rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def validate_trades(rows, protocol):
    required = BASE + [TARGET, 'contract_date', 'source_csv_row', 'sggCd', 'umdCd',
                       'aptSeq', 'cdealType', 'cdealDay']
    if not rows or any(not set(required).issubset(row) for row in rows):
        raise ValueError('Missing public trade input fields')
    # Enriched private inputs must never enter this experiment, even accidentally.
    if any(set(row) - PUBLIC_TRADE_COLUMNS for row in rows):
        raise ValueError('Only the original public trade schema is accepted')
    data = pd.DataFrame(rows)
    if (data['sggCd'].ne(protocol['region_code']).any()
            or data['cdealType'].ne('').any() or data['cdealDay'].ne('').any()
            or data['source_csv_row'].eq('').any() or data['source_csv_row'].duplicated().any()
            or not data['umdCd'].str.fullmatch(r'\d{5}').all()
            or data['aptSeq'].eq('').any()):
        raise ValueError('Invalid region, cancellation status or identifiers')
    for name in BASE + [TARGET]:
        data[name] = pd.to_numeric(data[name], errors='raise')
    data['contract_date'] = pd.to_datetime(data['contract_date'], errors='raise')
    if (not np.isfinite(data[BASE + [TARGET]].to_numpy()).all()
            or data['area'].le(0).any() or data[TARGET].le(0).any()
            or data['floor'].mod(1).ne(0).any() or data['built_year'].mod(1).ne(0).any()
            or data['built_year'].le(0).any()
            or data['built_year'].gt(data['contract_date'].dt.year).any()
            or data['contract_date'].lt(protocol['development_start']).any()
            or data['contract_date'].ge(protocol['reserved_end_exclusive']).any()):
        raise ValueError('Invalid trade dates or numeric values')
    return data


def prepare_development(rows, rates, market, protocol):
    data = validate_trades(rows, protocol)
    reserved = data['contract_date'].ge(protocol['development_end_exclusive'])
    reserved_count = int(reserved.sum())
    # Targets and features from July/August never enter fits, metrics or ranking.
    selected = [row for row in rows
                if row['contract_date'] < protocol['development_end_exclusive']]
    joined, summary = enrich(selected, rates, market)
    development = validate_trades(selected, protocol)
    for name in ADDED:
        development[name] = [row[name] for row in joined]
    if summary['publication_after_contract_violations'] or not summary['original_trade_values_preserved']:
        raise ValueError('Macro date alignment or source preservation failed')
    for name in MARKET + ['macro_bok_base_rate_pct']:
        development[name] = pd.to_numeric(development[name], errors='raise')
        if not np.isfinite(development[name]).all():
            raise ValueError('Incomplete macro features cannot be treated as zero')
    development['dong_code'] = development['sggCd'] + development['umdCd']
    return development, reserved_count, summary


def windows(data, protocol):
    previous_end = None
    for start_text, end_text in protocol['validation_windows']:
        start, end = pd.Timestamp(start_text), pd.Timestamp(end_text)
        if (start >= end or start < pd.Timestamp(protocol['development_start'])
                or end > pd.Timestamp(protocol['development_end_exclusive'])
                or previous_end is not None and start < previous_end):
            raise ValueError('Validation windows must be ordered, non-overlapping development dates')
        cutoff = start - pd.Timedelta(days=protocol['training_gap_days'])
        train = data[data['contract_date'] < cutoff].copy()
        validation = data[data['contract_date'].ge(start) & data['contract_date'].lt(end)].copy()
        if train.empty or validation.empty or train['contract_date'].max() >= cutoff:
            raise ValueError('Empty or overlapping chronological partition')
        previous_end = end
        yield start_text, train, validation


def feature_columns(candidate):
    if candidate not in {'baseline', 'dong', 'market', 'dong_market'}:
        raise ValueError('Unknown candidate')
    numeric = BASE + (MARKET if candidate in {'market', 'dong_market'} else [])
    categorical = ['dong_code'] if candidate in {'dong', 'dong_market'} else []
    return numeric, categorical


def make_estimator(candidate, parameters):
    numeric, categorical = feature_columns(candidate)
    transformers = [('numeric', 'passthrough', numeric)]
    if categorical:
        transformers.append(('dong', OneHotEncoder(handle_unknown='ignore', sparse_output=False), categorical))
    return Pipeline([('features', ColumnTransformer(transformers, remainder='drop')),
                     ('forest', RandomForestRegressor(**parameters))])


def metrics(actual, prediction):
    actual, prediction = np.asarray(actual, dtype=float), np.asarray(prediction, dtype=float)
    if len(actual) == 0 or not np.isfinite(prediction).all() or np.any(actual <= 0):
        raise ValueError('Invalid metric inputs')
    error = np.abs(actual - prediction)
    return {'rows': len(actual), 'mae_manwon': float(mean_absolute_error(actual, prediction)),
            'rmse_manwon': float(mean_squared_error(actual, prediction) ** .5),
            'r2': float(r2_score(actual, prediction)) if len(actual) > 1 else None,
            'within_10_percent_count': int((error / actual <= .1).sum()),
            'within_10_percent_rate': float((error / actual <= .1).mean())}


def screen(results, protocol):
    baseline = results['baseline']
    rule = protocol['advance_rule']
    decisions = {}
    for name, result in results.items():
        if name == 'baseline':
            continue
        if len(result['folds']) != len(baseline['folds']) or not result['folds']:
            raise ValueError('Candidates must use the same nonempty validation windows')
        base_mae = baseline['pooled']['mae_manwon']
        reduction = 1 - result['pooled']['mae_manwon'] / base_mae if base_mae > 0 else None
        every_window = all(a['mae_manwon'] < b['mae_manwon']
                           for a, b in zip(result['folds'], baseline['folds']))
        coverage = result['pooled']['within_10_percent_rate'] >= baseline['pooled']['within_10_percent_rate']
        decisions[name] = {'relative_mae_reduction': reduction,
                           'lower_mae_in_every_window': every_window,
                           'no_lower_pooled_within_10_percent_rate': coverage,
                           'advance_for_further_research': bool(
                               reduction is not None and reduction >= rule['minimum_relative_mae_reduction']
                               and (every_window or not rule['require_lower_mae_in_every_window'])
                               and (coverage or not rule['require_no_lower_pooled_within_10_percent_rate']))}
    return decisions


def audit(development, reserved_count, macro_summary, root):
    kapt = read_rows(root / 'reports/kapt_review_20261027/trades_enriched_snapshot.csv')
    building = json.loads((root / 'reports/building_enrichment_20261028/summary.json').read_text())
    return {
        'development_rows': len(development), 'reserved_rows_not_scored': reserved_count,
        'development_rate_levels': sorted(development['macro_bok_base_rate_pct'].unique().tolist()),
        'macro_date_alignment_violations': macro_summary['publication_after_contract_violations'],
        'market_revision_history_verified': False,
        'label_reporting_and_correction_vintages_verified': False,
        'feature_groups': [
            {'group': 'area_floor_built_year', 'status': 'development_comparison',
             'reason': 'Original public trade attributes; label-vintage limitations still apply.'},
            {'group': 'legal_dong', 'status': 'development_comparison',
             'reason': 'Coarse location already in each public trade, not navigation-derived coordinates.'},
            {'group': 'market_changes', 'status': 'provisional_development_comparison',
             'reason': 'Last verified archived edition available before contract; incomplete release/revision history.'},
            {'group': 'base_rate', 'status': 'excluded_constant_in_development',
             'reason': 'No variation in the existing development period; extend earlier trade history.'},
            {'group': 'kapt', 'status': 'excluded_historical_availability_unverified',
             'snapshot_after_contract_rows': sum(row['kapt_snapshot_date'] > row['contract_date'].replace('-', '') for row in kapt)},
            {'group': 'building_register', 'status': 'excluded_historical_availability_unverified',
             'historical_availability_verified': building['historical_availability_verified']},
            {'group': 'school_bus_distances', 'status': 'excluded_not_read',
             'reason': 'Current snapshots lack historical facility state; restricted training/publication scope unresolved.'},
            {'group': 'transport_development_events', 'status': 'excluded_no_verified_event_dataset',
             'reason': 'Need announcement dates, stage changes and historical project scope; no causal claim.'}
        ],
        'restricted_inputs_read': False,
    }


def run(root=ROOT):
    root = Path(root)
    protocol = json.loads((root / PROTOCOL_PATH).read_text())
    if (protocol['serialize_models'] or protocol['score_reserved_rows'] or protocol['change_serving_model']
            or protocol['training_gap_days'] < 0):
        raise ValueError('This development protocol does not permit scoring reserved rows or changing serving artifacts')
    before = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
              for name in ['backend/model.pkl', 'backend/metadata.json']}
    data, reserved, macro_summary = prepare_development(
        read_rows(root / TRADE_PATH), read_rows(root / RATES_PATH), read_rows(root / MARKET_PATH), protocol)
    results = {}
    for candidate in protocol['candidates']:
        predicted, actual, unseen, fold_results = [], [], [], []
        numeric, categorical = feature_columns(candidate)
        for start, train, validation in windows(data, protocol):
            model = make_estimator(candidate, protocol['forest'])
            model.fit(train[numeric + categorical], train[TARGET])
            prediction = model.predict(validation[numeric + categorical])
            unseen_mask = ~validation['aptSeq'].isin(train['aptSeq'])
            fold_results.append({'validation_start': start,
                                 'train_start': train['contract_date'].min().date().isoformat(),
                                 'train_end': train['contract_date'].max().date().isoformat(),
                                 'train_rows': len(train),
                                 'validation_end': validation['contract_date'].max().date().isoformat(),
                                 'unseen_complex_rows': int(unseen_mask.sum()),
                                 **metrics(validation[TARGET], prediction)})
            actual.extend(validation[TARGET].tolist()); predicted.extend(prediction.tolist())
            unseen.extend(unseen_mask.tolist())
        actual, predicted, unseen = np.array(actual), np.array(predicted), np.array(unseen)
        groups = {label: metrics(actual[mask], predicted[mask]) if mask.any() else None
                  for label, mask in [('seen_complex', ~unseen), ('unseen_complex', unseen)]}
        results[candidate] = {'features': numeric + categorical, 'folds': fold_results,
                              'pooled': metrics(actual, predicted), 'complex_groups': groups}
        print(candidate, 'development MAE:', round(results[candidate]['pooled']['mae_manwon'], 3))
    after = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in before}
    if before != after:
        raise ValueError('Serving artifacts changed during comparison')
    report = {'protocol': protocol, 'sklearn_version': sklearn.__version__,
              'inputs_sha256': {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                                for name in [TRADE_PATH, RATES_PATH, MARKET_PATH, PROTOCOL_PATH]},
              'eligibility': audit(data, reserved, macro_summary, root), 'results': results,
              'screening': screen(results, protocol), 'serving_artifacts_unchanged': True,
              'serving_artifacts_sha256': before,
              'model_files_written': False, 'per_trade_predictions_written': False,
              'limits': ['Development screening only; no untouched future evaluation.',
                         'July/August was already evaluated for the old model; not a new blind test.',
                         'Latest collected trade labels may contain later reports/corrections.',
                         '30-day training buffer is an assumption, not verified label availability.',
                         'Market vintage revision history and missing release months remain unresolved.',
                         'Repeated trades and temporal dependence limit independence of validation observations.',
                         'No inference of causal effects or statistical significance.',
                         'Production input/API compatibility requires a separate implementation.']}
    output = root / 'reports/feature_comparison_20261031'
    output.mkdir(parents=True, exist_ok=True)
    (output / 'validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Public-feature comparison stopped; source rows and exception details withheld.') from None
