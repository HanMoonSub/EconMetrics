"""Synthetic identity-collision tests using public-source shaped fixtures."""
import unittest

from prepare_apartment_catalog import build_catalog


def fixture(identifier='43113-1', name='합성단지', dong='12345', parcel='1', year='2000', day='2025-01-01'):
    y, m, d = day.split('-')
    raw = dict(aptSeq=identifier, aptNm=name, sggCd='43113', umdCd=dong, umdNm='합성동',
               bonbun=parcel, bubun='0', landCd='1', buildYear=year, dealYear=y, dealMonth=m, dealDay=d,
               cdealType='', cdealDay='', excluUseAr='80', floor='10', dealAmount='10000',
               roadNmSggCd='', roadNmCd='')
    clean = dict(aptSeq=identifier, sggCd='43113', umdCd=dong, built_year=year, area='80',
                 floor='10', price_manwon='10000', contract_date=day)
    return raw, clean


def build(fixtures):
    raw, clean = zip(*fixtures)
    return build_catalog([{**row, 'source_csv_row': str(i + 2)} for i, row in enumerate(clean)], list(raw))


class ApartmentCatalogPreparationTests(unittest.TestCase):
    def test_consistent_id_is_selectable_and_private_location_keys_are_not_published(self):
        items, summary = build([fixture(), fixture(day='2025-02-01')])
        self.assertEqual(summary['selectable_ids'], 1)
        self.assertEqual(items[0]['selection_status'], 'selectable')
        self.assertFalse(set(items[0]) & {'bonbun', 'bubun', 'landCd', 'jibun', 'latitude', 'longitude', 'price_manwon'})

    def test_same_public_parcel_keeps_both_ids_on_hold_without_merging(self):
        items, summary = build([fixture(), fixture(identifier='43113-2', name='다른단지', year='1990')])
        self.assertEqual(summary['review_required_ids'], 2)
        for item in items:
            self.assertIn('shared_public_parcel', item['review_reasons'])

    def test_duplicate_display_labels_are_held_even_when_parcels_differ(self):
        items, _ = build([fixture(), fixture(identifier='43113-2', parcel='2')])
        self.assertTrue(all('ambiguous_display_label' in row['review_reasons'] for row in items))

    def test_one_id_with_multiple_identity_values_is_held(self):
        items, _ = build([fixture(), fixture(dong='54321')])
        self.assertIn('multiple_identity_values', items[0]['review_reasons'])

    def test_missing_name_is_not_automatically_invented(self):
        items, _ = build([fixture(name='')])
        self.assertEqual(items[0]['selection_status'], 'review_required')
        self.assertIn('missing_identity_field', items[0]['review_reasons'])

    def test_reserved_identity_and_target_cannot_influence_inventory(self):
        reserved_raw, reserved = fixture(identifier='43113-999', day='2026-07-01')
        reserved_raw['dealAmount'] = 'not-read'; reserved['price_manwon'] = 'not-read'
        items, summary = build([fixture(), (reserved_raw, reserved)])
        self.assertEqual(len(items), 1)
        self.assertEqual(summary['reserved_rows_excluded'], 1)

    def test_wrong_source_identity_stops_before_catalog_publication(self):
        raw, clean = fixture()
        with self.assertRaises(ValueError):
            build([(raw, {**clean, 'aptSeq': '43113-2'})])


if __name__ == '__main__':
    unittest.main()
