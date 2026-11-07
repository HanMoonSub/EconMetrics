"""Current-day trial estimates from explicitly capped, selected references.

Separate from September replay, live guards and sealed forward-study records.
No inference request writes an evaluation forecast or accesses future outcomes.
"""
from contextlib import asynccontextmanager
from datetime import timedelta
import json
import logging
import math
from pathlib import Path
import sys
from threading import RLock
from typing import Literal

import pandas as pd
from fastapi import HTTPException, Path as PathParameter, Query
from pydantic import BaseModel, Field

from backend.main import PredictionInput
from backend.model_input_contract import today_seoul
from backend.research_demo import DemoInput, DemoUnavailable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'model_training'))
from frozen_candidate import predict_prepared
from past_trade_features import HistoryConfig, PastTradeIndex
from peer_trade_features import PeerTradeIndex
from prospective_study import PLAN as STUDY_PLAN, selected_reference, verify_plan
from backend.model_runtime import load_candidate
from versioned_model_data import ModelDataBundle, read_csv, sha256

VERSION = 'trial-web-20261104-v1'
MODEL = 'reviewed-split-residual-20261103-input-v1'
POLICY = ROOT / 'backend/trial_policy_20261104.json'
LOGGER = logging.getLogger(__name__)


class TrialInput(DemoInput):
    """선택한 단지와 세 물리 입력. 날짜·가격·모델 경로는 서버가 관리."""


class Bound(BaseModel):
    min: float
    max: float


class Bounds(BaseModel):
    area: Bound
    floor: Bound
    built_year: Bound


class TrialContext(BaseModel):
    service_version: Literal['trial-web-20261104-v1'] = VERSION
    model_version: Literal['reviewed-split-residual-20261103-input-v1'] = MODEL
    mode: Literal['trial_estimate'] = 'trial_estimate'
    as_of_date: str = Field(description='실제 한국 조회일. 요청으로 지정할 수 없음')
    forecast_start_inclusive: str = Field(description='다음 날, YYYY-MM-DD')
    forecast_end_inclusive: str = Field(description='조회일+30일, YYYY-MM-DD')
    data_end_date: Literal['2026-09-30'] = '2026-09-30'
    reference_start_inclusive: str
    reference_end_exclusive: Literal['2026-10-01'] = '2026-10-01'
    price_unit: Literal['만원'] = '만원'
    live_price: Literal[False] = False
    final_evaluation_complete: Literal[False] = False


class TrialStatus(TrialContext):
    available: Literal[True] = True
    region_code: Literal['43113'] = '43113'
    minimum_reference_rows: Literal[3] = 3
    feature_bounds: Bounds


class TrialPrediction(TrialContext):
    apartment_id: str
    inputs: PredictionInput
    predicted_price: float = Field(gt=0, allow_inf_nan=False, description='만원 단위의 반올림 전 금액')
    reference_rows: int = Field(ge=3)


class ApartmentItem(BaseModel):
    apartment_id: str
    name: str
    display_name: str
    dong_name: str
    built_year: int
    identity_review_status: str


class ApartmentPage(BaseModel):
    region_code: Literal['43113'] = '43113'
    catalog_version: Literal['20261102-reviewed'] = '20261102-reviewed'
    items: list[ApartmentItem]
    total: int
    limit: int
    offset: int


class ApartmentAreas(BaseModel):
    apartment_id: str
    region_code: Literal['43113'] = '43113'
    areas: list[float] = Field(description='검토된 과거 거래에서 관측한 전용면적(㎡), 중복 제거·오름차순')
    source: Literal['reviewed_trade_observations'] = 'reviewed_trade_observations'
    source_start_inclusive: Literal['2024-01-01'] = '2024-01-01'
    source_end_exclusive: Literal['2026-10-01'] = '2026-10-01'
    complete_type_inventory: Literal[False] = False


class AreaConfiguration(BaseModel):
    area: float = Field(gt=0, allow_inf_nan=False, description='반올림하지 않은 거래 신고 전용면적(㎡)')
    floors: list[int] = Field(description='이 면적과 함께 관측된 지상 층수만 오름차순으로 표시')


