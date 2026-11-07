"""Serve the explicitly selected school/bus model in the local web trial.

The sealed research artifact and earlier forecast ledgers remain immutable.
Restricted measurements and weights are loaded locally, never served as files.
"""
from contextlib import asynccontextmanager
import json
import logging
import math
import os
from pathlib import Path
from typing import Literal

import joblib
import pandas as pd
from fastapi import HTTPException, Path as PathParameter, Query
from pydantic import Field

from backend.main import PredictionInput
from backend.research_demo import DemoUnavailable
from backend.trial import (ROOT, TrialContext, TrialEstimator, TrialInput, Bounds,
    ApartmentPage, ApartmentItem, ApartmentAreas, ApartmentConfigurations,
    ERRORS, ErrorEnvelope, load_trial)
from compare_spatial_models import (JOIN, SPATIAL_FEATURES, STUDY, attach_spatial,
    common_support, predict_variants, spatial_index)
from segmented_trade_models import WARM_NUMERIC
from versioned_model_data import sha256

VERSION = 'spatial-trial-web-20261106-v1'
MODEL = 'school-bus-residual-20261106-v1'
FORMAT = 'spatial-local-web-bundle-v1'
POLICY = ROOT / 'backend/spatial_trial_policy_20261106.json'
REPOSITORY_BUNDLE = ROOT / 'runtime/models/spatial/model.joblib'
DEFAULT_BUNDLE = (REPOSITORY_BUNDLE if REPOSITORY_BUNDLE.exists() else
    Path.home() / '.local/share/EconMetrics/private/spatial-20261106/web-v1/model.joblib')
LOGGER = logging.getLogger(__name__)


class SpatialContext(TrialContext):
    service_version: Literal['spatial-trial-web-20261106-v1'] = VERSION
    model_version: Literal['school-bus-residual-20261106-v1'] = MODEL
    accessibility_features_applied: Literal[True] = True
    accessibility_feature_count: Literal[12] = 12
    facility_snapshot_date: Literal['2026-11-06'] = '2026-11-06'
    distance_measure: Literal['straight_line'] = 'straight_line'


class SpatialStatus(SpatialContext):
    available: Literal[True] = True
    region_code: Literal['43113'] = '43113'
    minimum_reference_rows: Literal[3] = 3
    feature_bounds: Bounds


class SpatialPrediction(SpatialContext):
    apartment_id: str
    inputs: PredictionInput
    predicted_price: float = Field(gt=0, allow_inf_nan=False)
    reference_rows: int = Field(ge=3)


def validate_bundle(bundle, base, policy):
    if (policy['service_version'] != VERSION or policy['model_version'] != MODEL
            or policy['variant'] != 'school_bus' or policy['local_web_trial_authorized'] is not True
            or policy['external_artifact_upload_allowed'] is not False
            or policy['facility_snapshot_date'] != '2026-11-06'
            or policy['automatic_adoption_threshold_met'] is not False
            or policy['future_validation_complete'] is not False
            or bundle['format'] != FORMAT or bundle['model_version'] != MODEL
            or bundle['source_study_id'] != STUDY
            or bundle['source_model_sha256'] != policy['source_model_sha256']
            or bundle['source_spatial_sha256'] != policy['source_spatial_sha256']
            or bundle['facility_snapshot_date'] != policy['facility_snapshot_date']
            or bundle['local_web_trial_authorized'] is not True
            or bundle['protocol'] != base.candidate.plan['model']
            or bundle['model']['numeric'] != WARM_NUMERIC + list(SPATIAL_FEATURES)
            or list(bundle['model']['model'].feature_names_in_) != WARM_NUMERIC + list(SPATIAL_FEATURES) + ['dong_code']):
        raise ValueError('Unexpected spatial web binding')
    rows = bundle['spatial_index']
    if list(rows) != JOIN + list(SPATIAL_FEATURES):
        raise ValueError('Unexpected private spatial schema')
    checked = spatial_index(rows)
    if len(checked) != len(rows) or len(checked) != policy['mapped_apartment_years']:
        raise ValueError('Spatial web mapping is ambiguous or incomplete')
    return checked


