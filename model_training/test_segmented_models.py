"""Synthetic tests for public provenance, peer isolation and residual routing."""
import copy
import json
import unittest

import numpy as np
import pandas as pd

from compare_public_features import BASE, ROOT, TARGET
from compare_segmented_models import PROTOCOL, attach_roads, validate_protocol
from past_trade_features import FEATURES, HistoryConfig
from peer_trade_features import PEER_FEATURES, PeerTradeIndex
from prepare_public_road_attributes import extract, road_code
from segmented_trade_models import COLD_NUMERIC, predict_bundle

ROAD = '431130000001'


def trade(day, identifier, apt='synthetic-A', road=ROAD, dong='synthetic-dong', unit=100., area=80., year=2000):
    return {'contract_date': pd.Timestamp(day), 'source_csv_row': str(identifier), 'aptSeq': apt,
            'sggCd': '43113', 'dong_code': dong, 'public_road_code': road,
            'area': area, 'built_year': year, 'floor': 10, TARGET: unit * area}


def prepared_rows(count=12):
    rows = []
    for i in range(count):
        value = trade('2025-01-01', i + 2, unit=120)
        value.update({name: np.nan for name in FEATURES + PEER_FEATURES})
        value.update(hist_complex_count=3, hist_complex_ppsm_median=100., hist_anchor_ppsm=100.,
                     hist_anchor_level=3, peer_anchor_ppsm=60., peer_anchor_level=4,
                     peer_road_code_missing=0)
        rows.append(value)
    return pd.DataFrame(rows)


