"""Synthetic HTTP and clocks only; never use credentials or actual target data."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

import manage_trade_snapshots as cli
import trade_snapshot_store as store

KEY = 'synthetic-test-credential'
NOW = datetime.fromisoformat('2026-11-03T10:00:00+09:00')


def trade(price='30000', **updates):
    row = dict(dealYear='2026', dealMonth='6', dealDay='1', sggCd='43113',
               aptSeq='43113-fixture', dealAmount=price, cdealType='', cdealDay='')
    return {**row, **updates}


def xml_page(rows, total=None, page=1, code='000', size=1000):
    root = ET.Element('response')
    header = ET.SubElement(root, 'header')
    ET.SubElement(header, 'resultCode').text = code
    body = ET.SubElement(root, 'body')
    for key, value in dict(totalCount=len(rows) if total is None else total,
                           pageNo=page, numOfRows=size).items():
        ET.SubElement(body, key).text = str(value)
    items = ET.SubElement(body, 'items')
    for row in rows:
        item = ET.SubElement(items, 'item')
        for key, value in row.items():
            ET.SubElement(item, key).text = value
    return ET.tostring(root, encoding='utf-8')


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.clock = patch.object(store, 'now_seoul', return_value=NOW).start()
        self.addCleanup(patch.stopall)

    def collect(self, rows=None, stamp=NOW, pages=None):
        self.clock.return_value = stamp
        if pages is None:
            pages = [xml_page(rows if rows is not None else [trade()])]
        session = Mock()
        session.get.side_effect = [Mock(status_code=200, content=page) for page in pages]
        with patch.object(store.requests, 'Session', return_value=session):
            result = store.collect_month(self.root, '202606', KEY)
        session.close.assert_called_once()
        return result

    def folder(self, result):
        return self.root / 'versions' / result['snapshot_id']

    def test_records_verified_pages_hashes_and_next_day_availability(self):
        result = self.collect()
        manifest, rows = store.verify_snapshot(self.root, result['snapshot_id'])
        self.assertEqual(rows, [trade()])
        self.assertEqual(manifest['available_from_date'], '2026-11-04')
        self.assertEqual(manifest['pages'][0]['received_at'], NOW.isoformat())
        self.assertFalse(manifest['first_publication_time_proven'])
        self.assertFalse(manifest['automatic_model_activation'])

    def test_zero_rows_still_requires_one_complete_successful_page(self):
        result = self.collect(rows=[])
        manifest, rows = store.verify_snapshot(self.root, result['snapshot_id'])
        self.assertEqual(manifest['raw_rows'], 0)
        self.assertEqual(len(manifest['pages']), 1)
        self.assertEqual(rows, [])

    def test_validation_crossing_midnight_defers_availability_another_day(self):
        original_verify = store._verify_contents
        def validate_then_advance(*args):
            result = original_verify(*args)
            self.clock.return_value = datetime.fromisoformat('2026-11-04T00:01:00+09:00')
            return result
        with patch.object(store, '_verify_contents', side_effect=validate_then_advance):
            result = self.collect()
        manifest, _ = store.verify_snapshot(self.root, result['snapshot_id'])
        self.assertEqual(manifest['collection_completed_at'], '2026-11-04T00:01:00+09:00')
        self.assertEqual(result['available_from_date'], '2026-11-05')

    def test_multi_page_count_and_raw_rows_are_exact(self):
        rows = [trade(str(10000 + index)) for index in range(1001)]
        result = self.collect(pages=[xml_page(rows[:1000], 1001), xml_page(rows[1000:], 1001, 2)])
        manifest, actual = store.verify_snapshot(self.root, result['snapshot_id'])
        self.assertEqual(actual, rows)
        self.assertEqual(len(manifest['pages']), 2)

    def test_october_guard_runs_before_http_or_directory_creation(self):
        with patch.object(store.requests, 'Session') as session:
            with self.assertRaises(ValueError):
                store.collect_month(self.root, '202610', KEY)
        session.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_cli_october_guard_runs_before_credential_prompt(self):
        original_get = cli.os.environ.get
        with patch('sys.argv', ['manage_trade_snapshots.py', 'collect', '--month', '202610']), \
                patch.object(cli.os.environ, 'get', wraps=original_get) as environment, \
                patch.object(cli.getpass, 'getpass') as prompt, \
                self.assertRaises(SystemExit) as stopped:
            cli.main()
        self.assertEqual(stopped.exception.code, 1)
        self.assertFalse(any(call.args and call.args[0] == 'MOLIT_SERVICE_KEY'
                             for call in environment.call_args_list))
        prompt.assert_not_called()

    def test_future_or_unmatured_month_rejected_without_http(self):
        for month in ('202611', '202701'):
            with self.subTest(month=month), patch.object(store.requests, 'Session') as session:
                with self.assertRaises(ValueError):
                    store.collect_month(self.root, month, KEY)
                session.assert_not_called()

    def test_maturity_month_end_and_leap_date(self):
        self.clock.return_value = datetime.fromisoformat('2024-03-29T10:00:00+09:00')
        with self.assertRaises(ValueError):
            store.preflight_month('202402')
        self.clock.return_value = datetime.fromisoformat('2024-03-30T10:00:00+09:00')
        store.preflight_month('202402')

    def test_failed_http_keeps_attempt_but_no_selectable_version_or_secret(self):
        session = Mock()
        session.get.side_effect = RuntimeError(KEY)
        with patch.object(store.requests, 'Session', return_value=session):
            with self.assertRaises(RuntimeError) as failure:
                store.collect_month(self.root, '202606', KEY)
        self.assertNotIn(KEY, str(failure.exception))
        files = [path for path in self.root.rglob('*') if path.is_file()]
        self.assertTrue(any(path.name == 'FAILED.json' for path in files))
        self.assertFalse(any(path.name == 'COMMITTED.json' for path in files))
        self.assertTrue(all(KEY.encode() not in path.read_bytes() for path in files))
        with self.assertRaises(ValueError):
            store.select_versions(self.root, '2026-11-03', ['202606'])

    def test_credential_echo_is_never_written(self):
        with self.assertRaises(RuntimeError):
            self.collect(rows=[trade(note=KEY)])
        self.assertFalse(list(self.root.rglob('*.xml')))
        self.assertTrue(all(KEY.encode() not in path.read_bytes() for path in self.root.rglob('*.json')))

    def test_bad_response_metadata_scope_dates_and_incomplete_page_fail_closed(self):
        pages = [xml_page([trade()], page=2), xml_page([trade()], size=10),
                 xml_page([trade()], code='99'), xml_page([trade()], total=2),
                 xml_page([trade(sggCd='11110')]), xml_page([trade(dealMonth='7')]),
                 xml_page([trade(dealDay='32')]), b'not XML']
        for content in pages:
            with self.subTest(content=content[:30]), self.assertRaises(RuntimeError):
                self.collect(pages=[content])
        self.assertFalse(list(self.root.rglob('COMMITTED.json')))

    def test_changing_total_between_pages_is_rejected(self):
        rows = [trade(str(index)) for index in range(1000)]
        with self.assertRaises(RuntimeError):
            self.collect(pages=[xml_page(rows, 1001), xml_page([trade()], 1002, 2)])

    def test_same_day_is_ineligible_and_following_day_is_eligible(self):
        result = self.collect()
        with self.assertRaises(ValueError):
            store.select_versions(self.root, '2026-11-03', ['202606'])
        self.clock.return_value = datetime.fromisoformat('2026-11-04T00:00:00+09:00')
        receipt = store.select_versions(self.root, '2026-11-04', ['202606'])
        self.assertEqual(receipt['selected'][0]['snapshot_id'], result['snapshot_id'])
        self.assertFalse(receipt['model_prediction_performed'])
        self.assertTrue((self.root / 'selection_receipts' / (receipt['receipt_id'] + '.json')).exists())

    def test_past_selection_uses_old_version_and_new_selection_replaces_whole_month(self):
        old = self.collect(rows=[trade(), trade('25000')])
        later = datetime.fromisoformat('2026-11-05T10:00:00+09:00')
        new = self.collect(rows=[trade('31000', cdealType='O', cdealDay='26.11.04')], stamp=later)
        self.clock.return_value = datetime.fromisoformat('2026-11-06T10:00:00+09:00')
        past = store.select_versions(self.root, '2026-11-04', ['202606'])
        current = store.select_versions(self.root, '2026-11-06', ['202606'])
        self.assertEqual(past['selected'][0]['snapshot_id'], old['snapshot_id'])
        self.assertEqual(current['selected'][0]['snapshot_id'], new['snapshot_id'])
        self.assertEqual(current['selected'][0]['raw_rows'], 1)
        self.assertTrue(current['whole_month_version_replacement'])

    def test_future_version_raw_pages_are_not_read_for_past_selection(self):
        old = self.collect()
        new = self.collect(stamp=datetime.fromisoformat('2026-11-05T10:00:00+09:00'))
        self.clock.return_value = datetime.fromisoformat('2026-11-06T10:00:00+09:00')
        original = store._read
        def limited_read(folder, name):
            if Path(folder).name == new['snapshot_id'] and name.endswith('.xml'):
                self.fail('Future raw values were opened')
            return original(folder, name)
        with patch.object(store, '_read', side_effect=limited_read):
            receipt = store.select_versions(self.root, '2026-11-04', ['202606'])
        self.assertEqual(receipt['selected'][0]['snapshot_id'], old['snapshot_id'])

    def test_missing_month_never_silently_returns_partial_selection(self):
        self.collect()
        self.clock.return_value = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        with self.assertRaises(ValueError):
            store.select_versions(self.root, '2026-11-04', ['202605', '202606'])
        self.assertFalse((self.root / 'selection_receipts').exists())

    def test_selection_rejects_future_date_duplicates_and_reserved_month(self):
        for stamp, months in [('2026-11-04', ['202606']), ('2026-11-03', ['202610']),
                               ('2026-11-03', ['202606', '202606'])]:
            with self.subTest(stamp=stamp, months=months), self.assertRaises(ValueError):
                store.select_versions(self.root, stamp, months)

    def test_diff_preserves_duplicate_occurrences_and_does_not_invent_trade_linkage(self):
        old = self.collect(rows=[trade(), trade(), trade('20000')])
        new = self.collect(rows=[trade(), trade('31000')],
                           stamp=datetime.fromisoformat('2026-11-05T10:00:00+09:00'))
        result = store.compare_versions(self.root, old['snapshot_id'], new['snapshot_id'])
        self.assertEqual(result['added_row_occurrences'], 1)
        self.assertEqual(result['removed_row_occurrences'], 2)
        self.assertEqual(result['identical_row_occurrences_retained'], 1)
        self.assertFalse(result['corrections_linked_to_individual_transactions'])

    def test_tampered_xml_or_manifest_is_rejected(self):
        for filename in ('page0001.xml', 'manifest.json', 'attempt.json'):
            with self.subTest(filename=filename):
                result = self.collect()
                path = self.folder(result) / filename
                path.write_bytes(path.read_bytes() + b' ')
                with self.assertRaises(ValueError):
                    store.verify_snapshot(self.root, result['snapshot_id'])

    def test_extra_file_and_source_symlink_are_rejected(self):
        result = self.collect()
        folder = self.folder(result)
        extra = folder / 'surplus.xml'
        extra.write_bytes(b'extra')
        with self.assertRaises(ValueError):
            store.verify_snapshot(self.root, result['snapshot_id'])
        extra.unlink()
        page = folder / 'page0001.xml'
        target = self.root / 'linked.xml'
        target.write_bytes(page.read_bytes())
        page.unlink()
        page.symlink_to(target)
        with self.assertRaises(ValueError):
            store.verify_snapshot(self.root, result['snapshot_id'])

    def test_committed_files_cannot_be_overwritten(self):
        result = self.collect()
        path = self.folder(result) / 'manifest.json'
        before = path.read_bytes()
        with self.assertRaises(FileExistsError):
            store._write_new(path, b'replacement')
        self.assertEqual(path.read_bytes(), before)

    def test_incomplete_attempt_is_not_used(self):
        pending = self.root / 'versions' / ('a' * 32)
        pending.mkdir(parents=True)
        (pending / 'attempt.json').write_text('{}')
        with self.assertRaises(ValueError):
            store.select_versions(self.root, '2026-11-03', ['202606'])

    def test_ambiguous_completion_times_require_review(self):
        self.collect()
        self.collect(rows=[trade('31000')])
        self.clock.return_value = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        with self.assertRaises(ValueError):
            store.select_versions(self.root, '2026-11-04', ['202606'])

    def test_receipt_reload_keeps_pinned_version_after_new_collection(self):
        old = self.collect()
        self.clock.return_value = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        receipt = store.select_versions(self.root, '2026-11-04', ['202606'])
        self.collect(rows=[trade('31000')], stamp=datetime.fromisoformat('2026-11-05T10:00:00+09:00'))
        recorded, data = store.load_selection(self.root, receipt['receipt_id'])
        self.assertEqual(recorded['selected'][0]['snapshot_id'], old['snapshot_id'])
        self.assertEqual(data['202606'], [trade()])

    def test_receipt_reload_rejects_changed_source(self):
        result = self.collect()
        self.clock.return_value = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        receipt = store.select_versions(self.root, '2026-11-04', ['202606'])
        page = self.folder(result) / 'page0001.xml'
        page.write_bytes(xml_page([trade('90000')]))
        with self.assertRaises(ValueError):
            store.load_selection(self.root, receipt['receipt_id'])

    def test_receipt_reload_rejects_early_use_or_changed_source_hash(self):
        self.collect()
        self.clock.return_value = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        receipt = store.select_versions(self.root, '2026-11-04', ['202606'])
        path = self.root / 'selection_receipts' / (receipt['receipt_id'] + '.json')
        original = path.read_bytes()
        for field in ('date', 'hash'):
            changed = json.loads(original)
            if field == 'date':
                changed['requested_as_of_date'] = '2026-11-03'
            else:
                changed['selected'][0]['manifest_sha256'] = '0' * 64
            path.write_text(json.dumps(changed))
            with self.subTest(field=field), self.assertRaises(ValueError):
                store.load_selection(self.root, receipt['receipt_id'])


if __name__ == '__main__':
    unittest.main()