class SpatialTrialEstimator(TrialEstimator):
    def __init__(self, base, bundle, policy):
        index = validate_bundle(bundle, base, policy)
        # Reuse the exact selected references, support rules and observed options.
        self.__dict__.update(base.__dict__)
        self.spatial = index
        self.spatial_model = {'school_bus': bundle['model']}

    def context(self):
        context = super().context()
        if context['as_of_date'] < '2026-11-06':
            raise DemoUnavailable('data_not_available', '현재 날짜에 사용할 수 있는 접근성 자료가 없습니다.')
        return SpatialContext(**{**context, 'service_version': VERSION, 'model_version': MODEL}).model_dump()

    def status(self):
        return SpatialStatus(**self.context(), feature_bounds=self.bounds).model_dump()

    def spatial_selection(self, identifier, year):
        matched = self.spatial.loc[self.spatial.sggCd.eq('43113')
            & self.spatial.aptSeq.eq(identifier) & self.spatial.built_year.eq(year)]
        if len(matched) != 1:
            raise DemoUnavailable('spatial_features_unavailable',
                '이 단지의 학교·버스 접근성 자료가 확인되지 않아 예측할 수 없습니다. 다른 단지를 선택해주세요.')

    def configurations(self, identifier):
        result = super().configurations(identifier)
        item = self.selection(identifier)
        self.spatial_selection(identifier, item['built_year'])
        return result

    def areas(self, identifier):
        result = super().areas(identifier)
        item = self.selection(identifier)
        self.spatial_selection(identifier, item['built_year'])
        return result

    def predict(self, values):
        context = self.context()
        item = self.selection(values.apartment_id)
        if item['built_year'] != values.built_year:
            raise DemoUnavailable('reported_year_mismatch', '건축연도를 선택한 단지의 연도와 맞춰주세요.')
        if any(not bounds['min'] <= getattr(values, key) <= bounds['max'] for key, bounds in self.bounds.items()):
            raise DemoUnavailable('outside_supported_range', '입력값이 지원 범위를 벗어났습니다.')
        self.spatial_selection(values.apartment_id, values.built_year)
        own = self.own_reference(values.apartment_id, context)
        if not any(option.area == values.area and values.floor in option.floors
                for option in self.area_configurations(own, item)):
            raise DemoUnavailable('unobserved_configuration', '거래 자료에서 확인된 전용면적과 층수를 선택해주세요.')
        if len(own) < 3:
            raise DemoUnavailable('insufficient_own_history', '이 단지는 비교할 거래 기록이 부족합니다.')
        codes = set(own.public_road_code) - {''}
        query = pd.DataFrame([{'source_csv_row': 'spatial-web-request', 'contract_date': pd.Timestamp(context['as_of_date']),
            'aptSeq': values.apartment_id, 'sggCd': values.region_code, 'dong_code': item['dong_code'],
            'public_road_code': next(iter(codes)) if len(codes) == 1 else '',
            **{k: getattr(values, k) for k in ('area', 'floor', 'built_year')}}])
        with self.lock:
            features = pd.concat([query, self.own.transform(query), self.peer.transform(query)], axis=1)
            features = attach_spatial(features, self.spatial)
            if int(features.loc[0, 'hist_complex_count']) != len(own):
                raise ValueError('Reference count differs')
            if not common_support(features).all():
                raise DemoUnavailable('spatial_features_unavailable', '학교·버스 접근성 자료가 확인되지 않아 예측할 수 없습니다.')
            price = float(predict_variants(self.spatial_model, features)['school_bus'][0])
        if not math.isfinite(price) or price <= 0:
            raise ValueError('Invalid spatial trial output')
        if self.context() != context:
            raise DemoUnavailable('date_changed', '조회일이 변경됐습니다. 새로고침 후 다시 조회하세요.')
        return SpatialPrediction(**context, apartment_id=values.apartment_id,
            inputs=PredictionInput(**{k: getattr(values, k) for k in ('area', 'floor', 'built_year')}),
            predicted_price=price, reference_rows=len(own)).model_dump()


