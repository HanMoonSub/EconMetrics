import unittest

from import_navigation_data import parse_monthly_buildings


class NavigationImportTests(unittest.TestCase):
    key = ('431130000001', '0', '1', '0')

    def row(self, *, identifier='0'*24+'1', x='1000000', y='1800000', status=''):
        fields = ['']*33
        fields[4], fields[6], fields[7], fields[8] = self.key
        fields[10], fields[25], fields[26], fields[32] = identifier, x, y, status
        # All identifiers and coordinates in this test are synthetic.
        return '|'.join(fields)+'\r\n'

    def test_monthly_blank_status_and_source_identifier_preserved(self):
        rows, counts = parse_monthly_buildings([self.row()], {self.key}, snapshot_type='monthly_full')
        self.assertEqual(rows[0]['source_feature_id'], '0'*24+'1')
        self.assertEqual(rows[0]['record_status'], 'active')
        self.assertEqual(counts['blank_change_code_rows'], 1)
        with self.assertRaises(ValueError):
            parse_monthly_buildings([self.row()], {self.key}, snapshot_type='daily_changes')

    def test_minimization_and_no_missing_or_deleted_coordinate_imputation(self):
        rows, counts = parse_monthly_buildings([
            self.row(status='63'), self.row(identifier='0'*24+'2', x=''),
            self.row(identifier='0'*24+'3', x='0'),
            self.row(identifier='0'*24+'4')], {self.key}, snapshot_type='monthly_full')
        self.assertEqual(len(rows), 1)
        self.assertEqual(counts['target_deleted_rows'], 1)
        self.assertEqual(counts['target_missing_entrance_rows'], 1)
        self.assertEqual(counts['target_zero_entrance_rows'], 1)
        self.assertEqual(parse_monthly_buildings([self.row()], set(), snapshot_type='monthly_full')[0], [])

    def test_ambiguous_schema_duplicate_identifier_and_unknown_status_stop(self):
        for lines in [[self.row()+'|'], [self.row(), self.row()], [self.row(status='99')]]:
            with self.assertRaises(ValueError):
                parse_monthly_buildings(lines, {self.key}, snapshot_type='monthly_full')

    def test_invalid_values_do_not_appear_in_diagnostics(self):
        for value in ('private-value-marker', 'nan', 'inf'):
            with self.assertRaises(ValueError) as error:
                parse_monthly_buildings([self.row(x=value)], {self.key}, snapshot_type='monthly_full')
            self.assertNotIn(value, str(error.exception))


if __name__ == '__main__':
    unittest.main()
