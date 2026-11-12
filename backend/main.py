"""Serve the existing model and public historical inventory; never retrain here."""
from contextlib import asynccontextmanager
from datetime import date
import json
import logging
import math
import os
from pathlib import Path
from urllib.parse import urlsplit

import joblib
import numpy as np
import pandas as pd
import sklearn
from fastapi import FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sklearn.ensemble import RandomForestRegressor

from backend.apartment_catalog import ApartmentCatalog, CATALOG_FILE, MANIFEST_FILE, TRADES_FILE
from backend.model_input_contract import PreparedInputReview, today_seoul
from backend.input_review_binding import DEFAULT_BINDING, load_selected_review
from backend.market import register_market

DIRECTORY = Path(__file__).resolve().parent
FEATURES = ['area', 'floor', 'built_year']
REGION_CODE = '43113'
PRICE_UNIT = '만원'
LOGGER = logging.getLogger(__name__)
DEFAULT_ORIGINS = ('http://localhost:5173', 'http://127.0.0.1:5173')


class PredictionInput(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', allow_inf_nan=False)

    area: float = Field(gt=0, le=1000, description='전용면적(㎡)')
    floor: int = Field(ge=1, le=100, description='지상 층수')
    built_year: int = Field(ge=1900, description='건축년도')

    @field_validator('built_year')
    @classmethod
    def reject_future_year(cls, value):
        if value > date.today().year:
            raise ValueError('건축년도는 올해를 넘을 수 없습니다.')
        return value


class PredictionOutput(BaseModel):
    predicted_price: float = Field(gt=0, allow_inf_nan=False, description='예상 매매금액(만원)')


class ModelInputCheck(PredictionInput):
    region_code: str = Field(pattern=r'^\d{5}$')
    apartment_id: str = Field(pattern=r'^43113-\d+$', max_length=40)
    as_of_date: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')

    @field_validator('as_of_date')
    @classmethod
    def reject_future_date(cls, value):
        if date.fromisoformat(value) > today_seoul():
            raise ValueError('미래 조회일은 지원하지 않습니다.')
        return value


class Predictor:
    def __init__(self, model_path, metadata_path):
        self.metadata = json.loads(Path(metadata_path).read_text(encoding='utf-8'))
        expected = {'features': FEATURES, 'target': 'price_manwon', 'region_code': REGION_CODE,
                    'price_unit': PRICE_UNIT, 'model_name': 'RandomForestRegressor',
                    'sklearn_version': sklearn.__version__}
        if any(self.metadata.get(key) != value for key, value in expected.items()):
            raise ValueError('Model metadata is incompatible with this API')
        # Only a trusted local artifact is loaded, once at startup. Request data
        # cannot select a file, upload a model, or cause a download.
        self.model = joblib.load(model_path)
        if not isinstance(self.model, RandomForestRegressor):
            raise ValueError('Unexpected model type')
        if (getattr(self.model, 'n_features_in_', None) != len(FEATURES)
                or list(getattr(self.model, 'feature_names_in_', [])) != FEATURES):
            raise ValueError('Model input schema disagrees with metadata')
        # HTTP workers already handle concurrent requests. A single prediction
        # must not create a second pool using every CPU; fitted trees are unchanged.
        self.model.set_params(n_jobs=1)
        self.predict(PredictionInput(area=84.5, floor=10, built_year=2015))

    def predict(self, values):
        row = pd.DataFrame([{name: getattr(values, name) for name in FEATURES}], columns=FEATURES)
        result = np.asarray(self.model.predict(row))
        if result.shape != (1,):
            raise ValueError('Unexpected prediction shape')
        price = float(result[0])
        if not math.isfinite(price) or price <= 0:
            raise ValueError('Invalid model output')
        return price


def cors_origins(explicit=None):
    if explicit is None:
        configured = os.environ.get('CORS_ALLOWED_ORIGINS')
        explicit = configured.split(',') if configured is not None else DEFAULT_ORIGINS
    result = []
    for value in explicit:
        origin = value.strip().rstrip('/')
        parsed = urlsplit(origin)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.path or parsed.query or parsed.fragment):
            raise ValueError('CORS_ALLOWED_ORIGINS must contain explicit HTTP(S) origins')
        # Accessing .port also validates malformed/out-of-range ports.
        _ = parsed.port
        if origin not in result:
            result.append(origin)
    return result


def unavailable():
    return HTTPException(status_code=503, detail={
        'code': 'model_unavailable', 'message': '예측 모델을 사용할 수 없습니다. 잠시 후 다시 시도해주세요.'})