def load_spatial_trial(bundle_path=None, policy_path=POLICY):
    policy = json.loads(Path(policy_path).read_text())
    path = Path(bundle_path or os.environ.get('ECONMETRICS_SPATIAL_BUNDLE') or DEFAULT_BUNDLE)
    # Check the committed binding before deserializing any trusted local weights.
    if sha256(path) != policy['bundle_sha256']:
        raise ValueError('Spatial web artifact digest mismatch')
    bundle = joblib.load(path)
    return SpatialTrialEstimator(load_trial(), bundle, policy)


def register_spatial_trial(application, loader=load_spatial_trial):
    original = application.router.lifespan_context
    application.state.trial_estimator = None

    @asynccontextmanager
    async def lifespan(app):
        async with original(app):
            try:
                app.state.trial_estimator = loader()
            except Exception as error:
                LOGGER.error('Spatial trial initialization failed (%s)', type(error).__name__)
            try:
                yield
            finally:
                app.state.trial_estimator = None
    application.router.lifespan_context = lifespan

    def guard(call):
        estimator = application.state.trial_estimator
        if estimator is None:
            raise HTTPException(503, detail={'code': 'trial_unavailable', 'message': '예측 모델을 불러오지 못했습니다. 잠시 후 다시 시도해주세요.'})
        try:
            return call(estimator)
        except DemoUnavailable as error:
            raise HTTPException(503 if error.code == 'data_not_available' else 409,
                detail={'code': error.code, 'message': error.message}) from None
        except HTTPException:
            raise
        except Exception as error:
            application.state.trial_estimator = None
            LOGGER.error('Spatial trial calculation failed (%s)', type(error).__name__)
            raise HTTPException(503, detail={'code': 'trial_unavailable', 'message': '계산하지 못했습니다. 서버 상태를 확인해주세요.'}) from None

    @application.get('/api/v1/model', response_model=SpatialStatus, responses={503: ERRORS[503]}, tags=['시험 서비스'])
    def model_status():
        return guard(lambda estimator: estimator.status())

    @application.post('/api/v1/predictions', response_model=SpatialPrediction, responses=ERRORS, tags=['시험 서비스'])
    def prediction(values: TrialInput):
        return guard(lambda estimator: estimator.predict(values))

    @application.get('/api/v1/apartments/{apartment_id}/configurations', response_model=ApartmentConfigurations,
        responses=ERRORS, tags=['시험 서비스'])
    def configurations(apartment_id: str = PathParameter(pattern=r'^43113-\d+$', max_length=40)):
        return guard(lambda estimator: estimator.configurations(apartment_id))

    @application.get('/api/v1/apartments/{apartment_id}/areas', response_model=ApartmentAreas,
        responses={404: {'model': ErrorEnvelope}, **ERRORS}, tags=['시험 서비스'])
    def areas(apartment_id: str = PathParameter(pattern=r'^43113-\d+$', max_length=40)):
        return guard(lambda estimator: estimator.areas(apartment_id))

    @application.get('/api/v1/apartments', response_model=ApartmentPage, responses={503: ERRORS[503], 422: ERRORS[422]}, tags=['시험 서비스'])
    def apartments(q: str = Query(default='', max_length=80), limit: int = Query(default=20, ge=1, le=100),
                   offset: int = Query(default=0, ge=0)):
        catalog = application.state.apartment_catalog
        if catalog is None:
            raise HTTPException(503, detail={'code': 'catalog_unavailable', 'message': '단지 자료를 확인할 수 없습니다.'})
        result = catalog.search(q, limit, offset)
        return ApartmentPage(items=[ApartmentItem(**item) for item in result['items']],
            total=result['total'], limit=result['limit'], offset=result['offset'])
