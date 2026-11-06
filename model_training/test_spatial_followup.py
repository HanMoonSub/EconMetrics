"""Synthetic forward-ledger integrity, early-access and outcome-selection checks."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd

from compare_spatial_models import SPATIAL_FEATURES, fit_variants, spatial_index
from spatial_followup import (FORWARD_MODELS, IMPLEMENTATION, attach_forward_predictions,
                              evaluate_forward, require_mature, score_forward, verify_forward)
from test_segmented_models import prepared_rows
from test_spatial_model_comparison import location
from versioned_model_data import sha256

ROOT=Path(__file__).resolve().parents[1]


def event(i, blocked=False):
    return {'request':{'apartment_id':'43113-'+str(i),'area':80.,'floor':10,'built_year':2000,
                       'past_configuration_rows':2,'as_of_date':'2026-11-06'},
            'blocking_reasons':['synthetic-block'] if blocked else [],'own_reference_rows':3,
            'predictions_manwon':None if blocked else {name:10000. for name in FORWARD_MODELS}}


def raw(i, **changes):
    return {'aptSeq':'43113-'+str(i),'sggCd':'43113','excluUseAr':'80','floor':'10','buildYear':'2000',
            'dealYear':'2026','dealMonth':'11','dealDay':'8','dealAmount':'10,000',
            'cdealType':'','cdealDay':'','identical_raw_row_flag':'0',**changes}


class SpatialFollowupTests(unittest.TestCase):
    def plan(self):
        return {'target_start_inclusive':'2026-11-07','target_end_inclusive':'2026-12-06',
                'outcomes_not_before':'2027-01-31','minimum_matched_requests':100,
                'minimum_distinct_ids':20,'minimum_within_10_rate':.8,'minimum_mae_reduction_vs_each':.05}

    def test_future_access_is_rejected_before_opening_any_outcome_path(self):
        now=datetime(2026,11,6,13,tzinfo=ZoneInfo('Asia/Seoul'))
        with patch('spatial_followup.now_seoul',return_value=now), \
             patch('spatial_followup.verify_forward',return_value=(self.plan(),{},[])), \
             patch('spatial_followup.safe_path') as paths, patch('spatial_followup.verify_dataset') as datasets:
            with self.assertRaises(ValueError): evaluate_forward(Path('/unused'),'f'*32,'unopened')
            paths.assert_not_called(); datasets.assert_not_called()

    def test_maturity_date_cannot_be_shortened(self):
        with patch('spatial_followup.now_seoul',return_value=datetime(2027,1,31,tzinfo=ZoneInfo('Asia/Seoul'))):
            require_mature(self.plan())
            with self.assertRaises(ValueError): require_mature({**self.plan(),'outcomes_not_before':'2026-12-07'})

    def test_matching_keeps_unmatched_ambiguous_cancelled_duplicate_and_blocked_denominators(self):
        events=[event(i,blocked=i==6) for i in range(1,7)]
        rows=[raw(1),raw(3),raw(3,dealAmount='11,000'),raw(4,cdealType='O',cdealDay='2026-11-09'),
              raw(5,identical_raw_row_flag='1'),raw(6)]
        result=score_forward(events,rows,self.plan())
        self.assertEqual(result['registered_requests'],6)
        self.assertEqual(result['status_counts'],{'matched':1,'unmatched':1,'ambiguous':1,'cancelled':1,
                                                'duplicate_review_required':1,'blocked':1})
        self.assertEqual(result['matched_requests'],1)
        self.assertEqual(set(result['same_row_metrics']),set(FORWARD_MODELS))
        self.assertTrue(all(value['rows']==1 for value in result['same_row_metrics'].values()))
        self.assertFalse(result['automatic_adoption'])

    def test_missing_cancellation_attributes_are_not_silently_removed(self):
        row=raw(1,cdealType='O'); del row['floor']
        with self.assertRaises(KeyError): score_forward([event(1)],[row],self.plan())

    def test_spatial_gaps_block_all_prices_without_dropping_registered_requests(self):
        prepared=prepared_rows(40)
        for name in SPATIAL_FEATURES: prepared[name]=1.
        models=fit_variants(prepared,{'n_estimators':2,'min_samples_leaf':5,'random_state':42,'n_jobs':1},30)
        features=prepared.iloc[:2].drop(columns=['price_manwon',*SPATIAL_FEATURES]).copy()
        features['aptSeq']=['43113-1','43113-2']
        reference=pd.DataFrame([{'aptSeq':'43113-1','public_road_code':'431130000001'},
                                {'aptSeq':'43113-2','public_road_code':'431130000001'}])
        events=[event(1),event(2),event(3,True)]
        for e in events[:2]: e['predictions_manwon']={'candidate':10000.,'serving_baseline':9000.,'past_unit_median':9500.}
        items={key:{'dong_code':'synthetic-dong'} for key in ['43113-1','43113-2']}
        index=spatial_index(pd.DataFrame([location()]))
        with patch('spatial_followup.feature_frame',return_value=features):
            result=attach_forward_predictions(reference,events,items,{},models,index,datetime(2026,11,6))
        self.assertEqual(len(result),3)
        self.assertEqual(set(result[0]['predictions_manwon']),set(FORWARD_MODELS))
        self.assertIsNone(result[1]['predictions_manwon'])
        self.assertTrue(result[1]['blocking_reasons'])
        self.assertIsNone(result[2]['predictions_manwon'])

    def test_forward_seal_rejects_price_tampering_before_scoring(self):
        now=datetime(2026,11,6,13,tzinfo=ZoneInfo('Asia/Seoul'))
        with tempfile.TemporaryDirectory() as text:
            folder=Path(text); output=folder/'forward'; output.mkdir()
            root=folder/'repo'; (root/'model_training').mkdir(parents=True)
            (root/IMPLEMENTATION).write_bytes((ROOT/IMPLEMENTATION).read_bytes())
            (folder/'plan.json').write_text('{}')
            plan={**self.plan(),'forecast_date':'2026-11-06','recorded_at':(now-timedelta(seconds=3)).isoformat(),
                  'validation_plan_sha256':sha256(folder/'plan.json'),'implementation_sha256':sha256(root/IMPLEMENTATION),
                  'initial_model_sha256':'synthetic','models':list(FORWARD_MODELS),'snapshot_date':'2026-11-06',
                  **{key:False for key in ['models_retrained','automatic_adoption','live_serving_enabled',
                                          'external_timestamp_attestation','future_targets_opened']}}
            (output/'plan.json').write_text(json.dumps(plan))
            (output/'plan_lock.json').write_text(json.dumps({'plan_sha256':sha256(output/'plan.json'),'recorded_before_forecasts':True}))
            events=[{**event(1),'recorded_at':(now-timedelta(seconds=1)).isoformat()}]
            (output/'forecasts.json').write_text(json.dumps(events))
            seal={'plan_sha256':sha256(output/'plan.json'),'forecasts_sha256':sha256(output/'forecasts.json'),
                  'registered_requests':1,'saved_forecasts':1,'blocked_requests':0,'sealed_at':now.isoformat()}
            (output/'seal.json').write_text(json.dumps(seal))
            (output/'COMMITTED.json').write_text(json.dumps({'seal_sha256':sha256(output/'seal.json')}))
            with patch('spatial_followup.verify_plan',return_value={'initial_model_sha256':'synthetic'}), \
                 patch('spatial_followup.now_seoul',return_value=now):
                self.assertEqual(len(verify_forward(folder,root)[2]),1)
                events[0]['predictions_manwon']['bus']=1.
                (output/'forecasts.json').write_text(json.dumps(events))
                with self.assertRaises(ValueError): verify_forward(folder,root)


if __name__=='__main__': unittest.main()
