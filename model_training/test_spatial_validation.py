"""Synthetic chronological isolation, cluster weighting and validation workflow checks."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from compare_spatial_models import VARIANTS, spatial_index
from test_segmented_models import ROAD, trade
from test_spatial_model_comparison import location, source_files
from validate_spatial_models import (MODES, PROTOCOL, ROOT, cluster_interval,
    price_free_window_queries, run_fold, screen_candidate, summarize, validate_protocol)


class SpatialValidationTests(unittest.TestCase):
    def protocol(self):
        protocol = json.loads((ROOT / PROTOCOL).read_text())
        protocol['forest']['n_estimators'] = 2
        return protocol

    def model(self):
        value = json.loads((ROOT / 'model_training/reviewed_candidate_plan_20261103.json').read_text())['model']
        value['forest']['n_estimators'] = 2
        return value

    def test_protected_windows_overlap_and_web_activation_are_rejected(self):
        protocol = self.protocol(); validate_protocol(protocol)
        for changes in [{'windows': [['2026-01-01','2026-04-01'],['2026-03-01','2026-05-01'],['2026-05-01','2026-07-01']]},
                        {'windows': [['2026-01-01','2026-03-01'],['2026-03-01','2026-05-01'],['2026-09-01','2026-10-01']]},
                        {'automatic_web_activation': True}, {'historical_facility_availability_verified': True}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_protocol({**protocol, **changes})

    def frames(self):
        rows = [trade('2025-10-01', 1, apt='43113-1'), trade('2025-11-01', 2, apt='43113-1'),
                trade('2025-12-01', 3, apt='43113-1', road='431130000002')]
        for row in rows: row['source_month'] = row['contract_date'].strftime('%Y%m')
        targets = pd.DataFrame([trade('2026-01-01', 10, apt='43113-1', road='target-road-must-not-be-used')])
        return pd.DataFrame(rows), targets

    def test_target_prices_and_target_road_cannot_enter_validation_queries(self):
        train, targets = self.frames()
        first = price_free_window_queries(train, targets, '2026-01-01','2026-03-01', self.model(), 'monthly_mature')
        targets['price_manwon'] *= 10000; targets['public_road_code'] = 'another-target-road'
        second = price_free_window_queries(train, targets, '2026-01-01','2026-03-01', self.model(), 'monthly_mature')
        pd.testing.assert_frame_equal(first, second)
        self.assertNotIn('price_manwon', first)
        self.assertEqual(first.public_road_code.iloc[0], ROAD)
        lag = price_free_window_queries(train, targets, '2026-01-01','2026-03-01', self.model(), 'contract_lag')
        self.assertEqual(lag.public_road_code.iloc[0], '')

    def test_gap_overlap_and_protected_targets_stop_before_features(self):
        train, targets = self.frames()
        changed = train.copy(); changed.loc[0,'contract_date'] = pd.Timestamp('2025-12-20')
        for training, held, start, end in [(changed, targets, '2026-01-01','2026-03-01'),
                                          (train, targets.assign(source_csv_row='1'), '2026-01-01','2026-03-01'),
                                          (train, targets, '2026-09-01','2026-10-01')]:
            with self.assertRaises(ValueError): price_free_window_queries(training, held, start, end, self.model(), 'contract_lag')

    def test_cluster_interval_has_correct_sign_and_is_reproducible(self):
        ids = np.repeat(['a','b','c','d','e','f'], 3)
        actual = np.full(len(ids), 100.)
        result = cluster_interval(actual, actual+20, actual+5, ids, repetitions=200)
        self.assertEqual(result['interval']['mae_improvement_manwon_95'], [15.,15.])
        self.assertEqual(result, cluster_interval(actual, actual+20, actual+5, ids, repetitions=200))
        worse = cluster_interval(actual, actual+5, actual+20, ids, repetitions=200)
        self.assertEqual(worse['interval']['mae_improvement_manwon_95'], [-15.,-15.])

    def test_cluster_resampling_preserves_whole_ids_with_transaction_weights(self):
        ids = np.array(['a','a','a','b','c','d','e','f'])
        actual = np.full(len(ids),100.)
        control, candidate = actual+np.arange(1,len(ids)+1), actual+2
        one = cluster_interval(actual,control,candidate,ids,repetitions=200)
        two = cluster_interval(np.tile(actual,2),np.tile(control,2),np.tile(candidate,2),np.tile(ids,2),repetitions=200)
        self.assertEqual(one,two)

    def test_small_cluster_count_and_invalid_actual_do_not_invent_certainty(self):
        self.assertIsNone(cluster_interval([100]*4,[110]*4,[105]*4,['a','b','c','d'],repetitions=200)['interval'])
        with self.assertRaises(ValueError): cluster_interval([0]*6,[110]*6,[105]*6,list('abcdef'))

    def test_screen_rejects_a_threshold_tradeoff_and_never_authorizes_web(self):
        pooled={mode:{'control':{'mae_manwon':100.,'within_10_percent_rate':.8},
                       'bus':{'mae_manwon':90.,'within_10_percent_rate':.81}} for mode in MODES}
        intervals={mode:{'bus':{'interval':{'mae_improvement_manwon_95':[1.,20.]}}} for mode in MODES}
        folds=[{'scores':copy.deepcopy(pooled)} for _ in range(3)]
        result=screen_candidate(pooled,intervals,folds,'bus',self.protocol()['screen'])
        self.assertTrue(result['retrospective_screen_passed']); self.assertFalse(result['web_activation_approved'])
        pooled['monthly_mature']['bus']['within_10_percent_rate']=.79
        self.assertFalse(screen_candidate(pooled,intervals,folds,'bus',self.protocol()['screen'])['retrospective_screen_passed'])

    def test_three_fold_fit_reload_and_pooled_summary_on_synthetic_data(self):
        rows=[]
        for i,day in enumerate(pd.date_range('2024-01-01','2026-06-01',freq='MS')):
            for j in range(6):
                row=trade(day,i*6+j+1,apt='43113-'+str(j+1),unit=100+j*15+i)
                row['source_month']=day.strftime('%Y%m'); rows.append(row)
        data=pd.DataFrame(rows); model=self.model()
        candidate=SimpleNamespace(plan={'model':model},data=SimpleNamespace(offline_training_inputs=lambda:(data.copy(),data.copy())))
        with tempfile.TemporaryDirectory() as text:
            folder=Path(text)
            source,manifest,metadata=source_files(folder,[location('43113-'+str(i+1)) for i in range(6)])
            index=spatial_index(pd.DataFrame([location('43113-'+str(i+1)) for i in range(6)]))
            plan={'protocol':self.protocol(),'current_model_sha256':'synthetic','spatial_csv':str(source),
                  'source_manifest':str(manifest),'original_forecasts_sha256':'synthetic-seal','study_id':'synthetic'}
            (folder/'plan.json').write_text('{}')
            with patch('validate_spatial_models.verify_plan',return_value=plan), \
                 patch('validate_spatial_models.load_spatial',return_value=(index,metadata)), \
                 patch('validate_spatial_models.load_candidate',return_value=(candidate,{})), \
                 patch('validate_spatial_models.verify_forecasts',return_value=(None,{'forecasts_sha256':'synthetic-seal'},[{},{}])):
                results=[run_fold(folder,i) for i in range(3)]
                self.assertTrue(all(r['common_target_rows']==12 for r in results))
                combined=summarize(folder)
                self.assertEqual(combined['pooled']['contract_lag']['control']['rows'],36)
                self.assertEqual(combined['existing_forward_forecasts_preserved'],2)
                self.assertFalse(combined['web_activation_approved'])
                self.assertTrue((folder/'COMMITTED.json').is_file())
                with self.assertRaises(FileExistsError): run_fold(folder,0)


if __name__ == '__main__':
    unittest.main()