class ApartmentConfigurations(BaseModel):
    configuration_version: Literal['observed-configurations-v1'] = 'observed-configurations-v1'
    region_code: Literal['43113'] = '43113'
    apartment_id: str
    built_year: int
    as_of_date: str
    source: Literal['selected_reference_trades'] = 'selected_reference_trades'
    complete_inventory: Literal[False] = False
    reference_start_inclusive: str
    reference_end_exclusive: Literal['2026-10-01'] = '2026-10-01'
    areas: list[AreaConfiguration]


class ErrorDetail(BaseModel):
    code: str
    message: str
    fields: list[str] | None = None


class ErrorEnvelope(BaseModel):
    detail: ErrorDetail


ERRORS = {code: {'model': ErrorEnvelope, 'description': description} for code, description in {
    409: '단지·신고 연도·지원 범위·과거 이력 조건 미충족',
    422: '잘못된 JSON·형식·추가 필드', 503: '모델·자료 로딩 실패 또는 날짜 가용 조건 미충족'}.items()}


class TrialEstimator:
    def __init__(self, candidate, reference, policy, area_reference=None):
        if (policy['service_version'] != VERSION or policy['model_version'] != MODEL
                or policy['mode'] != 'trial_estimate' or policy['valid_from'] != '2026-11-04'
                or policy['reference_cap_exclusive'] != '2026-10-01'
                or policy['minimum_own_rows'] != 3 or policy['horizon_days'] != 30
                or policy['live_price'] is not False or policy['final_evaluation_complete'] is not False
                or reference.empty or not reference.contract_date.lt('2026-10-01').all()
                or reference.contract_date.lt('2025-11-04').any()):
            raise ValueError('Unexpected trial scope')
        self.candidate, self.reference, self.policy = candidate, reference.copy(), policy
        self.bounds = candidate.data.review.policy['scope']['feature_bounds']
        config = HistoryConfig(**candidate.plan['model']['history_features'])
        self.own = PastTradeIndex(self.reference, config)
        self.peer = PeerTradeIndex(self.reference, config, candidate.plan['model']['peer_features'])
        self.lock = RLock()

        # Inventory can use older reviewed observations; pricing references keep
        # their existing one-year window. Never infer types from other IDs.
        observed = reference if area_reference is None else area_reference
        if (not observed.contract_date.ge('2024-01-01').all()
                or not observed.contract_date.lt('2026-10-01').all()
                or not observed.area.map(lambda v: math.isfinite(float(v)) and float(v) > 0).all()):
            raise ValueError('Invalid observed area inventory')
        lower, upper = self.bounds['area']['min'], self.bounds['area']['max']
        self.area_options = {identifier: sorted({float(value) for value in group.area if lower <= float(value) <= upper})
            for identifier, group in observed.groupby('aptSeq')}

    def areas(self, identifier):
        self.context()
        item = self.candidate.data.review.items.get(identifier)
        if item is None:
            raise HTTPException(404, detail={'code': 'apartment_not_found', 'message': '등록된 단지를 찾을 수 없습니다.'})
        if (item['selection_status'] != 'selectable'
                or identifier in self.candidate.data.review.policy['scope']['known_conflict_ids']):
            raise DemoUnavailable('identity_review_required', '단지 정보를 확인할 수 없습니다. 다른 단지를 선택하세요.')
        return ApartmentAreas(apartment_id=identifier, areas=self.area_options.get(identifier, [])).model_dump()

    def context(self):
        day = today_seoul()
        if day.isoformat() < self.policy['valid_from']:
            raise DemoUnavailable('data_not_available', '현재 날짜에 사용할 수 있는 예측 자료가 없습니다.')
        return TrialContext(as_of_date=day.isoformat(),
            forecast_start_inclusive=(day + timedelta(days=1)).isoformat(),
            forecast_end_inclusive=(day + timedelta(days=30)).isoformat(),
            reference_start_inclusive=(day - timedelta(days=365)).isoformat()).model_dump()

    def status(self):
        return TrialStatus(**self.context(), feature_bounds=self.bounds).model_dump()

    def selection(self, identifier):
        scope = self.candidate.data.review.policy['scope']
        item = self.candidate.data.review.items.get(identifier)
        if (item is None or item['selection_status'] != 'selectable'
                or identifier in scope['known_conflict_ids']):
            raise DemoUnavailable('identity_review_required', '단지 정보를 확인할 수 없습니다. 다른 단지를 선택하세요.')
        return item

    def own_reference(self, identifier, context):
        return self.reference.loc[self.reference.aptSeq.eq(identifier)
            & self.reference.contract_date.ge(context['reference_start_inclusive'])
            & self.reference.contract_date.lt(context['reference_end_exclusive'])]

    def area_configurations(self, own, item):
        # Observations prove only these public attribute combinations, not an
        # exhaustive building/unit inventory. Never fill gaps or round areas.
        rows = own.loc[own.built_year.eq(item['built_year'])
            & own.area.between(self.bounds['area']['min'], self.bounds['area']['max'])
            & own.floor.between(self.bounds['floor']['min'], self.bounds['floor']['max'])
            & own.floor.mod(1).eq(0)]
        return [AreaConfiguration(area=float(area), floors=sorted({int(v) for v in group.floor}))
            for area, group in rows.groupby('area', sort=True)]

    def configurations(self, identifier):
        context = self.context()
        item = self.selection(identifier)
        return ApartmentConfigurations(apartment_id=identifier, built_year=item['built_year'],
            as_of_date=context['as_of_date'], reference_start_inclusive=context['reference_start_inclusive'],
            areas=self.area_configurations(self.own_reference(identifier, context), item)).model_dump()

    def predict(self, values):
        context = self.context()
        item = self.selection(values.apartment_id)
        if item['built_year'] != values.built_year:
            raise DemoUnavailable('reported_year_mismatch', '건축연도를 선택한 단지의 연도와 맞춰주세요.')
        if any(not bounds['min'] <= getattr(values, key) <= bounds['max'] for key, bounds in self.bounds.items()):
            raise DemoUnavailable('outside_supported_range', '입력값이 지원 범위를 벗어났습니다.')
        own = self.own_reference(values.apartment_id, context)
        if not any(option.area == values.area and values.floor in option.floors
                for option in self.area_configurations(own, item)):
            raise DemoUnavailable('unobserved_configuration', '거래 자료에서 확인된 전용면적과 층수를 선택해주세요.')
        if len(own) < 3:
            raise DemoUnavailable('insufficient_own_history', '이 단지는 비교할 거래 기록이 부족합니다.')
        codes = set(own.public_road_code) - {''}
        query = pd.DataFrame([{'source_csv_row': 'trial-web-request', 'contract_date': pd.Timestamp(context['as_of_date']),
            'aptSeq': values.apartment_id, 'sggCd': values.region_code, 'dong_code': item['dong_code'],
            'public_road_code': next(iter(codes)) if len(codes) == 1 else '',
            **{k: getattr(values, k) for k in ('area', 'floor', 'built_year')}}])
        with self.lock:
            features = pd.concat([query, self.own.transform(query), self.peer.transform(query)], axis=1)
            if int(features.loc[0, 'hist_complex_count']) != len(own): raise ValueError('Reference count differs')
            price = float(predict_prepared(self.candidate.bundle, features)[0])
        if not math.isfinite(price) or price <= 0: raise ValueError('Invalid trial output')
        # Do not return a prior day's result after crossing midnight.
        if self.context() != context: raise DemoUnavailable('date_changed', '조회일이 변경됐습니다. 새로고침 후 다시 조회하세요.')
        return TrialPrediction(**context, apartment_id=values.apartment_id,
            inputs=PredictionInput(**{k: getattr(values, k) for k in ('area', 'floor', 'built_year')}),
            predicted_price=price, reference_rows=len(own)).model_dump()


