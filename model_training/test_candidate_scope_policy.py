"""Scope and update rules are data availability checks, never model accuracy."""
import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest

from candidate_scope_policy import CandidateScopePolicy, LOCK, POLICY, evaluation_screen, file_digest, monthly_plan


class CandidateScopePolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = CandidateScopePolicy()
        cls.example = None
        for row in cls.base.rows:
            request = {'region_code':'43113','apartment_id':row['aptSeq'],'as_of_date':'2026-10-01',
                       'area':float(row['area']),'floor':int(row['floor']),'built_year':int(row['built_year'])}
            if cls.base.assess(request)['research_scope_eligible']:
                cls.example = request;break
        assert cls.example is not None

    def setUp(self):
        self.checker = copy.deepcopy(self.base)
        self.request = dict(self.example)

    def test_supported_research_input_never_turns_into_a_serving_price(self):
        result = self.checker.assess(self.request)
        self.assertTrue(result['research_scope_eligible'])
        self.assertFalse(result['candidate_price_available'])
        self.assertIn('new_period_evaluation_pending',result['serving_block_reasons'])
        self.assertNotIn('reference_refresh_required',result['serving_block_reasons'])
        self.assertNotIn('predicted_price',result)
        stale=self.checker.assess({**self.request,'as_of_date':'2026-11-15'})
        self.assertIn('reference_refresh_required',stale['serving_block_reasons'])
        self.assertFalse(stale['research_scope_eligible'])

    def test_zero_one_two_and_three_rows_keep_the_inherited_support_boundary(self):
        for n in range(4):
            self.checker.dates[self.request['apartment_id']] = [date(2026,6,1)] * n
            result = self.checker.assess(self.request)
            self.assertEqual(result['own_trade_rows'],n)
            self.assertEqual('insufficient_own_history' in result['blocking_reasons'],n<3)

    def test_history_lower_bound_and_fixed_pool_exclusion_are_explicit(self):
        self.checker.dates[self.request['apartment_id']] = [date(2025,10,30),date(2025,10,31),
            date(2026,8,31),date(2026,9,30),date(2026,10,1)]
        self.assertEqual(self.checker.assess({**self.request,'as_of_date':'2026-10-31'})['own_trade_rows'],3)

    def test_known_identity_conflict_is_removed_from_training_and_reference_pools(self):
        self.assertEqual(len(self.checker.rows),11370)
        self.assertFalse(any(row['aptSeq']=='43113-51' for row in self.checker.rows))
        self.assertEqual(self.checker.dates['43113-51'],[])
        result=self.checker.assess({**self.request,'apartment_id':'43113-51','built_year':1988})
        self.assertIn('known_identity_source_conflict',result['blocking_reasons'])

    def test_missing_approval_year_remains_a_warning_with_reported_year_preserved(self):
        self.checker.dates['43113-30']=[date(2026,6,1)]*3
        result=self.checker.assess({**self.request,'apartment_id':'43113-30','built_year':1988})
        self.assertIn('approval_year_unverified_keep_reported_year',result['warnings'])
        self.assertNotIn('reported_year_mismatch',result['blocking_reasons'])
        self.assertEqual(self.checker.items['43113-30']['built_year'],1988)

    def test_feature_type_range_and_reported_year_disagreement_block_scope(self):
        for field,value in [('area',True),('area',float('nan')),('area',1000),('floor',1.5),
                            ('floor',100),('built_year',1900),('built_year','2000')]:
            with self.subTest(field=field,value=value):
                self.assertFalse(self.checker.assess({**self.request,field:value})['research_scope_eligible'])

    def test_region_unknown_id_noncanonical_date_and_client_asserted_support_are_rejected(self):
        for key,value in [('region_code','other-region'),('apartment_id','private-marker'),
                          ('as_of_date','20261001'),('as_of_date','2026-07-01'),('as_of_date','2026-10-99')]:
            with self.subTest(key=key):
                result=self.checker.assess({**self.request,key:value})
                self.assertFalse(result['research_scope_eligible'])
                self.assertNotIn('private-marker',json.dumps(result))
        with self.assertRaises(ValueError):self.checker.assess({**self.request,'own_trade_rows':999})

    def test_monthly_collection_dates_cover_year_end_and_leap_month(self):
        for year,month,expected in [(2026,10,'2026-11-30'),(2026,11,'2026-12-30'),
                                    (2026,12,'2027-01-30'),(2028,2,'2028-03-30')]:
            plan=monthly_plan(year,month)
            self.assertEqual(plan['collection_eligible_on'],expected)
            self.assertFalse(plan['automatic_collection_scheduled'])
            self.assertFalse(plan['automatic_activation'])
        with self.assertRaises(ValueError):monthly_plan(2026,13)

    def test_changed_policy_fails_the_frozen_manifest_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in [POLICY,LOCK]:
                target=root/name;target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes((self.checker.root/name).read_bytes())
            p=root/POLICY;p.write_bytes(p.read_bytes()+b' ')
            with self.assertRaises(ValueError):CandidateScopePolicy(root)

    def test_csv_digest_is_portable_without_rewriting_original_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,b=Path(tmp)/'a.csv',Path(tmp)/'b.csv'
            a.write_bytes(b'column\r\nvalue\r\n');b.write_bytes(b'column\nvalue\n')
            self.assertEqual(file_digest(a),file_digest(b))
            self.assertIn(b'\r\n',a.read_bytes())

    def summary(self):
        return {'eligible_rows':100,'distinct_ids':20,'within_10_count':80,'candidate_mae':950.,'baseline_mae':1000.,
                'same_rows_compared':True,'per_id_report_present':True,'excluded_cohort_report_present':True,
                'period_start':'2026-10-01','period_end_exclusive':'2026-11-01','policy_id':self.checker.policy['policy_id']}

    def test_passing_synthetic_evaluation_screen_still_cannot_activate_prices(self):
        result=evaluation_screen(self.summary(),self.checker.policy)
        self.assertTrue(result['meets_research_screen'])
        self.assertFalse(result['candidate_price_available'])

    def test_wrong_period_low_support_error_and_unpaired_cohorts_fail_the_screen(self):
        for key,value in [('eligible_rows',99),('distinct_ids',19),('within_10_count',79),
                          ('candidate_mae',1000.),('same_rows_compared',False),
                          ('period_start','2026-07-01'),('excluded_cohort_report_present',False)]:
            with self.subTest(key=key):
                result=evaluation_screen({**self.summary(),key:value},self.checker.policy)
                self.assertFalse(result['meets_research_screen'])
                self.assertFalse(result['candidate_price_available'])
        with self.assertRaises(ValueError):evaluation_screen({**self.summary(),'within_10_count':101},self.checker.policy)
        with self.assertRaises(ValueError):evaluation_screen({**self.summary(),'candidate_mae':float('nan')},self.checker.policy)


if __name__ == '__main__':
    unittest.main()
