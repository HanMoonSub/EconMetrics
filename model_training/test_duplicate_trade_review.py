"""Synthetic records test source duplicates without asserting independent trades."""
from copy import deepcopy
import unittest

from duplicate_trade_review import review


def row(**changes):
    return {**dict(aptSeq='43113-fixture', sggCd='43113', dealYear='2026', dealMonth='6',
                   dealDay='1', excluUseAr='84.5', floor='10', dealAmount='30000',
                   aptDong='', cdealType='', cdealDay=''), **changes}


def occurrence(index, payload=None, **changes):
    return {**dict(row=payload or row(), source_csv_row=str(index + 1), snapshot_id='a' * 32,
                   source_month='202606', page='page0001.xml', item_index=index), **changes}


class DuplicateReviewTests(unittest.TestCase):
    def test_identical_source_positions_are_retained_as_ambiguous_group(self):
        items = [occurrence(1), occurrence(2)]
        summary, groups, flagged = review(items, [row(), row()])
        self.assertEqual(summary['clean_identical_groups'], 1)
        self.assertEqual(summary['clean_flagged_occurrences'], 2)
        self.assertEqual(flagged, {'2', '3'})
        self.assertTrue(groups[0]['same_multiplicity_in_previous_snapshot'])
        self.assertFalse(groups[0]['transaction_identity_proven'])
        self.assertEqual(groups[0]['decision'], 'retain_and_quarantine_entire_group')

    def test_two_three_and_four_occurrences_are_counted_without_collapsing(self):
        items = []
        for size in [2, 3, 4]:
            for _ in range(size):
                items.append(occurrence(len(items) + 1, row(dealAmount=str(10000 * size))))
        summary, groups, flagged = review(items, [])
        self.assertEqual(summary['clean_multiplicity_histogram'], {2: 1, 3: 1, 4: 1})
        self.assertEqual((len(groups), len(flagged)), (3, 9))
        self.assertEqual(summary['source_rows_deleted'], 0)

    def test_cancelled_repetitions_are_accounted_separately(self):
        items = [occurrence(1, row(cdealType='O')), occurrence(2, row(cdealType='O')),
                 occurrence(3), occurrence(4)]
        summary, groups, flagged = review(items, [])
        self.assertEqual(summary['cancelled_flagged_occurrences'], 2)
        self.assertEqual(summary['clean_flagged_occurrences'], 2)
        self.assertEqual(flagged, {'4', '5'})
        self.assertEqual({group['decision'] for group in groups},
                         {'retain_cancelled_outside_inputs', 'retain_and_quarantine_entire_group'})

    def test_cancellation_date_alone_keeps_group_outside_clean_flags(self):
        payload = row(cdealDay='26.06.03')
        summary, _, flagged = review([occurrence(1, payload), occurrence(2, payload)], [])
        self.assertEqual(summary['cancelled_identical_groups'], 1)
        self.assertFalse(flagged)

    def test_different_buildings_with_same_coarse_key_are_not_deduplicated(self):
        summary, groups, flagged = review([occurrence(1, row(aptDong='101')),
                                          occurrence(2, row(aptDong='102'))], [])
        self.assertEqual(summary['coarse_key_distinct_record_collision_groups'], 1)
        self.assertEqual(summary['coarse_collision_differing_field_group_counts'], {'aptDong': 1})
        self.assertFalse(groups); self.assertFalse(flagged)

    def test_different_registration_metadata_is_preserved(self):
        summary, groups, _ = review([occurrence(1, row(rgstDate='26.06.10')),
                                     occurrence(2, row(rgstDate='26.06.11'))], [])
        self.assertFalse(groups)
        self.assertEqual(summary['coarse_collision_differing_field_group_counts'], {'rgstDate': 1})

    def test_missing_optional_fields_and_blank_strings_match_csv_normalization(self):
        _, groups, flagged = review([occurrence(1), occurrence(2, row(buyerGbn=' '))], [])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(flagged), 2)

    def test_provenance_differences_do_not_change_payload_comparison(self):
        summary, groups, _ = review([occurrence(1), occurrence(2)], [
            row(source_month='202606', collected_at='old-retrieval', snapshot_id='old'),
            row(source_month='202606', collected_at='another-retrieval', snapshot_id='other')])
        self.assertEqual(summary['clean_groups_with_same_previous_multiplicity'], 1)
        self.assertTrue(groups[0]['same_multiplicity_in_previous_snapshot'])

    def test_repeated_source_position_is_ingestion_error_not_a_trade_group(self):
        with self.assertRaises(ValueError):
            review([occurrence(1), occurrence(2, item_index=1)], [])

    def test_repeated_csv_source_line_is_rejected(self):
        with self.assertRaises(ValueError):
            review([occurrence(1), occurrence(2, source_csv_row='2')], [])

    def test_multiple_versions_of_one_month_cannot_be_merged(self):
        with self.assertRaises(ValueError):
            review([occurrence(1), occurrence(2, snapshot_id='b' * 32)], [])

    def test_month_scope_region_types_and_preprocessed_columns_are_rejected(self):
        for item in [occurrence(1, source_month='202605'), occurrence(1, row(sggCd='11110')),
                     occurrence(1, row(dealAmount=30000)), occurrence(1, item_index=True),
                     occurrence(1, row(price_manwon='30000'))]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                review([item], [])

    def test_previous_multiplicity_change_never_auto_releases_current_group(self):
        summary, groups, flagged = review([occurrence(1), occurrence(2)], [row()])
        self.assertEqual(summary['clean_groups_with_same_previous_multiplicity'], 0)
        self.assertEqual(summary['groups_auto_released'], 0)
        self.assertEqual(len(flagged), 2)
        self.assertEqual(groups[0]['decision'], 'retain_and_quarantine_entire_group')

    def test_review_does_not_mutate_source_records(self):
        items = [occurrence(1), occurrence(2)]
        saved = deepcopy(items)
        review(items, [row()])
        self.assertEqual(items, saved)

    def test_incomplete_source_is_not_reported_as_zero_duplicates(self):
        with self.assertRaises(ValueError):
            review([], [])


if __name__ == '__main__':
    unittest.main()
