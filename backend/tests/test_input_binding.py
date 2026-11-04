"""Selected-source binding checks, HTTP compatibility and fail-closed startup."""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.input_review_binding as binding
from backend.main import create_app
from backend.model_input_contract import today_seoul

NOW = datetime.fromisoformat('2026-11-04T12:00:00+09:00')


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.dataset = 'a'*32; self.receipt_id = 'b'*32
        self.months = [f'{year}{month:02d}' for year in (2024,2025,2026) for month in range(1,13) if year<2026 or month<=9]
        self.sources = [{'month':m,'snapshot_id':f'{i:032x}','manifest_sha256':'c'*64,
            'available_from_date':'2026-11-04','raw_rows':1} for i,m in enumerate(self.months)]
        self.receipt = {'receipt_id':self.receipt_id,'requested_as_of_date':'2026-11-04',
            'recorded_at':'2026-11-04T09:00:00+09:00','selected':self.sources,
            'model_prediction_performed':False,'first_publication_time_proven':False,'whole_month_version_replacement':True}
        self.prepared = {'dataset_id':self.dataset,'selection':{},'sources':self.sources,
            'usage':'selection_bound_prepared_data','available_from_date':'2026-11-04'}
        self.record = {'dataset_id':self.dataset,'selection':{},'source_months':self.months,'available_from_date':'2026-11-04'}
        self.config = {'binding_id':binding.BINDING_ID,'contract_id':binding.CONTRACT,'dataset_id':self.dataset,
            'dataset_manifest_sha256':'','inventory_sha256':'','selection_receipt_id':self.receipt_id,
            'selection_receipt_sha256':'','selection_as_of_date':'2026-11-04','available_from_date':'2026-11-04',
            'source_months':self.months,'price_available':False}
        self.fixture()
        clock=patch.object(binding,'now_seoul',return_value=NOW); clock.start(); self.addCleanup(clock.stop)
        reviewer=patch.object(binding,'PreparedInputReview',side_effect=lambda *args:SimpleNamespace(record=self.record))
        self.reviewer=reviewer.start(); self.addCleanup(reviewer.stop)

    def write(self,name,value):
        path=self.root/name; path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(value)); return hashlib.sha256(path.read_bytes()).hexdigest()

    def fixture(self):
        self.config['selection_receipt_sha256']=self.write('.work/trade_snapshots/selection_receipts/'+self.receipt_id+'.json',self.receipt)
        selection={'as_of':self.config['selection_as_of_date'],'receipt_id':self.receipt_id,'receipt_sha256':self.config['selection_receipt_sha256']}
        self.prepared['selection']=selection; self.record['selection']=selection
        self.config['dataset_manifest_sha256']=self.write('.work/trade_snapshot_datasets/'+self.dataset+'/manifest.json',self.prepared)
        self.config['inventory_sha256']=self.write('.work/model_input_review/'+self.dataset+'/inventory.json',self.record)
        self.write('.work/trade_snapshot_datasets/'+self.dataset+'/COMMITTED.json',{
            'dataset_id':self.dataset,'manifest_sha256':self.config['dataset_manifest_sha256']})
        self.write('.work/model_input_review/'+self.dataset+'/COMMITTED.json',{'inventory_sha256':self.config['inventory_sha256']})
        self.write('backend/binding.json',self.config)

    def load(self): return binding.load_selected_review(self.root/'backend/binding.json',self.root)

    def test_valid_binding_produces_only_public_status_metadata(self):
        review,status=self.load()
        self.assertEqual(review.record,self.record); self.assertEqual(status['source_month_count'],33)
        self.assertEqual(status['selection_as_of_date'],'2026-11-04')
        self.assertNotIn('sha256',json.dumps(status)); self.assertNotIn('.work/',json.dumps(status))
        self.reviewer.assert_called_once()

    def test_tampered_manifest_inventory_and_receipt_stop_before_source_loading(self):
        paths=['.work/trade_snapshot_datasets/'+self.dataset+'/manifest.json',
            '.work/model_input_review/'+self.dataset+'/inventory.json',
            '.work/trade_snapshots/selection_receipts/'+self.receipt_id+'.json']
        for name in paths:
            path=self.root/name; original=path.read_bytes(); path.write_bytes(original+b' ')
            with self.subTest(name=name),self.assertRaises(ValueError): self.load()
            path.write_bytes(original)
        self.reviewer.assert_not_called()

    def test_no_implicit_hash_adoption_extra_schema_path_escape_or_serving_flag(self):
        for changes in [{'dataset_manifest_sha256':'c'*64},{'dataset_id':'../escape'},
                        {'price_available':True},{'unreviewed_field':'fixture'}]:
            altered={**self.config,**changes};self.write('backend/binding.json',altered)
            with self.subTest(changes=changes),self.assertRaises(ValueError): self.load()
        self.reviewer.assert_not_called()

    def test_missing_or_reserved_months_are_rejected_before_raw_source_verification(self):
        for months in [self.months[:-1],self.months+['202610']]:
            self.write('backend/binding.json',{**self.config,'source_months':months})
            with self.assertRaises(ValueError): self.load()
        self.reviewer.assert_not_called()

    def test_unselected_future_or_wrong_receipt_date_rejected(self):
        for field,value in [('requested_as_of_date','2026-11-03'),('recorded_at','2026-11-03T09:00:00+09:00'),
                            ('recorded_at','2026-11-04T13:00:00+09:00'),('recorded_at','2026-11-04T09:00:00')]:
            old=self.receipt[field];self.receipt[field]=value;self.fixture()
            with self.subTest(field=field,value=value),self.assertRaises(ValueError): self.load()
            self.receipt[field]=old
        self.reviewer.assert_not_called()

    def test_available_date_after_selection_is_rejected(self):
        self.write('backend/binding.json',{**self.config,'available_from_date':'2026-11-05'})
        with self.assertRaises(ValueError):self.load()
        self.reviewer.assert_not_called()

    def test_missing_completion_markers_are_rejected(self):
        path=self.root/'.work/model_input_review'/self.dataset/'COMMITTED.json';path.unlink()
        with self.assertRaises(OSError):self.load()
        self.reviewer.assert_not_called()

    def test_symlinked_source_and_binding_file_are_rejected(self):
        path=self.root/'backend/binding.json';other=self.root/'backend/original.json';path.rename(other);path.symlink_to(other)
        with self.assertRaises(ValueError):self.load()
        self.reviewer.assert_not_called()

    def test_source_month_or_selection_disagreement_is_not_hidden_by_new_digest(self):
        for mutation in ['source_month','selection']:
            saved=deepcopy(self.prepared)
            if mutation=='source_month':self.prepared['sources']=self.sources[:-1]
            else:self.prepared['usage']='preparation_only_unselected'
            self.fixture()
            with self.assertRaises(ValueError):self.load()
            self.prepared=saved
        self.reviewer.assert_not_called()


