"""Market summary, rankings and trends from recorded trades (no model)."""
import csv
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.market import MarketData, dong_group


def write_fixture(folder):
    catalog = {'region_code': '43113', 'items': [
        {'apartment_id': '43113-1', 'name': 'A', 'display_name': 'A', 'dong_name': '복대동', 'built_year': 2010},
        {'apartment_id': '43113-2', 'name': 'B', 'display_name': 'B', 'dong_name': '오송읍 연제리', 'built_year': 2015},
        {'apartment_id': '43113-3', 'name': 'C', 'display_name': 'C', 'dong_name': '오송읍 봉산리', 'built_year': 2020},
    ]}
    (folder / 'catalog.json').write_text(json.dumps(catalog, ensure_ascii=False), encoding='utf-8')
    rows = []
    # A: 84㎡, 30,000 → 33,000 (+10%/㎡). B: 59㎡ before, 84㎡ after at the same ㎡ price (0%).
    # C: only one trade in the current window, below the default minimum of 3.
    for month in ('2026-04', '2026-05', '2026-06'):
        rows.append(('43113-1', 84.0, 30000, f'{month}-10'))
        rows.append(('43113-2', 59.0, 23600, f'{month}-10'))
    for month in ('2026-07', '2026-08', '2026-09'):
        rows.append(('43113-1', 84.0, 33000, f'{month}-10'))
        rows.append(('43113-2', 84.0, 33600, f'{month}-10'))
    rows.append(('43113-3', 100.0, 90000, '2026-09-20'))
    with open(folder / 'trades.csv', 'w', newline='', encoding='utf-8') as handle:
        writer = csv.writer(handle)
        writer.writerow(['area', 'floor', 'built_year', 'price_manwon', 'contract_date', 'sggCd', 'umdCd', 'aptSeq'])
        for apartment, area, price, day in rows:
            writer.writerow([area, 5, 2010, price, day, '43113', '10000', apartment])
    (folder / 'validation.json').write_text(json.dumps({
        'folds': [{'start_inclusive': '2026-01-01', 'end_exclusive': '2026-03-01'},
                  {'start_inclusive': '2026-05-01', 'end_exclusive': '2026-07-01'}],
        'pooled': {'contract_lag': {'school_bus': {'rows': 10, 'mae_manwon': 1234.56, 'within_10_percent_rate': 0.85}}},
    }), encoding='utf-8')


class MarketDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name); write_fixture(self.folder)
        self.data = MarketData(self.folder / 'trades.csv', self.folder / 'catalog.json', self.folder / 'validation.json')

    def test_dong_group_uses_eup_myeon_prefix(self):
        self.assertEqual(dong_group('오송읍 연제리'), '오송읍')
        self.assertEqual(dong_group('복대동'), '복대동')
        self.assertEqual(self.data.dongs, ['복대동', '오송읍'])

    def test_summary_counts_and_validation(self):
        summary = self.data.summary()
        self.assertEqual((summary.trade_count, summary.apartment_count), (13, 3))
        self.assertEqual((summary.data_start_date, summary.data_end_date, summary.latest_month),
                         ('2026-04-10', '2026-09-20', '2026-09'))
        self.assertEqual([point.month for point in summary.monthly_median_prices],
                         ['2026-05', '2026-06', '2026-07', '2026-08', '2026-09'])
        self.assertEqual(summary.model.mae_manwon, 1234.6)
        self.assertEqual(summary.model.validation_period_end, '2026-06-30')

    def test_missing_validation_report_keeps_summary(self):
        data = MarketData(self.folder / 'trades.csv', self.folder / 'catalog.json', self.folder / 'missing.json')
        self.assertIsNone(data.summary().model)

    def test_rankings_exclude_thin_history_and_use_per_m2_change(self):
        page = self.data.rankings()
        self.assertEqual([item.apartment_id for item in page.items], ['43113-2', '43113-1'])
        by_id = {item.apartment_id: item for item in page.items}
        self.assertAlmostEqual(by_id['43113-1'].change_rate, 0.1)
        # Size mix changed but ㎡ price did not: not reported as a 42% jump.
        self.assertAlmostEqual(by_id['43113-2'].change_rate, 0.0)
        self.assertEqual(by_id['43113-1'].sparkline, [33000.0, 33000.0, 33000.0])
        self.assertEqual((page.criteria.period_start, page.criteria.compare_end), ('2026-07-01', '2026-06-30'))
        self.assertEqual(self.data.rankings(min_trades=1).total, 3)

    def test_rankings_sort_filter_and_page(self):
        gainers = self.data.rankings(sort='change_rate')
        self.assertEqual(gainers.items[0].apartment_id, '43113-1')
        self.assertEqual([i.apartment_id for i in self.data.rankings(dong='오송읍', min_trades=1).items], ['43113-3', '43113-2'])
        self.assertEqual(self.data.rankings(area_band='up_to_60').total, 0)
        second = self.data.rankings(limit=1, offset=1)
        self.assertEqual((second.items[0].rank, second.total), (2, 2))

    def test_trend_fills_empty_months(self):
        points = self.data.trend(dong='오송읍', months=7).points
        self.assertEqual(points[0].month, '2026-03')
        self.assertEqual((points[0].median_price, points[0].trade_count), (None, 0))


