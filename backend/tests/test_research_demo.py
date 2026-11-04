"""Offline demo boundaries and HTTP failures; no October data or model fitting."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.research_demo import SeptemberDemo, DemoInput, DemoUnavailable, POLICY, register_demo


class SeptemberDemoTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[2]
        self.policy=json.loads(POLICY.read_text())
        model=json.loads((root/'model_training/reviewed_candidate_plan_20261103.json').read_text())['model']
        self.history=pd.DataFrame([{'source_csv_row':str(i),'contract_date':pd.Timestamp(day),
            'aptSeq':'43113-1','sggCd':'43113','dong_code':'4311310000','public_road_code':'431130000001',
            'area':80.,'floor':10,'built_year':2000,'price_manwon':10000.+i}
            for i,day in enumerate(['2025-09-29','2026-07-01','2026-08-01','2026-08-30','2026-08-31'])])
        self.scope={'known_conflict_ids':['43113-51'],'feature_bounds':{
            'area':{'min':14.98,'max':239.3692},'floor':{'min':1,'max':49},'built_year':{'min':1981,'max':2025}}}
        self.items={'43113-1':{'selection_status':'selectable','built_year':2000,'dong_code':'4311310000'}}
        self.candidate=SimpleNamespace(data=SimpleNamespace(
            offline_training_inputs=lambda:(self.history.copy(),self.history.copy()),
            review=SimpleNamespace(policy={'scope':self.scope},items=self.items)),plan={'model':model},bundle={})
        self.body={'region_code':'43113','apartment_id':'43113-1','area':80.,'floor':10,'built_year':2000}

    def test_exact_past_window_and_price_free_feature_query(self):
        demo=SeptemberDemo(self.candidate,self.policy)
        self.assertEqual(len(demo.reference),3)
        def predict(bundle,frame):
            self.assertNotIn('price_manwon',frame)
            self.assertEqual(frame.iloc[0].contract_date,pd.Timestamp('2026-09-30'))
            self.assertEqual(frame.iloc[0].hist_complex_count,3)
            return np.array([12345.])
        with patch('backend.research_demo.predict_prepared',side_effect=predict): result=demo.predict(DemoInput(**self.body))
        self.assertEqual(result['predicted_price'],12345.)
        self.assertEqual(result['reference_rows'],3)
        self.assertFalse(result['live_price']);self.assertFalse(result['final_evaluation_complete'])

    def test_insufficient_history_never_calls_estimator(self):
        self.history=self.history.iloc[[0,1,2,4]]
        demo=SeptemberDemo(self.candidate,self.policy)
        with patch('backend.research_demo.predict_prepared') as predict:
            with self.assertRaises(DemoUnavailable) as error:demo.predict(DemoInput(**self.body))
        self.assertEqual(error.exception.code,'insufficient_own_history');predict.assert_not_called()

    def test_conflict_year_or_outside_bounds_never_calls_estimator(self):
        demo=SeptemberDemo(self.candidate,self.policy)
        with patch('backend.research_demo.predict_prepared') as predict:
            for changed in [{'apartment_id':'43113-51'},{'built_year':2001},{'area':500.}]:
                with self.assertRaises(DemoUnavailable):demo.predict(DemoInput(**{**self.body,**changed}))
        predict.assert_not_called()

    def test_demo_date_or_live_flag_cannot_be_changed(self):
        for changed in [{'basis_date':'2026-11-04'},{'live_price':True},{'reference_end_exclusive':'2026-10-01'}]:
            with self.assertRaises(ValueError):SeptemberDemo(self.candidate,{**self.policy,**changed})

    def test_request_cannot_supply_label_date_or_road(self):
        from pydantic import ValidationError
        for changed in [{'actual_price':1},{'as_of_date':'2026-10-01'},{'public_road_code':'431130000001'}]:
            with self.assertRaises(ValidationError):DemoInput(**{**self.body,**changed})

    def test_http_response_is_explicitly_offline_and_query_errors_have_no_price(self):
        demo=SeptemberDemo(self.candidate,self.policy)
        app=create_app();register_demo(app,loader=lambda:demo)
        with TestClient(app) as client,patch('backend.research_demo.predict_prepared',return_value=np.array([12345.])):
            self.assertEqual(client.get('/demo/status').json()['basis_date'],'2026-09-30')
            result=client.post('/demo/predict',json=self.body)
            self.assertEqual(result.status_code,200);self.assertFalse(result.json()['live_price'])
            bad=client.post('/demo/predict',json={**self.body,'apartment_id':'43113-51'})
            self.assertEqual(bad.status_code,409);self.assertNotIn('predicted_price',bad.json())
            invalid=client.post('/demo/predict',json={**self.body,'actual_price':'private-marker'})
            self.assertEqual(invalid.status_code,422);self.assertNotIn('private-marker',invalid.text)
        self.assertIsNone(app.state.september_demo)

    def test_failed_demo_does_not_fall_back_to_the_old_price(self):
        app=create_app()
        def fail():raise ValueError('private-marker')
        register_demo(app,loader=fail)
        with TestClient(app) as client:
            self.assertEqual(client.get('/demo/status').status_code,503)
            result=client.post('/demo/predict',json=self.body)
            self.assertEqual(result.status_code,503);self.assertNotIn('predicted_price',result.json())
            self.assertNotIn('private-marker',result.text)
            self.assertEqual(client.get('/health').status_code,200)


if __name__=='__main__':unittest.main()
