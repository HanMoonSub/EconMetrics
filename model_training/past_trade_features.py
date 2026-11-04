"""Past-only unit-price statistics from an explicitly supplied training pool.

Does not read files or query a service. Query prices are never read. Callers must
exclude validation dates and held complex IDs from the reference pool first.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

DAY = 86_400_000_000_000
FEATURES = ['hist_complex_count', 'hist_complex_ppsm_median', 'hist_complex_ppsm_mad',
            'hist_complex_days_since_last', 'hist_dong_count', 'hist_dong_ppsm_median',
            'hist_region_count', 'hist_region_ppsm_median', 'hist_anchor_ppsm', 'hist_anchor_level']


@dataclass(frozen=True)
class HistoryConfig:
    lookback_days: int = 365
    minimum_age_days: int = 30
    minimum_complex_trades: int = 3
    minimum_dong_trades: int = 5
    minimum_region_trades: int = 20
    lower_bound_inclusive: bool = True
    upper_bound_strict: bool = True

    def __post_init__(self):
        if (self.minimum_age_days < 0 or self.lookback_days <= self.minimum_age_days
                or min(self.minimum_complex_trades, self.minimum_dong_trades, self.minimum_region_trades) < 1
                or not self.lower_bound_inclusive or not self.upper_bound_strict):
            raise ValueError('Invalid history window or support rule')


def validated_queries(queries):
    required = ['contract_date', 'source_csv_row', 'aptSeq', 'dong_code', 'sggCd']
    if not set(required).issubset(queries) or not queries.index.is_unique:
        raise ValueError('Missing query fields or duplicate query index')
    result = queries[required].copy()
    result['contract_date'] = pd.to_datetime(result['contract_date'], errors='raise')
    if (result['contract_date'].dt.tz is not None or result[required].isna().any().any()
            or result['source_csv_row'].astype(str).eq('').any()
            or result['source_csv_row'].astype(str).duplicated().any()
            or result['aptSeq'].astype(str).eq('').any()
            or result['dong_code'].astype(str).eq('').any()
            or result['sggCd'].ne('43113').any()
            or result['contract_date'].ne(result['contract_date'].dt.normalize()).any()):
        raise ValueError('Invalid query dates, identifiers or region')
    return result


class PastTradeIndex:
    def __init__(self, reference, config=None):
        self.config = config or HistoryConfig()
        self.cache = {}
        clean = validated_queries(reference)
        if clean.empty or not {'area', 'price_manwon'}.issubset(reference):
            raise ValueError('Nonempty reference prices and areas required')
        area = pd.to_numeric(reference['area'], errors='raise').to_numpy(dtype=float)
        price = pd.to_numeric(reference['price_manwon'], errors='raise').to_numpy(dtype=float)
        if not np.isfinite(area).all() or not np.isfinite(price).all() or np.any(area <= 0) or np.any(price <= 0):
            raise ValueError('Reference areas/prices must be finite and positive')
        clean['unit_price'] = price / area
        if not np.isfinite(clean['unit_price']).all():
            raise ValueError('Reference unit prices must be finite')
        clean['day'] = clean['contract_date'].astype('int64')
        self.row_dates = dict(zip(clean['source_csv_row'].astype(str), clean['day']))
        self.groups = {}
        for kind, column in [('complex', 'aptSeq'), ('dong', 'dong_code')]:
            for key, frame in clean.groupby(column, sort=False):
                ordered = frame.sort_values('day')
                self.groups[(kind, str(key))] = (ordered['day'].to_numpy(), ordered['unit_price'].to_numpy())
        ordered = clean.sort_values('day')
        self.groups[('region', '43113')] = (ordered['day'].to_numpy(), ordered['unit_price'].to_numpy())

    def statistics(self, kind, key, day):
        cache_key = (kind, str(key), day)
        if cache_key in self.cache:
            return self.cache[cache_key]
        pair = self.groups.get((kind, str(key)))
        if pair is None:
            result = (0, np.nan, np.nan, np.nan)
        else:
            dates, prices = pair
            lower = np.searchsorted(dates, day - self.config.lookback_days * DAY, side='left')
            upper = np.searchsorted(dates, day - self.config.minimum_age_days * DAY, side='left')
            values = prices[lower:upper]
            count = len(values)
            if count:
                median = float(np.median(values))
                result = (count, median, float(np.median(np.abs(values - median))), (day - dates[upper - 1]) / DAY)
            else:
                result = (0, np.nan, np.nan, np.nan)
        self.cache[cache_key] = result
        return result

    def transform(self, queries):
        clean = validated_queries(queries)
        result = []
        for row in clean.itertuples(index=False):
            day = row.contract_date.value
            recorded = self.row_dates.get(str(row.source_csv_row))
            if recorded is not None and recorded != day:
                raise ValueError('A source row cannot be moved to another query date')
            c = self.statistics('complex', row.aptSeq, day)
            d = self.statistics('dong', row.dong_code, day)
            r = self.statistics('region', '43113', day)
            c_ok = c[0] >= self.config.minimum_complex_trades
            d_ok = d[0] >= self.config.minimum_dong_trades
            r_ok = r[0] >= self.config.minimum_region_trades
            anchor, level = ((c[1], 3) if c_ok else (d[1], 2) if d_ok else
                             (r[1], 1) if r_ok else (np.nan, 0))
            result.append([c[0], c[1] if c_ok else np.nan, c[2] if c_ok else np.nan, c[3],
                           d[0], d[1] if d_ok else np.nan, r[0], r[1] if r_ok else np.nan, anchor, level])
        return pd.DataFrame(result, index=queries.index, columns=FEATURES)