class MarketApiTests(unittest.TestCase):
    def test_endpoints_with_real_data(self):
        with TestClient(create_app()) as client:
            summary = client.get('/api/v1/summary')
            self.assertEqual(summary.status_code, 200)
            self.assertEqual(summary.json()['trade_count'], 32128)
            self.assertEqual(summary.json()['region_codes'], ['43111', '43112', '43113', '43114'])
            model = summary.json()['model']
            self.assertEqual(model['model_version'], 'cheongju-public-20261112-v1')
            self.assertEqual((model['validation_period_start'], model['validation_period_end'], model['validation_rows']),
                             ('2026-10-01', '2026-10-31', 773))
            self.assertEqual(model['mae_manwon'], 1211.7)
            filters = client.get('/api/v1/rankings/filters').json()
            self.assertEqual(filters['dongs'][0]['apartment_count'], 601)
            self.assertEqual([d['label'] for d in filters['districts']], ['전체', '상당구', '서원구', '흥덕구', '청원구'])
            cheongwon = client.get('/api/v1/rankings', params={'district': '43114', 'limit': 100}).json()
            self.assertTrue(cheongwon['items'])
            self.assertTrue(all(item['district_name'] == '청원구' for item in cheongwon['items']))
            self.assertEqual(client.get('/api/v1/apartments/43111-1/trend').status_code, 200)
            ranking = client.get('/api/v1/rankings', params={'area_band': '60_85', 'limit': 5}).json()
            self.assertLessEqual(len(ranking['items']), 5)
            prices = [item['median_price'] for item in ranking['items']]
            self.assertEqual(prices, sorted(prices, reverse=True))
            self.assertEqual(client.get('/api/v1/market/trend', params={'months': 3}).status_code, 200)
            self.assertEqual(client.get('/api/v1/apartments/43113-1/trend').status_code, 200)
            whole = client.get('/api/v1/apartments/43113-426/trend', params={'months': 36}).json()['points']
            same_area = client.get('/api/v1/apartments/43113-426/trend', params={'months': 36, 'area': 84.9}).json()['points']
            self.assertEqual(len(whole), len(same_area))
            self.assertLessEqual(sum(p['trade_count'] for p in same_area), sum(p['trade_count'] for p in whole))
            self.assertEqual(client.get('/api/v1/apartments/43113-426/trend', params={'area': 0}).status_code, 422)

    def test_invalid_queries_return_field_names_only(self):
        with TestClient(create_app()) as client:
            for params, field in [({'dong': '없는동'}, 'dong'), ({'district': '11110'}, 'district'),
                                  ({'sort': 'x'}, 'sort'), ({'period': '1y'}, 'period'),
                                  ({'limit': 0}, 'limit')]:
                with self.subTest(params=params):
                    response = client.get('/api/v1/rankings', params=params)
                    self.assertEqual(response.status_code, 422)
                    self.assertEqual(response.json()['detail']['fields'], [field])
            self.assertEqual(client.get('/api/v1/apartments/43113-999999/trend').status_code, 404)

    def test_unreadable_data_is_503(self):
        with tempfile.TemporaryDirectory() as folder:
            with TestClient(create_app(catalog_trades_path=Path(folder) / 'missing.csv')) as client:
                response = client.get('/api/v1/summary')
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()['detail']['code'], 'market_unavailable')


if __name__ == '__main__':
    unittest.main()