def load_trial():
    policy = json.loads(POLICY.read_text())
    report = json.loads((ROOT / 'reports/reviewed_candidate_20261103/training_validation.json').read_text())
    if (policy['model_sha256'] != report['bundle_sha256'] or policy['model_version'] != report['artifact_version']
            or policy['source_study_plan_sha256'] != sha256(ROOT / STUDY_PLAN)):
        raise ValueError('Trial must use the reviewed weights and selected references')
    p = verify_plan(ROOT)
    reference, _, _ = selected_reference(ROOT, p)
    candidate, _ = load_candidate(policy['model_sha256'], ROOT)
    area_path = candidate.data.folder / 'reference.csv'
    if sha256(area_path) != candidate.plan['data_files_sha256']['reference.csv']:
        raise ValueError('Observed area source differs from reviewed inputs')
    observed = ModelDataBundle.frame(read_csv(area_path))
    return TrialEstimator(candidate, reference, policy, area_reference=observed)


def register_trial(application, loader=load_trial):
    original = application.router.lifespan_context
    application.state.trial_estimator = None

    @asynccontextmanager
    async def lifespan(app):
        async with original(app):
            try: app.state.trial_estimator = loader()
            except Exception as error:
                LOGGER.error('Trial initialization failed (%s)', type(error).__name__)
            try: yield
            finally: app.state.trial_estimator = None

    application.router.lifespan_context = lifespan

    def estimator():
        result = application.state.trial_estimator
        if result is None:
            raise HTTPException(503, detail={'code': 'trial_unavailable', 'message': '예측 모델을 불러오지 못했습니다. 잠시 후 다시 시도해주세요.'})
        return result

    def guard(call):
        try: return call()
        except DemoUnavailable as error:
            raise HTTPException(503 if error.code == 'data_not_available' else 409,
                detail={'code': error.code, 'message': error.message}) from None
        except HTTPException: raise
        except Exception as error:
            application.state.trial_estimator = None
            LOGGER.error('Trial calculation failed (%s)', type(error).__name__)
            raise HTTPException(503, detail={'code': 'trial_unavailable', 'message': '계산하지 못했습니다. 서버 상태를 확인해주세요.'}) from None

    @application.get('/api/v1/model', response_model=TrialStatus, responses={503: ERRORS[503]}, tags=['시험 서비스'])
    def trial_model():
        return guard(lambda: estimator().status())

    @application.post('/api/v1/predictions', response_model=TrialPrediction, responses=ERRORS, tags=['시험 서비스'])
    def trial_prediction(values: TrialInput):
        return guard(lambda: estimator().predict(values))

    @application.get('/api/v1/apartments/{apartment_id}/configurations',
        response_model=ApartmentConfigurations, responses=ERRORS, tags=['시험 서비스'])
    def trial_configurations(apartment_id: str = PathParameter(pattern=r'^43113-\d+$', max_length=40)):
        return guard(lambda: estimator().configurations(apartment_id))

    @application.get('/api/v1/apartments', response_model=ApartmentPage, responses={503: ERRORS[503], 422: ERRORS[422]}, tags=['시험 서비스'])
    def trial_apartments(q: str = Query(default='', max_length=80), limit: int = Query(default=20, ge=1, le=100),
                         offset: int = Query(default=0, ge=0)):
        catalog = application.state.apartment_catalog
        if catalog is None:
            raise HTTPException(503, detail={'code': 'catalog_unavailable', 'message': '단지 자료를 확인할 수 없습니다.'})
        result = catalog.search(q, limit, offset)
        return ApartmentPage(items=[ApartmentItem(**item) for item in result['items']],
            total=result['total'], limit=result['limit'], offset=result['offset'])

    @application.get('/api/v1/apartments/{apartment_id}/areas', response_model=ApartmentAreas,
                     responses={404: {'model': ErrorEnvelope}, **ERRORS}, tags=['시험 서비스'])
    def apartment_areas(apartment_id: str):
        return guard(lambda: estimator().areas(apartment_id))
