"""Regression checks for case-bound identity review and conservative enrichment."""
from collections import defaultdict
from contextlib import redirect_stdout
from copy import deepcopy
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

from match_kapt_complexes import ROOT, apply_reviews, build, default_source, trade_identity_digest


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


class KaptReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.output = Path(cls.temp.name)
        cls.source = default_source()
        cls.snapshot = ROOT / 'data/external/kapt_20261026'
        cls.review_path = ROOT / 'data/reviews/kapt_identity_review_20261027.json'
        cls.document = json.loads(cls.review_path.read_text())
        cls.trades = read_csv(cls.source)
        cls.groups = defaultdict(list)
        for row in cls.trades:
            cls.groups[row['aptSeq']].append(row)
        cls.listing = json.loads((cls.snapshot / 'list_page1.json').read_text())['response']['body']['items']
        cls.good = {entry['kaptCode']: json.loads(
            (cls.snapshot / 'basis' / (entry['kaptCode'] + '.json')).read_text()
        )['response']['body']['item'] for entry in cls.listing}
        with redirect_stdout(io.StringIO()):
            cls.before = build(cls.source, cls.snapshot, cls.output / 'before')
            cls.after = build(cls.source, cls.snapshot, cls.output / 'after', cls.review_path)
        cls.baseline = read_csv(cls.output / 'before/complex_mapping.csv')
        cls.enriched = read_csv(cls.output / 'after/trades_enriched_snapshot.csv')

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def apply_document(self, document, mapping=None, groups=None, good=None):
        path = self.output / 'test_review.json'
        path.write_text(json.dumps(document, ensure_ascii=False))
        return apply_reviews(path, deepcopy(mapping if mapping is not None else self.baseline),
                             groups if groups is not None else self.groups, self.listing,
                             good if good is not None else self.good)

    def test_totals_and_original_rows(self):
        self.assertEqual((self.before['matched_complexes'], self.before['matched_trades']), (122, 3730))
        self.assertEqual((self.after['matched_complexes'], self.after['matched_trades']), (136, 4358))
        self.assertEqual(self.after['review_decision_counts'], {'hold': 5, 'accept_identity': 14})
        self.assertEqual(len(self.enriched), len(self.trades))
        for before, after in zip(self.trades, self.enriched):
            self.assertEqual(before, {key: after[key] for key in before})
        self.assertEqual(len({row['kapt_code'] for row in self.enriched if row['kapt_code']}), 136)

    def test_original_automatic_links_and_37_unmatched_unchanged(self):
        after = {row['aptSeq']: row for row in read_csv(self.output / 'after/complex_mapping.csv')}
        unmatched = 0
        for row in self.baseline:
            if row['match_status'].startswith('matched_') or row['match_status'] == 'unmatched':
                self.assertEqual(row['kaptCode'], after[row['aptSeq']]['kaptCode'])
                self.assertEqual(row['match_status'], after[row['aptSeq']]['match_status'])
            unmatched += row['match_status'] == 'unmatched'
        self.assertEqual(unmatched, 37)

    def test_held_groups_have_no_features(self):
        held = {case['aptSeq'] for case in self.document['cases'] if case['decision'] == 'hold'}
        rows = [row for row in self.enriched if row['aptSeq'] in held]
        self.assertEqual(len(rows), 68)
        for row in rows:
            self.assertEqual(row['kapt_code'], '')
            self.assertEqual(row['kapt_households'], '')
            self.assertEqual(row['kapt_use_approval_date'], '')
            self.assertEqual(row['kapt_review_decision'], 'hold')

    def test_disputed_fields_are_blank_without_editing_snapshot(self):
        for row in self.enriched:
            if row['aptSeq'] in ('43113-476', '43113-564'):
                self.assertTrue(row['kapt_code'])
                self.assertEqual(row['kapt_builder'], '')
            if row['aptSeq'] == '43113-564':
                self.assertEqual(row['kapt_use_approval_date'], '')
        self.assertEqual(self.good['A10022569']['kaptUsedate'], '20241127')

    def test_stale_snapshot_or_identity_rejected(self):
        good = deepcopy(self.good)
        good['A36184301']['doroJuso'] += ' changed'
        with self.assertRaisesRegex(ValueError, 'snapshot changed'):
            self.apply_document(self.document, good=good)
        groups = deepcopy(self.groups)
        groups['43113-28'][0]['jibun'] = 'different'
        with self.assertRaisesRegex(ValueError, 'Stale review'):
            self.apply_document(self.document, groups=groups)

    def test_prices_do_not_affect_identity_decisions(self):
        groups = deepcopy(self.groups)
        for rows in groups.values():
            for row in rows:
                row['price_manwon'] = '1'
                row['dealAmount'] = '1'
        self.apply_document(self.document, groups=groups)
        self.assertEqual(trade_identity_digest(groups['43113-28']),
                         trade_identity_digest(self.groups['43113-28']))

    def test_ambiguous_and_many_to_one_cannot_be_overridden(self):
        for seq in ('43113-51', '43113-115'):
            document = deepcopy(self.document)
            case = next(c for c in document['cases'] if c['aptSeq'] == seq)
            case.update(decision='accept_identity', kaptCode='A10021058' if seq == '43113-51' else 'A10022478')
            with self.assertRaisesRegex(ValueError, 'cannot bypass'):
                self.apply_document(document)

    def test_review_needs_evidence_valid_fields_and_unique_cases(self):
        for mutation, message in (
                (lambda d: next(c for c in d['cases'] if c['aptSeq'] == '43113-28').update(evidence=[]), 'cited observations'),
                (lambda d: d['cases'][0].update(withheld_fields=['wrong_field']), 'withheld'),
                (lambda d: d['cases'].append(d['cases'][0]), 'Duplicate')):
            document = deepcopy(self.document)
            mutation(document)
            with self.assertRaisesRegex(ValueError, message):
                self.apply_document(document)

    def test_final_shared_code_guard(self):
        mapping = deepcopy(self.baseline)
        record = next(row for row in mapping if row['aptSeq'] == '43113-28')
        another = next(row for row in mapping if row['kaptCode'])
        another['kaptCode'] = record['proposed_kaptCode']
        with self.assertRaisesRegex(ValueError, 'shared K-APT'):
            self.apply_document(self.document, mapping=mapping)


if __name__ == '__main__':
    unittest.main()
