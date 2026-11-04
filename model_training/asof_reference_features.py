"""Reference updates under explicit, hypothetical availability schedules.

These dates are study assumptions, never verified historical release vintages.
Query prices and not-yet-available prices cannot enter generated statistics.
"""
import numpy as np
import pandas as pd

from frozen_candidate import feature_frame
from past_trade_features import FEATURES
from peer_trade_features import PEER_FEATURES

MODES = ('contract_lag', 'monthly_mature')


def available_on(reference, mode):
    if mode not in MODES: raise ValueError('Unknown reference availability assumption')
    dates = pd.to_datetime(reference['contract_date'], errors='raise')
    if (not reference.index.is_unique or dates.isna().any() or dates.dt.tz is not None
            or dates.ne(dates.dt.normalize()).any()
            or reference['source_month'].ne(dates.dt.strftime('%Y%m')).any()):
        raise ValueError('Reference month/date mismatch')
    # Strict ref_date < query_date - 30 days means first use is day + 31.
    if mode == 'contract_lag': return dates + pd.Timedelta(days=31)
    # Month end +30 days is assumed collection eligibility, with one more day
    # because publication/collection and contract times within a day are unknown.
    return dates.dt.to_period('M').dt.to_timestamp('M') + pd.Timedelta(days=31)


def available_pool(reference, query_date, mode):
    day = pd.Timestamp(query_date)
    return reference.loc[available_on(reference, mode).le(day)].copy()


def empty_history(query):
    result = query.copy()
    for column in FEATURES + PEER_FEATURES: result[column] = np.nan
    for column in ('hist_complex_count', 'hist_dong_count', 'hist_region_count', 'hist_anchor_level',
                   'peer_road_count', 'peer_road_complexes', 'peer_dong_count', 'peer_dong_complexes', 'peer_anchor_level'):
        result[column] = 0
    result['peer_road_code_missing'] = query['public_road_code'].fillna('').eq('').astype(int)
    return result


def asof_features(reference, query, protocol, mode):
    if mode not in MODES or set(FEATURES + PEER_FEATURES) & set(query):
        raise ValueError('Unsupported mode or already enriched query')
    if not query.index.is_unique: raise ValueError('Query index must be unique')
    publication = available_on(reference, mode)
    ordered_dates = publication.drop_duplicates().sort_values().to_numpy()
    query_dates = pd.to_datetime(query['contract_date'], errors='raise')
    if (query_dates.isna().any() or query_dates.dt.tz is not None
            or query_dates.ne(query_dates.dt.normalize()).any()):
        raise ValueError('Invalid query date')
    # Same availability interval shares one reference pool. PastTradeIndex and
    # PeerTradeIndex additionally enforce each query's 365/30-day boundaries.
    buckets = np.searchsorted(ordered_dates, query_dates.to_numpy(), side='right')
    pieces, trace = [], []
    for bucket in sorted(set(buckets)):
        part = query.loc[buckets == bucket]
        if bucket == 0:
            pieces.append(empty_history(part))
            trace.append({'queries': len(part), 'reference_rows': 0, 'latest_assumed_available_on': None})
            continue
        cutoff = pd.Timestamp(ordered_dates[bucket - 1])
        pool = reference.loc[publication.le(cutoff)].copy()
        if publication.loc[pool.index].gt(query_dates.loc[part.index].min()).any():
            raise ValueError('Future reference availability entered a query bucket')
        pieces.append(feature_frame(pool, part, protocol))
        trace.append({'queries': len(part), 'reference_rows': len(pool),
                      'latest_assumed_available_on': cutoff.date().isoformat()})
    if not pieces: return empty_history(query), []
    return pd.concat(pieces).loc[query.index], trace