class SegmentedModelTests(unittest.TestCase):
    def setUp(self):
        self.protocol = json.loads((ROOT / PROTOCOL).read_text())
        self.protocol['forest']['n_estimators'] = 2
        self.protocol['minimum_warm_training_rows'] = 2
        self.peer_config = {**self.protocol['peer_features'], 'minimum_road_rows': 2,
                            'minimum_similar_dong_rows': 2, 'minimum_broad_dong_rows': 2,
                            'minimum_region_rows': 2}

    def test_public_road_normalization_uses_reported_municipality_and_preserves_missing(self):
        self.assertEqual(road_code({'roadNmSggCd': '43110', 'roadNmCd': '123'}), '431100000123')
        self.assertEqual(road_code({'roadNmSggCd': '', 'roadNmCd': ''}), '')
        with self.assertRaises(ValueError):
            road_code({'roadNmSggCd': '43113', 'roadNmCd': 'not-numeric'})

    def test_raw_clean_identity_and_numeric_mismatches_block_road_extraction(self):
        raw = dict(dealYear='2025', dealMonth='1', dealDay='1', sggCd='43113', umdCd='12345',
                   aptSeq='synthetic', cdealType='', cdealDay='', excluUseAr='80', floor='10',
                   buildYear='2000', dealAmount='30,000', roadNmSggCd='43113', roadNmCd='0000001')
        clean = dict(source_csv_row='2', contract_date='2025-01-01', sggCd='43113', umdCd='12345',
                     aptSeq='synthetic', area='80.0', floor='10', built_year='2000', price_manwon='30000')
        result = extract([clean], [raw])
        self.assertEqual(result[0]['public_road_code'], ROAD)
        for column, value in [('price_manwon', '30001'), ('aptSeq', 'different'),
                              ('contract_date', '2025-01-02'), ('source_csv_row', '3')]:
            with self.subTest(column=column), self.assertRaises(ValueError):
                extract([{**clean, column: value}], [raw])
        with self.assertRaises(ValueError): extract([clean, clean], [raw])

    def test_peer_statistics_remove_all_own_complex_rows_and_obey_date_area_year_bounds(self):
        refs = pd.DataFrame([
            trade('2025-04-01', 2, apt='self', unit=9999),
            trade('2025-05-01', 3, apt='other-A', unit=100),
            trade('2025-05-31', 4, apt='other-B', unit=200),
            trade('2025-06-01', 5, apt='other-C', unit=9999),
            trade('2025-04-01', 6, apt='other-D', unit=9999, area=200),
            trade('2025-04-01', 7, apt='other-E', unit=9999, year=1980),
            trade('2024-06-30', 8, apt='other-F', unit=9999)])
        query = pd.DataFrame([trade('2025-07-01', 100, apt='self')])
        feature = PeerTradeIndex(refs, HistoryConfig(), self.peer_config).transform(query).iloc[0]
        self.assertEqual((feature['peer_road_count'], feature['peer_road_complexes'], feature['peer_road_ppsm']), (2, 2, 150))
        self.assertEqual(feature['peer_anchor_level'], 4)
        changed = refs.copy(); changed.loc[changed['aptSeq'].eq('self'), TARGET] *= 100
        pd.testing.assert_frame_equal(PeerTradeIndex(refs, HistoryConfig(), self.peer_config).transform(query),
                                      PeerTradeIndex(changed, HistoryConfig(), self.peer_config).transform(query))

    def test_single_peer_complex_cannot_satisfy_multiple_complex_support(self):
        refs = pd.DataFrame([trade('2025-04-01', i + 2, apt='only-one-peer') for i in range(6)])
        query = pd.DataFrame([trade('2025-07-01', 100, apt='new')])
        value = PeerTradeIndex(refs, HistoryConfig(), self.peer_config).transform(query).iloc[0]
        self.assertEqual(value['peer_road_complexes'], 1)
        self.assertEqual(value['peer_anchor_level'], 0)
        self.assertTrue(pd.isna(value['peer_anchor_ppsm']))

    def test_missing_road_is_distinct_from_no_matching_road_and_can_use_dong(self):
        refs = pd.DataFrame([trade('2025-04-01', 2, apt='A'), trade('2025-04-02', 3, apt='B', unit=200)])
        query = pd.DataFrame([trade('2025-07-01', 100, apt='new', road='')]).drop(columns=TARGET)
        value = PeerTradeIndex(refs, HistoryConfig(), self.peer_config).transform(query).iloc[0]
        self.assertEqual(value['peer_road_code_missing'], 1)
        self.assertEqual(value['peer_road_count'], 0)
        self.assertEqual(value['peer_anchor_level'], 3)
        self.assertEqual(value['peer_anchor_ppsm'], 150)

    def test_broad_dong_and_region_fallbacks_also_exclude_own_complex(self):
        refs = pd.DataFrame([trade('2025-04-01', 2, apt='self', unit=9999),
                             trade('2025-04-01', 3, apt='A', unit=100),
                             trade('2025-04-02', 4, apt='B', unit=200)])
        query = pd.DataFrame([trade('2025-07-01', 100, apt='self', road='', year=2020)])
        index = PeerTradeIndex(refs, HistoryConfig(), self.peer_config)
        dong = index.transform(query).iloc[0]
        self.assertEqual((dong['peer_anchor_level'], dong['peer_anchor_ppsm']), (2, 150))
        query['dong_code'] = 'unknown-dong'
        region = index.transform(query).iloc[0]
        self.assertEqual((region['peer_anchor_level'], region['peer_anchor_ppsm']), (1, 150))

    def test_peer_index_matches_an_independent_bruteforce_filter(self):
        rng = np.random.default_rng(42)
        refs = pd.DataFrame([trade(pd.Timestamp('2024-01-01') + pd.Timedelta(days=int(day)), i + 2,
                    apt='apt-' + str(i % 5), road='43113' + str(i % 3 + 1).zfill(7),
                    dong='dong-' + str(i % 2), area=float(area), year=int(year), unit=float(unit))
                    for i, (day, area, year, unit) in enumerate(zip(rng.integers(0, 500, 100),
                        rng.integers(60, 110, 100), rng.integers(1980, 2020, 100), rng.integers(30, 500, 100)))])
        queries = pd.DataFrame([trade(pd.Timestamp('2024-01-01') + pd.Timedelta(days=day), 1000 + i,
                    apt='apt-' + str(i % 6), road='431130000001', dong='dong-' + str(i % 2))
                    for i, day in enumerate(range(100, 700, 47))])
        values = PeerTradeIndex(refs, HistoryConfig(), self.peer_config).transform(queries)
        for i, q in queries.iterrows():
            eligible = refs[refs['contract_date'].ge(q['contract_date'] - pd.Timedelta(days=365))
                & refs['contract_date'].lt(q['contract_date'] - pd.Timedelta(days=30)) & refs['aptSeq'].ne(q['aptSeq'])]
            similar = eligible[eligible['area'].between(q['area'] * .8, q['area'] * 1.2)
                               & eligible['built_year'].sub(q['built_year']).abs().le(10)]
            for label, frame in [('road', similar[similar['public_road_code'].eq(q['public_road_code'])]),
                                 ('dong', similar[similar['dong_code'].eq(q['dong_code'])])]:
                self.assertEqual(values.loc[i, 'peer_' + label + '_count'], len(frame))
                self.assertEqual(values.loc[i, 'peer_' + label + '_complexes'], frame['aptSeq'].nunique())
                expected = (frame[TARGET] / frame['area']).median() if len(frame) >= 2 and frame['aptSeq'].nunique() >= 2 else np.nan
                np.testing.assert_allclose(values.loc[i, 'peer_' + label + '_ppsm'], expected, equal_nan=True)

    def test_ratio_reconstruction_and_warm_cold_routes_have_correct_price_units(self):
        train = prepared_rows()
        held = prepared_rows(2); held['source_csv_row'] = ['100', '101']; held['area'] = 40.
        held.loc[1, 'hist_complex_count'] = 0; held.loc[1, 'hist_complex_ppsm_median'] = np.nan
        held.loc[1, 'peer_anchor_ppsm'] = 80.
        values, meta = predict_bundle(train, held, self.protocol)
        np.testing.assert_allclose(values['split_residual'], [4800., 6400.])
        self.assertTrue(meta['warm_model_fitted'])
        self.assertEqual((meta['warm_evaluation_rows'], meta['cold_evaluation_rows']), (1, 1))

    def test_cold_model_does_not_read_own_history_or_raw_identifiers(self):
        self.assertFalse(set(COLD_NUMERIC) & set(FEATURES))
        self.assertFalse(set(COLD_NUMERIC) & {TARGET, 'aptSeq', 'public_road_code'})
        train, held = prepared_rows(), prepared_rows(2)
        before, _ = predict_bundle(train, held, self.protocol)
        changed_train, changed_held = train.copy(), held.copy()
        for key in FEATURES:
            changed_train[key] = 999999; changed_held[key] = 999999
        after, _ = predict_bundle(changed_train, changed_held, self.protocol)
        np.testing.assert_array_equal(before['peer_ratio'], after['peer_ratio'])

    def test_query_target_changes_cannot_change_any_prediction(self):
        train, held = prepared_rows(), prepared_rows(2)
        before, _ = predict_bundle(train, held, self.protocol)
        held[TARGET] *= 1000
        after, _ = predict_bundle(train, held, self.protocol)
        for key in before: np.testing.assert_array_equal(before[key], after[key])

    def test_insufficient_warm_training_uses_fitted_cold_path(self):
        protocol = {**self.protocol, 'minimum_warm_training_rows': 1000}
        values, meta = predict_bundle(prepared_rows(), prepared_rows(2), protocol)
        self.assertFalse(meta['warm_model_fitted'])
        self.assertEqual(meta['warm_route_used_rows'], 0)
        np.testing.assert_array_equal(values['split_residual'], values['peer_ratio'])

    def test_road_join_rejects_duplicate_missing_extra_and_inconsistent_attributes(self):
        data = pd.DataFrame({'source_csv_row': ['2']})
        good = dict(source_csv_row='2', public_road_code=ROAD, public_road_code_provided='1')
        self.assertEqual(attach_roads(data, [good], ['2']).iloc[0]['public_road_code'], ROAD)
        for attributes in [[good, good], [], [{**good, 'unexpected': 'synthetic'}],
                           [{**good, 'public_road_code_provided': '0'}]]:
            with self.assertRaises(ValueError): attach_roads(data, attributes, ['2'])

    def test_protocol_keeps_reserved_and_serving_paths_disabled(self):
        for key in ['score_reserved_rows', 'use_reserved_rows_as_reference',
                    'write_per_trade_features_or_predictions', 'serialize_models', 'change_serving_model']:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_protocol({**self.protocol, key: True})


if __name__ == '__main__':
    unittest.main()
