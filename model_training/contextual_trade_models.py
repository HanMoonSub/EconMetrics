"""Matched residual-model ablation with public rates and query calendar fields."""
import numpy as np
import pandas as pd

from compare_history_features import RATE
from compare_public_features import TARGET
from segmented_trade_models import COLD_NUMERIC, WARM_NUMERIC, fit_ratio, with_anchors

CALENDAR = ['calendar_elapsed_days', 'calendar_month_sin', 'calendar_month_cos', 'building_age_years']
EXTRA = {'split_residual': [], 'split_rate': [RATE], 'split_calendar': CALENDAR,
         'split_calendar_rate': CALENDAR + [RATE]}


def calendar_features(data):
    result = data.copy()
    if set(CALENDAR) & set(data):
        raise ValueError('Refuse to overwrite existing calendar fields')
    dates = pd.to_datetime(data['contract_date'], errors='raise')
    years = pd.to_numeric(data['built_year'], errors='raise')
    if (dates.isna().any() or dates.dt.tz is not None
            or dates.ne(dates.dt.normalize()).any() or not np.isfinite(years).all()
            or years.mod(1).ne(0).any() or years.le(0).any() or (years > dates.dt.year).any()):
        raise ValueError('Invalid calendar or reported building year')
    result['calendar_elapsed_days'] = (dates - pd.Timestamp('2024-01-01')).dt.days
    angle = 2 * np.pi * (dates.dt.month - 1) / 12
    result['calendar_month_sin'] = np.sin(angle)
    result['calendar_month_cos'] = np.cos(angle)
    result['building_age_years'] = dates.dt.year - years
    return result


def predict_contextual(train, held, protocol, candidate):
    if candidate not in EXTRA:
        raise ValueError('Unknown frozen context candidate')
    numeric = EXTRA[candidate]
    if numeric and (not np.isfinite(train[numeric].to_numpy()).all()
                    or not np.isfinite(held[numeric].to_numpy()).all()):
        raise ValueError('Missing contextual values are not zero')
    fallback = float(np.median(train[TARGET] / train['area']))
    warm_train, cold_train, train_mask = with_anchors(
        train, fallback, protocol['history_features']['minimum_complex_trades'])
    warm_held, cold_held, eval_mask = with_anchors(
        held, fallback, protocol['history_features']['minimum_complex_trades'])
    cold_columns = COLD_NUMERIC + numeric
    warm_columns = WARM_NUMERIC + numeric
    cold_train_anchor = (cold_train['area'] * cold_train['model_anchor_ppsm']).to_numpy()
    cold_held_anchor = (cold_held['area'] * cold_held['model_anchor_ppsm']).to_numpy()
    cold = fit_ratio(cold_train, cold_train_anchor, cold_columns, protocol['forest'])
    prediction = cold.predict(cold_held[cold_columns + ['dong_code']]) * cold_held_anchor
    trained_warm = int(train_mask.sum()) >= protocol['minimum_warm_training_rows']
    if trained_warm:
        train_anchor = (warm_train['area'] * warm_train['model_anchor_ppsm']).to_numpy()
        warm = fit_ratio(warm_train.loc[train_mask], train_anchor[train_mask], warm_columns, protocol['forest'])
        if eval_mask.any():
            held_anchor = (warm_held['area'] * warm_held['model_anchor_ppsm']).to_numpy()
            prediction[eval_mask] = (warm.predict(warm_held.loc[eval_mask, warm_columns + ['dong_code']])
                                     * held_anchor[eval_mask])
    if not np.isfinite(prediction).all() or (prediction <= 0).any():
        raise ValueError('Invalid reconstructed price')
    return prediction, {'warm_training_rows': int(train_mask.sum()),
                        'warm_model_fitted': trained_warm,
                        'warm_route_rows': int(eval_mask.sum()) if trained_warm else 0,
                        'cold_route_rows': int((~eval_mask).sum()) if trained_warm else len(held)}