def create_app(model_path=None, metadata_path=None, allowed_origins=None,
               catalog_path=None, catalog_manifest_path=None, catalog_trades_path=None,
               input_review_dir=None, input_review_binding_path=None):
    # Factory arguments are developer/test configuration, never HTTP parameters.
    model_path = Path(model_path) if model_path is not None else DIRECTORY / 'model.pkl'
    metadata_path = Path(metadata_path) if metadata_path is not None else DIRECTORY / 'metadata.json'

    @asynccontextmanager
    async def lifespan(application):
        application.state.predictor = None
        application.state.apartment_catalog = None
        application.state.input_review = None
        application.state.input_review_binding = None
        try:
            application.state.predictor = Predictor(model_path, metadata_path)
        except Exception as error:
            # Do not expose file paths, model contents, or arbitrary exception text.
            LOGGER.error('Model initialization failed (%s)', type(error).__name__)
        try:
            application.state.apartment_catalog = ApartmentCatalog(
                catalog_path if catalog_path is not None else CATALOG_FILE,
                catalog_manifest_path if catalog_manifest_path is not None else MANIFEST_FILE,
                catalog_trades_path if catalog_trades_path is not None else TRADES_FILE)
        except Exception as error:
            LOGGER.error('Apartment inventory initialization failed (%s)', type(error).__name__)
        try:
            if input_review_dir is not None:
                if input_review_binding_path is not None:
                    raise ValueError('Choose explicit review or pinned binding')
                application.state.input_review = PreparedInputReview(input_review_dir)
            else:
                review, binding = load_selected_review(
                    input_review_binding_path if input_review_binding_path is not None else DEFAULT_BINDING)
                application.state.input_review = review
                application.state.input_review_binding = binding
        except Exception as error:
            LOGGER.error('Prepared input review initialization failed (%s)', type(error).__name__)
        yield
        application.state.predictor = None
        application.state.apartment_catalog = None
        application.state.input_review = None
        application.state.input_review_binding = None

    application = FastAPI(title='EconMetrics prediction API', version='1.0.0', lifespan=lifespan)
    application.state.predictor = None
    application.state.apartment_catalog = None
    application.state.input_review = None
    application.state.input_review_binding = None
    application.add_middleware(CORSMiddleware, allow_origins=cors_origins(allowed_origins),
                               allow_credentials=False, allow_methods=['GET', 'POST'],
                               allow_headers=['Content-Type'])

    @application.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        # FastAPI's default errors include rejected input values. Return only
        # known field names so accidental credentials in extra fields are not echoed.
        fields = sorted({part for item in error.errors() for part in item.get('loc', [])
                         if isinstance(part, str) and part in FEATURES + ['q', 'limit', 'offset', 'as_of_date', 'region_code', 'apartment_id',
                                                     'sort', 'district', 'dong', 'area_band', 'period', 'min_trades', 'months']})
        return JSONResponse(status_code=422, content={'detail': {
            'code': 'invalid_input', 'message': '입력 형식과 범위를 확인해주세요.', 'fields': fields}})

    @application.get('/health')
    def health():
        ready = application.state.predictor is not None
        body = {'status': 'ok' if ready else 'unavailable', 'model_ready': ready,
                'model_name': 'RandomForestRegressor', 'region_code': REGION_CODE,
                'price_unit': PRICE_UNIT, 'features': FEATURES}
        return JSONResponse(status_code=200 if ready else 503, content=body)

    @application.post('/predict', response_model=PredictionOutput)
    def predict(values: PredictionInput):
        predictor = application.state.predictor
        if predictor is None:
            raise unavailable()
        try:
            price = predictor.predict(values)
        except Exception as error:
            application.state.predictor = None
            LOGGER.error('Model prediction failed (%s)', type(error).__name__)
            raise unavailable() from None
        return PredictionOutput(predicted_price=price)

    @application.post('/model-inputs/check')
    def check_model_inputs(values: ModelInputCheck):
        review = application.state.input_review
        if review is None:
            raise HTTPException(status_code=503, detail={
                'code': 'input_review_unavailable', 'message': '모델 입력 자료를 확인할 수 없습니다.'})
        try:
            return review.check(values.model_dump())
        except (ValueError, TypeError, ArithmeticError):
            raise HTTPException(status_code=422, detail={
                'code': 'invalid_input_review', 'message': '단지·조회일·입력 조건을 확인해주세요.'}) from None

    @application.get('/model-inputs/status')
    def model_input_status():
        available = application.state.input_review is not None
        binding = application.state.input_review_binding
        return JSONResponse(status_code=200 if available else 503, content={
            'review_available': available, 'binding': binding,
            'input_checks_required': True, 'candidate_price_available': False,
            'serving_approved': False})

    def inventory():
        result = application.state.apartment_catalog
        if result is None:
            raise HTTPException(status_code=503, detail={
                'code': 'catalog_unavailable', 'message': '단지 자료를 확인할 수 없습니다.'})
        return result

    @application.get('/apartments')
    def apartments(q: str = Query(default='', max_length=80),
                   limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0)):
        return inventory().search(q, limit, offset)

    @application.get('/apartments/{apartment_id}/history-support')
    def apartment_history_support(apartment_id: str, as_of_date: str = Query(pattern=r'^\d{4}-\d{2}-\d{2}$')):
        catalog = inventory()
        try:
            day = date.fromisoformat(as_of_date)
            return catalog.history_support(apartment_id, day)
        except KeyError:
            raise HTTPException(status_code=404, detail={
                'code': 'apartment_not_found', 'message': '등록된 단지를 찾을 수 없습니다.'}) from None
        except PermissionError:
            raise HTTPException(status_code=409, detail={
                'code': 'apartment_review_required', 'message': '단지 식별 정보 확인이 필요합니다.'}) from None
        except ValueError:
            raise HTTPException(status_code=422, detail={
                'code': 'unsupported_reference_date', 'message': '지원하는 과거 조회일을 확인해주세요.'}) from None

    # Trade-median summary, rankings and trends; independent of the prediction model.
    register_market(application, trades_path=catalog_trades_path, catalog_path=catalog_path)
    return application


app = create_app()
