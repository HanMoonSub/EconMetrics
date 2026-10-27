"""Guard incomplete collection, cancelled trades, invalid values and time leakage."""
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from collect_trade_data import collect, month_range, parse_page
from preprocess_data import preprocess
from train_model import chronological_split


def trade(**changes):
    row = dict(cdealType='', cdealDay='', excluUseAr='84.5', floor='10',
               buildYear='2015', dealAmount='38,500', dealYear='2026',
               dealMonth='7', dealDay='1', sggCd='43113')
    row.update(changes)
    return row


class PipelineTests(unittest.TestCase):
    def test_http_success_does_not_make_api_error_valid(self):
        with self.assertRaisesRegex(ValueError, 'API result code'):
            parse_page(b'<response><header><resultCode>04</resultCode></header></response>')

    def test_incomplete_pagination_never_writes_complete_csv(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            xml = root / 'xml'
            xml.mkdir()
            (xml / '202601_page1.xml').write_text('<response><header><resultCode>000</resultCode></header><body><totalCount>2</totalCount><items><item><sggCd>43113</sggCd></item></items></body></response>')
            with self.assertRaisesRegex(RuntimeError, 'Incomplete collection'):
                collect('202601', '202601', root / 'output', xml_dir=xml)
            self.assertFalse((root / 'output/apt_trade_heungdeok_raw.csv').exists())
            self.assertTrue((root / 'output/apt_trade_heungdeok_partial.csv').exists())
            summary = pd.read_csv(root / 'output/monthly_summary.csv')
            self.assertEqual(summary.iloc[0]['status'], '실패')

    def test_cancelled_trades_excluded_but_duplicates_retained(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pd.DataFrame([trade(), trade(), trade(cdealDay='20260702')]).to_csv(root / 'raw.csv', index=False)
            path = preprocess(root / 'raw.csv', root / 'output')
            clean = pd.read_csv(path)
            cancelled = pd.read_csv(root / 'output/apt_trade_heungdeok_cancelled.csv')
            self.assertEqual(len(clean), 2)
            self.assertEqual(len(cancelled), 1)
            self.assertEqual(clean['identical_raw_row_flag'].tolist(), [1, 1])
            self.assertEqual(clean['source_csv_row'].tolist(), [2, 3])
            self.assertEqual(clean['price_manwon'].tolist(), [38500, 38500])

    def test_invalid_year_stops_before_clean_file_is_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pd.DataFrame([trade(buildYear='2099')]).to_csv(root / 'raw.csv', index=False)
            with self.assertRaisesRegex(ValueError, 'Invalid/empty'):
                preprocess(root / 'raw.csv', root / 'output')
            self.assertFalse((root / 'output/apt_trade_heungdeok_clean.csv').exists())

    def test_last_two_months_are_held_out_with_no_overlap(self):
        data = pd.DataFrame({'contract_date': ['2026-08-01', '2026-06-30', '2026-07-01', '2026-05-01']})
        train, test = chronological_split(data)
        self.assertEqual(train['contract_date'].dt.month.tolist(), [5, 6])
        self.assertEqual(test['contract_date'].dt.month.tolist(), [7, 8])
        self.assertLess(train['contract_date'].max(), test['contract_date'].min())

    def test_invalid_month_ranges_are_rejected(self):
        with self.assertRaises(ValueError):
            month_range('202608', '202509')
        with self.assertRaises(ValueError):
            month_range('202613', '202701')


if __name__ == '__main__':
    unittest.main()
