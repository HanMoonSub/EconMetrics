"""Explicit offline September simulation, separate from guarded live inference."""
from contextlib import asynccontextmanager
import json
import logging
import math
from pathlib import Path
import sys
from threading import RLock

import numpy as np
import pandas as pd
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import Field

from backend.main import PredictionInput

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'model_training'))
from frozen_candidate import predict_prepared
from past_trade_features import HistoryConfig, PastTradeIndex
from peer_trade_features import PeerTradeIndex
from backend.model_runtime import load_candidate

POLICY = ROOT / 'backend/research_demo_policy_20261104.json'
LOGGER = logging.getLogger(__name__)


class DemoInput(PredictionInput):
    region_code: str = Field(pattern=r'^43113$')
    apartment_id: str = Field(pattern=r'^43113-\d+$', max_length=40)


class DemoUnavailable(ValueError):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)


class SeptemberDemo:
    def __init__(self, candidate, policy):
        self.candidate, self.policy = candidate, policy
        training, history = candidate.data.offline_training_inputs()
        if (not training.equals(history) or not training.contract_date.lt('2026-09-01').all()
                or policy['basis_date'] != '2026-09-30' or policy['mode'] != 'retrospective_demo'
                or policy['reference_start_inclusive'] != '2025-09-30'
                or policy['reference_end_exclusive'] != '2026-08-31'
                or policy['minimum_own_rows'] != 3 or policy['price_unit'] != '만원'
                or policy['live_price'] is not False or policy['final_evaluation_complete'] is not False
                or policy['historical_publication_times_proven'] is not False
                or policy['old_live_scope_and_October_protocol_changed'] is not False):
            raise ValueError('Invalid offline demo scope')
        self.reference = history.loc[history.contract_date.ge(policy['reference_start_inclusive'])
            & history.contract_date.lt(policy['reference_end_exclusive'])].copy()
        config = HistoryConfig(**candidate.plan['model']['history_features'])
        self.own = PastTradeIndex(self.reference, config)
        self.peer = PeerTradeIndex(self.reference, config, candidate.plan['model']['peer_features'])
        self.lock = RLock()

    def status(self):
        return {'available': True, 'demo_version': self.policy['demo_version'],
            'model_version': self.policy['artifact_version'], 'mode': 'retrospective_demo',
            'basis_date': self.policy['basis_date'], 'price_unit': '만원',
            'feature_bounds': self.candidate.data.review.policy['scope']['feature_bounds'],
            'live_price': False, 'final_evaluation_complete': False}

    def predict(self, values):
        scope = self.candidate.data.review.policy['scope']
        item = self.candidate.data.review.items.get(values.apartment_id)
        if (item is None or item['selection_status'] != 'selectable'
                or values.apartment_id in scope['known_conflict_ids']):
            raise DemoUnavailable('identity_review_required', '단지 정보를 확인할 수 없습니다. 다른 단지를 선택하세요.')
        if values.built_year != item['built_year']:
            raise DemoUnavailable('reported_year_mismatch', '건축연도를 선택한 단지의 연도와 맞춰주세요.')
        for name, bounds in scope['feature_bounds'].items():
            if not bounds['min'] <= getattr(values, name) <= bounds['max']:
                raise DemoUnavailable('outside_supported_range', '입력값이 지원 범위를 벗어났습니다.')
        own = self.reference.loc[self.reference.aptSeq.eq(values.apartment_id)]
        if len(own) < 3:
            raise DemoUnavailable('insufficient_own_history', '이 단지는 비교할 거래 기록이 부족합니다.')
        codes = set(own.public_road_code) - {''}
        road = next(iter(codes)) if len(codes) == 1 else ''
        query = pd.DataFrame([{'source_csv_row': 'september-web-demo-request',
            'contract_date': pd.Timestamp(self.policy['basis_date']), 'aptSeq': values.apartment_id,
            'sggCd': values.region_code, 'dong_code': item['dong_code'], 'public_road_code': road,
            **{key: getattr(values, key) for key in ('area', 'floor', 'built_year')}}])
        with self.lock:
            features = pd.concat([query, self.own.transform(query), self.peer.transform(query)], axis=1)
            if int(features.loc[0, 'hist_complex_count']) != len(own):
                raise ValueError('Demo history count disagrees with feature calculation')
            price = float(predict_prepared(self.candidate.bundle, features)[0])
        if not math.isfinite(price) or price <= 0: raise ValueError('Invalid demo output')
        return {'predicted_price': price, 'price_unit': '만원', 'apartment_id': values.apartment_id,
            'basis_date': self.policy['basis_date'], 'mode': 'retrospective_demo',
            'model_version': self.policy['artifact_version'], 'demo_version': self.policy['demo_version'],
            'reference_rows': len(own), 'live_price': False, 'final_evaluation_complete': False}


def load_demo():
    policy = json.loads(POLICY.read_text())
    report = json.loads((ROOT / 'reports/reviewed_candidate_20261103/training_validation.json').read_text())
    if (policy['demo_version'] != 'september-web-demo-20261104-v1'
            or policy['candidate_bundle_sha256'] != report['bundle_sha256']
            or policy['artifact_version'] != report['artifact_version']
            or policy['input_version'] != report['consumer_binding']['input_version']
            or policy['training_manifest_sha256'] != report['consumer_binding']['manifest_sha256']):
        raise ValueError('Demo must use the pinned reviewed model and inputs')
    candidate, _ = load_candidate(policy['candidate_bundle_sha256'], ROOT)
    return SeptemberDemo(candidate, policy)


def register_demo(application, loader=load_demo):
    original = application.router.lifespan_context
    application.state.september_demo = None

    @asynccontextmanager
    async def lifespan(app):
        async with original(app):
            try:
                app.state.september_demo = loader()
            except Exception as error:
                LOGGER.error('September demo initialization failed (%s)', type(error).__name__)
                app.state.september_demo = None
            try: yield
            finally: app.state.september_demo = None

    application.router.lifespan_context = lifespan

    @application.get('/demo/status')
    def demo_status():
        demo = application.state.september_demo
        if demo is None:
            return JSONResponse(status_code=503, content={'available': False,
                'mode': 'retrospective_demo', 'basis_date': '2026-09-30', 'live_price': False})
        return demo.status()

    @application.post('/demo/predict')
    def demo_predict(values: DemoInput):
        demo = application.state.september_demo
        if demo is None:
            raise HTTPException(503, detail={'code': 'demo_unavailable', 'message': '시연 모델을 불러오지 못했습니다.'})
        try: return demo.predict(values)
        except DemoUnavailable as error:
            raise HTTPException(409, detail={'code': error.code, 'message': error.message}) from None
        except Exception as error:
            application.state.september_demo = None
            LOGGER.error('September demo prediction failed (%s)', type(error).__name__)
            raise HTTPException(503, detail={'code': 'demo_unavailable', 'message': '가격을 계산하지 못했습니다. 서버 상태를 확인해주세요.'}) from None
