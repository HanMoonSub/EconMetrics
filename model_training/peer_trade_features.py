"""Past other-complex comparables from public road/dong codes and attributes."""
import re

import numpy as np
import pandas as pd

from past_trade_features import DAY, HistoryConfig, validated_queries

PEER_FEATURES = ['peer_road_count', 'peer_road_complexes', 'peer_road_ppsm', 'peer_road_mad',
                 'peer_dong_count', 'peer_dong_complexes', 'peer_dong_ppsm',
                 'peer_anchor_ppsm', 'peer_anchor_level', 'peer_road_code_missing']


class PeerTradeIndex:
    def __init__(self, reference, history_config, peer_config):
        self.history = history_config
        self.config = peer_config
        self.cache = {}
        if (not 0 <= peer_config['area_tolerance_fraction'] < 1 or peer_config['built_year_tolerance'] < 0
                or min(peer_config[k] for k in ['minimum_road_rows', 'minimum_similar_dong_rows',
                                               'minimum_broad_dong_rows', 'minimum_region_rows']) < 1
                or peer_config['minimum_other_complex_ids'] < 2):
            raise ValueError('Invalid comparable-trade rules')
        clean = self.queries(reference)
        if clean.empty or 'price_manwon' not in reference:
            raise ValueError('Nonempty reference prices required')
        price = pd.to_numeric(reference['price_manwon'], errors='raise').to_numpy(dtype=float)
        if not np.isfinite(price).all() or np.any(price <= 0):
            raise ValueError('Invalid reference price')
        clean['unit'] = price / clean['area'].to_numpy()
        if not np.isfinite(clean['unit']).all():
            raise ValueError('Invalid reference unit price')
        clean['day'] = clean['contract_date'].astype('int64')
        self.row_dates = dict(zip(clean['source_csv_row'].astype(str), clean['day']))
        self.groups = {}
        for kind, column in [('road', 'public_road_code'), ('dong', 'dong_code')]:
            for key, part in clean.groupby(column, sort=False):
                if str(key): self.groups[(kind, str(key))] = self.arrays(part)
        self.groups[('region', '43113')] = self.arrays(clean)

    @staticmethod
    def queries(frame):
        clean = validated_queries(frame)
        for name in ['area', 'built_year']:
            clean[name] = pd.to_numeric(frame[name], errors='raise')
        if (not np.isfinite(clean[['area', 'built_year']]).all().all()
                or clean['area'].le(0).any() or clean['built_year'].mod(1).ne(0).any()):
            raise ValueError('Invalid comparable attributes')
        clean['public_road_code'] = frame['public_road_code'].fillna('').astype(str)
        if any(code and not re.fullmatch(r'\d{12}', code) for code in clean['public_road_code']):
            raise ValueError('Invalid public road code')
        return clean

    @staticmethod
    def arrays(frame):
        ordered = frame.sort_values('day')
        return {name: ordered[name].to_numpy() for name in ['day', 'area', 'built_year', 'aptSeq', 'unit']}

    def statistics(self, kind, key, query, similar):
        day = query.contract_date.value
        cache_key = (kind, str(key), day, str(query.aptSeq), query.area if similar else None,
                     query.built_year if similar else None, similar)
        if cache_key in self.cache: return self.cache[cache_key]
        arrays = self.groups.get((kind, str(key)))
        result = (0, 0, np.nan, np.nan)
        if arrays is not None:
            low = np.searchsorted(arrays['day'], day - self.history.lookback_days * DAY, side='left')
            high = np.searchsorted(arrays['day'], day - self.history.minimum_age_days * DAY, side='left')
            ids = arrays['aptSeq'][low:high]
            mask = ids != query.aptSeq
            if similar:
                tolerance = self.config['area_tolerance_fraction']
                areas, years = arrays['area'][low:high], arrays['built_year'][low:high]
                mask &= ((areas >= query.area * (1 - tolerance)) & (areas <= query.area * (1 + tolerance)))
                mask &= np.abs(years - query.built_year) <= self.config['built_year_tolerance']
            values = arrays['unit'][low:high][mask]
            if len(values):
                median = float(np.median(values))
                result = (len(values), len(set(ids[mask])), median, float(np.median(np.abs(values - median))))
        self.cache[cache_key] = result
        return result

    def transform(self, queries):
        clean = self.queries(queries); result = []
        for query in clean.itertuples(index=False):
            recorded = self.row_dates.get(str(query.source_csv_row))
            if recorded is not None and recorded != query.contract_date.value:
                raise ValueError('A reference row cannot be moved to another date')
            road = self.statistics('road', query.public_road_code, query, True)
            dong = self.statistics('dong', query.dong_code, query, True)
            broad = self.statistics('dong', query.dong_code, query, False)
            region = self.statistics('region', '43113', query, False)
            def supported(value, minimum):
                return value[0] >= minimum and value[1] >= self.config['minimum_other_complex_ids']
            road_ok = supported(road, self.config['minimum_road_rows'])
            dong_ok = supported(dong, self.config['minimum_similar_dong_rows'])
            anchor, level = ((road[2], 4) if road_ok else (dong[2], 3) if dong_ok else
                (broad[2], 2) if supported(broad, self.config['minimum_broad_dong_rows']) else
                (region[2], 1) if supported(region, self.config['minimum_region_rows']) else (np.nan, 0))
            result.append([road[0], road[1], road[2] if road_ok else np.nan, road[3] if road_ok else np.nan,
                           dong[0], dong[1], dong[2] if dong_ok else np.nan, anchor, level,
                           int(not query.public_road_code)])
        return pd.DataFrame(result, index=queries.index, columns=PEER_FEATURES)
