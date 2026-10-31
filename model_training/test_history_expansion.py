"""Synthetic collection and rolling-history guards; no external API is called."""
from contextlib import redirect_stdout
from datetime import date, timedelta
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pandas as pd

from collect_trade_data import collect, month_range
from compare_history_features import RATE, compare, join_rates
from compare_public_features import ROOT, read_rows, validate_trades
from prepare_history_dataset import OUTPUT, PROTOCOL, REPORT, prepare, verify_collection


def source_trade(month, index=0):
    return dict(cdealType='', cdealDay='', excluUseAr=str(70 + index * 10), floor='10',
                buildYear='2000', dealAmount=str(30000 + index * 1000),
                dealYear=month[:4], dealMonth=str(int(month[4:])), dealDay=str(5 + index * 10),
                sggCd='43113', umdCd='12345', aptSeq='synthetic-apartment-' + str(index))


def xml_page(rows, total=None):
    root = ET.Element('response')
    ET.SubElement(ET.SubElement(root, 'header'), 'resultCode').text = '000'
    body = ET.SubElement(root, 'body')
    ET.SubElement(body, 'totalCount').text = str(len(rows) if total is None else total)
    items = ET.SubElement(body, 'items')
    for row in rows:
        item = ET.SubElement(items, 'item')
        for name, value in row.items():
            ET.SubElement(item, name).text = value
    return ET.tostring(root, encoding='utf-8')


def fixture(folder, protocol, count=2, retrieved='2026-10-31T12:00:00+09:00'):
    folder = Path(folder)
    xml = folder / 'input_xml'; xml.mkdir()
    for month in month_range(protocol['collection_start_month'], protocol['collection_end_month']):
        (xml / (month + '_page1.xml')).write_bytes(xml_page([source_trade(month, i) for i in range(count)]))
    with redirect_stdout(io.StringIO()):
        collect(protocol['collection_start_month'], protocol['collection_end_month'],
                folder / 'collection', xml_dir=xml, collected_at=retrieved)
    return folder / 'collection'


def rates():
    return [{'change_date': changed, 'available_from': (date.fromisoformat(changed) + timedelta(days=1)).isoformat(),
             'value_pct': value} for changed, value in
            [('2023-01-13', '3.50'), ('2024-10-11', '3.25'), ('2025-05-29', '2.50')]]