class BindingHttpTests(unittest.TestCase):
    def test_missing_or_invalid_binding_yields_503_and_preserves_existing_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'binding.json';path.write_text('{}')
            with TestClient(create_app(input_review_binding_path=path)) as client:
                response=client.get('/model-inputs/status')
                self.assertEqual(response.status_code,503)
                self.assertEqual(response.json(),{'review_available':False,'binding':None,
                    'input_checks_required':True,'candidate_price_available':False,'serving_approved':False})
                self.assertNotIn(str(path),response.text)
                self.assertEqual(client.get('/health').status_code,200)
                self.assertEqual(client.post('/predict',json={'area':84.5,'floor':10,'built_year':2015}).status_code,200)

    def test_explicit_test_review_and_binding_cannot_be_silently_mixed(self):
        with TestClient(create_app(input_review_dir=Path('missing-fixture'),input_review_binding_path=Path('fixture'))) as client:
            self.assertEqual(client.get('/model-inputs/status').status_code,503)

    def test_actual_selected_binding_and_response_contract(self):
        root=Path(__file__).resolve().parents[2]
        config=json.loads(binding.DEFAULT_BINDING.read_text())
        if not (root/'.work/model_input_review'/config['dataset_id']/'COMMITTED.json').is_file():
            self.skipTest('Local selected source is required for real integration validation')
        with TestClient(create_app()) as client:
            status=client.get('/model-inputs/status')
            self.assertEqual(status.status_code,200)
            self.assertEqual(status.json()['binding']['dataset_id'],config['dataset_id'])
            self.assertEqual(status.json()['binding']['selection_as_of_date'],'2026-11-04')
            self.assertFalse(status.json()['candidate_price_available'])
            item=client.get('/apartments').json()['items'][0]
            request={'region_code':'43113','apartment_id':item['apartment_id'],'as_of_date':today_seoul().isoformat(),
                'area':84.5,'floor':10,'built_year':item['built_year']}
            result=client.post('/model-inputs/check',json=request)
            self.assertEqual(result.status_code,200)
            value=result.json();self.assertEqual(value['dataset_id'],config['dataset_id'])
            self.assertNotIn('dataset_selection_pending',value['blocking_reasons'])
            self.assertNotIn('snapshot_unavailable_on_requested_date',value['blocking_reasons'])
            self.assertIn('reference_months_missing',value['blocking_reasons'])
            self.assertIsNone(value['own_trade_rows']);self.assertFalse(value['candidate_price_available'])
            self.assertEqual(set(value),{'contract_id','mode','dataset_id','available_from_date','input_checks_passed',
                'blocking_reasons','warnings','missing_reference_months','reference_start_inclusive','reference_end_exclusive',
                'own_trade_rows','minimum_own_rows','candidate_price_available','serving_approved','serving_block_reasons',
                'historical_publication_times_proven'})
            for forbidden in ['price_manwon','predicted_price','.work/','/Users/','inputs_sha256']:
                self.assertNotIn(forbidden,result.text)


if __name__=='__main__':unittest.main()
