"""Frozen residual and separate warm/cold paths; no query labels in prediction."""
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from compare_public_features import BASE, TARGET
from compare_past_trade_features import history_frames, predict as old_predict
from past_trade_features import FEATURES, HistoryConfig
from peer_trade_features import PEER_FEATURES, PeerTradeIndex

COLD_NUMERIC = BASE + PEER_FEATURES + ['model_anchor_ppsm']
WARM_NUMERIC = BASE + FEATURES + PEER_FEATURES + ['model_anchor_ppsm', 'model_has_own_history']


def frames(training, evaluation, protocol):
    config = HistoryConfig(**protocol['history_features'])
    train, held = history_frames(training, evaluation, config)
    peers = PeerTradeIndex(training, config, protocol['peer_features'])
    train = pd.concat([train, peers.transform(training)], axis=1)
    held = pd.concat([held, peers.transform(evaluation)], axis=1)
    return train, held


def ratio_model(numeric, parameters):
    transform = ColumnTransformer([
        ('numeric', SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True), numeric),
        ('dong', OneHotEncoder(handle_unknown='ignore', sparse_output=False), ['dong_code'])], remainder='drop')
    return Pipeline([('features', transform), ('forest', RandomForestRegressor(**parameters))])


def with_anchors(frame, fallback, minimum):
    result = frame.copy()
    own = result['hist_complex_count'].ge(minimum) & result['hist_complex_ppsm_median'].gt(0)
    peer_unit = result['peer_anchor_ppsm'].fillna(fallback)
    combined = result['hist_complex_ppsm_median'].where(own, peer_unit)
    result['model_anchor_ppsm'] = combined
    result['model_has_own_history'] = own.astype(int)
    cold = result.copy(); cold['model_anchor_ppsm'] = peer_unit
    return result, cold, own.to_numpy()


def fit_ratio(train, anchor, numeric, parameters):
    target = train[TARGET].to_numpy() / anchor
    if not np.isfinite(target).all() or np.any(target <= 0):
        raise ValueError('Invalid training residual ratios')
    model = ratio_model(numeric, parameters)
    model.fit(train[numeric + ['dong_code']], target)
    return model


def predict_bundle(train, held, protocol):
    fallback = float(np.median(train[TARGET] / train['area']))
    minimum = protocol['history_features']['minimum_complex_trades']
    warm_train, cold_train, train_mask = with_anchors(train, fallback, minimum)
    warm_held, cold_held, eval_mask = with_anchors(held, fallback, minimum)
    full_train_anchor = (warm_train['area'] * warm_train['model_anchor_ppsm']).to_numpy()
    full_held_anchor = (warm_held['area'] * warm_held['model_anchor_ppsm']).to_numpy()
    cold_train_anchor = (cold_train['area'] * cold_train['model_anchor_ppsm']).to_numpy()
    cold_held_anchor = (cold_held['area'] * cold_held['model_anchor_ppsm']).to_numpy()
    unified = fit_ratio(warm_train, full_train_anchor, WARM_NUMERIC, protocol['forest'])
    cold = fit_ratio(cold_train, cold_train_anchor, COLD_NUMERIC, protocol['forest'])
    peer_prediction = cold.predict(cold_held[COLD_NUMERIC + ['dong_code']]) * cold_held_anchor
    split = peer_prediction.copy()
    trained_warm = int(train_mask.sum()) >= protocol['minimum_warm_training_rows']
    if trained_warm:
        warm = fit_ratio(warm_train.loc[train_mask], full_train_anchor[train_mask], WARM_NUMERIC, protocol['forest'])
        if eval_mask.any():
            split[eval_mask] = (warm.predict(warm_held.loc[eval_mask, WARM_NUMERIC + ['dong_code']])
                                * full_held_anchor[eval_mask])
    predictions = {
        'history_forest': old_predict(train, held, 'history_forest', protocol['forest']),
        'peer_ratio': peer_prediction,
        'residual_all': unified.predict(warm_held[WARM_NUMERIC + ['dong_code']]) * full_held_anchor,
        'split_residual': split}
    for value in predictions.values():
        if not np.isfinite(value).all() or np.any(value <= 0):
            raise ValueError('Invalid reconstructed price')
    return predictions, {'warm_training_rows': int(train_mask.sum()), 'warm_model_fitted': trained_warm,
                         'warm_evaluation_rows': int(eval_mask.sum()),
                         'cold_evaluation_rows': int((~eval_mask).sum()),
                         'warm_route_used_rows': int(eval_mask.sum()) if trained_warm else 0}