class HistoryExpansionTests(unittest.TestCase):
    def setUp(self):
        self.protocol = json.loads((ROOT / PROTOCOL).read_text())
        self.protocol['forest']['n_estimators'] = 2

    def short_protocol(self):
        return {**self.protocol, 'collection_start_month': '202608', 'collection_end_month': '202609'}

    def test_access_rejection_stops_after_one_request_and_never_claims_complete(self):
        for status in (401, 403):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as folder:
                with patch('collect_trade_data.requests.Session') as factory, patch('collect_trade_data.time.sleep'):
                    factory.return_value.get.return_value.status_code = status
                    with self.assertRaisesRegex(RuntimeError, 'API access denied'):
                        collect('202401', '202609', folder, key='synthetic-test-token')
                    self.assertEqual(factory.return_value.get.call_count, 1)
                manifest = json.loads((Path(folder) / 'collection_manifest.json').read_text())
                self.assertFalse(manifest['complete'])
                self.assertTrue(manifest['access_denied'])
                self.assertEqual(manifest['attempted_months'], 1)
                self.assertEqual(manifest['requested_months'], 33)

    def test_verified_xml_csv_and_counts_agree(self):
        with tempfile.TemporaryDirectory() as folder:
            source = fixture(folder, self.short_protocol())
            manifest, monthly, pages = verify_collection(source, self.short_protocol())
            self.assertTrue(manifest['complete'])
            self.assertEqual(len(monthly), 2)
            self.assertEqual(len(pages), 2)

    def test_optional_omitted_xml_fields_are_equivalent_to_csv_blank_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            protocol = self.short_protocol()
            source = fixture(folder, protocol)
            path = source / 'raw_xml/202608_page1.xml'
            rows = [source_trade('202608', 0), source_trade('202608', 1)]
            rows[0]['aptDong'] = ''
            path.write_bytes(xml_page(rows))
            verify_collection(source, protocol)

    def test_missing_month_or_incomplete_manifest_cannot_enter_preparation(self):
        with tempfile.TemporaryDirectory() as folder:
            source = fixture(folder, self.short_protocol())
            path = source / 'collection_manifest.json'
            manifest = json.loads(path.read_text()); manifest['complete'] = False
            path.write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                verify_collection(source, self.short_protocol())
            manifest['complete'] = True; path.write_text(json.dumps(manifest))
            pd.read_csv(source / 'monthly_summary.csv').iloc[:1].to_csv(source / 'monthly_summary.csv', index=False)
            with self.assertRaises(ValueError):
                verify_collection(source, self.short_protocol())

    def test_wrong_contract_month_region_and_changed_csv_are_rejected(self):
        for column, value in [('dealMonth', '7'), ('sggCd', '00000'), ('dealAmount', '999999')]:
            with self.subTest(column=column), tempfile.TemporaryDirectory() as folder:
                source = fixture(folder, self.short_protocol())
                path = source / 'apt_trade_heungdeok_raw.csv'
                data = pd.read_csv(path, dtype=str, keep_default_na=False)
                data.loc[0, column] = value; data.to_csv(path, index=False)
                with self.assertRaises(ValueError):
                    verify_collection(source, self.short_protocol())

    def test_duplicate_pages_or_page_gaps_are_rejected(self):
        for page_number in (2, 3):
            with self.subTest(page=page_number), tempfile.TemporaryDirectory() as folder:
                source = fixture(folder, self.short_protocol())
                first = source / 'raw_xml/202608_page1.xml'
                (first.parent / f'202608_page{page_number}.xml').write_bytes(first.read_bytes())
                with self.assertRaises(ValueError):
                    verify_collection(source, self.short_protocol())

    def test_prepared_snapshot_has_minimal_columns_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); source = fixture(root, self.protocol)
            (root / PROTOCOL).parent.mkdir(parents=True); (root / PROTOCOL).write_text(json.dumps(self.protocol))
            with redirect_stdout(io.StringIO()):
                info = prepare(source, root)
            self.assertEqual(info['raw_rows'], 66)
            self.assertEqual(info['clean_rows'], 66)
            self.assertEqual(info['cancelled_rows'], 0)
            self.assertNotIn('jibun', read_rows(root / OUTPUT)[0])
            self.assertNotIn('aptNm', read_rows(root / OUTPUT)[0])
            with self.assertRaises(ValueError):
                prepare(source, root)

    def test_newest_contract_month_needs_the_reporting_buffer(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); source = fixture(root, self.protocol, retrieved='2026-10-01T12:00:00+09:00')
            (root / PROTOCOL).parent.mkdir(parents=True); (root / PROTOCOL).write_text(json.dumps(self.protocol))
            with self.assertRaises(ValueError), redirect_stdout(io.StringIO()):
                prepare(source, root)
            self.assertFalse((root / OUTPUT).exists())
            self.assertFalse((root / REPORT / 'collection_validation.json').exists())

    def test_rate_change_applies_only_from_the_next_day(self):
        data = pd.DataFrame({'contract_date': pd.to_datetime(['2025-05-29', '2025-05-30'])})
        self.assertEqual(join_rates(data, rates())[RATE].tolist(), [3.25, 2.5])

    def test_missing_anchor_duplicate_or_invalid_availability_is_rejected(self):
        data = pd.DataFrame({'contract_date': pd.to_datetime(['2024-01-01'])})
        with self.assertRaises(ValueError):
            join_rates(data, rates()[1:])
        with self.assertRaises(ValueError):
            join_rates(data, rates() + rates()[:1])
        broken = rates(); broken[0]['available_from'] = broken[0]['change_date']
        with self.assertRaises(ValueError):
            join_rates(data, broken)

    def test_history_comparison_excludes_reserved_targets_and_contains_multiple_rates(self):
        with tempfile.TemporaryDirectory() as folder:
            source = fixture(folder, self.protocol)
            # Reuse the real preprocessing stage but only with synthetic rows.
            from preprocess_data import preprocess
            with redirect_stdout(io.StringIO()):
                clean = preprocess(source / 'apt_trade_heungdeok_raw.csv', source / 'prepared')
            data = validate_trades(read_rows(clean), self.protocol)
            first = compare(data, rates(), self.protocol)
            data.loc[data['contract_date'].ge('2026-07-01'), 'price_manwon'] = 999999999
            second = compare(data, rates(), self.protocol)
            self.assertEqual(first, second)
            self.assertEqual(first['reserved_rows_not_scored'], 6)
            self.assertEqual(len(first['results']['baseline']['folds']), 9)
            self.assertTrue(all(len(row['train_rate_levels']) > 1
                                for row in first['results']['baseline']['folds']))

    def test_no_rate_variation_or_deployment_flags_block_comparison(self):
        data = pd.DataFrame({'contract_date': pd.to_datetime(['2024-01-01', '2024-06-01'])})
        with self.assertRaises(ValueError):
            compare(data, rates()[:1], self.protocol)
        protocol = {**self.protocol, 'score_reserved_rows': True}
        with self.assertRaises(ValueError):
            compare(data, rates(), protocol)


if __name__ == '__main__':
    unittest.main()
