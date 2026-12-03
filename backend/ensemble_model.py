"""Serve an all-Cheongju ensemble model to the web (default: location-free public model).

The model is chosen by the committed policy (`model_module`): cheongju-public-20261112-v1 uses only
public MOLIT trades and K-apt facts; cheongju-ensemble-20261111-v1 also uses restricted coordinates
and is kept for local comparison only.

B3 loader: checks the committed policy (plan, bundle and input digests) before deserializing the
weights, rebuilds the same as-of features the evaluation uses, and loads once at startup.
B4 contract: price in 만원 with model version, component prices, comparison prices, reference
window and the reason when no price is returned. It does not replace /api/v1/predictions; the
switch follows the pre-registered 2026-11-23 provisional October decision.
"""
from contextlib import asynccontextmanager
from datetime import datetime
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import sys
from threading import RLock
from typing import Literal, Optional
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd
from fastapi import HTTPException, Path as PathParameter, Query
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'model_training'))
import improvement_experiment_20261109 as ex  # noqa: E402
import cheongju_candidate_20261111 as candidate  # noqa: E402
import cheongju_public_candidate_20261112 as public  # noqa: E402

SERVICE = 'ensemble-web-20261112-v1'
MODEL = candidate.VERSION
POLICY = ROOT / 'backend/public_model_policy_20261112.json'
LONG_HORIZON = ROOT / 'backend/long_horizon_ranges_20261202.json'
LONG_DIRECTION = ROOT / 'backend/long_horizon_direction_20261202.json'


# Public assets shipped with the repository (Git LFS); the owner's private copies are the fallback.
PUBLIC_BUNDLE = ROOT / 'runtime/models/public/model.joblib'
PUBLIC_TRADES = ROOT / 'runtime/data/trades_cheongju.csv'


def _first(*paths):
    return next((p for p in paths if Path(p).exists()), paths[-1])


def _load_restricted():
    ex.DATA = 'cheongju'
    return ex.load()


# model_module -> how to find, verify and load it
SPECS = {
    'cheongju_candidate_20261111': {
        'module': candidate, 'plan': candidate.PLAN, 'bundle': candidate.BUNDLE / 'model.joblib',
        'inputs': lambda: {'trades_cheongju.csv': ex.PRIVATE / 'trades_cheongju.csv',
                           'complex_spatial.csv': ex.PRIVATE / 'complex_spatial.csv',
                           'complex_kapt_new.csv': ex.PRIVATE / 'complex_kapt_new.csv',
                           'runtime_spatial_csv': ROOT / 'runtime/spatial/trades_with_spatial_features.csv'},
        'load': _load_restricted},
    'cheongju_public_candidate_20261112': {
        'module': public, 'plan': public.PLAN, 'bundle': _first(PUBLIC_BUNDLE, public.BUNDLE / 'model.joblib'),
        'inputs': lambda: {'trades_cheongju.csv': _first(PUBLIC_TRADES, public.TRADES),
                           'cheongju_kapt_facts_20261112.csv': public.KAPT},
        'load': lambda: public.load_trades(trades_path=_first(PUBLIC_TRADES, public.TRADES))},
}
CATALOG = ROOT / 'data/processed/cheongju_catalog_20261112.json'
REGIONS = ('43111', '43112', '43113', '43114')
KST = ZoneInfo('Asia/Seoul')
LOGGER = logging.getLogger(__name__)
ID_PATTERN = r'^431(11|12|13|14)-\d+$'


class Unavailable(Exception):
    def __init__(self, code, message, status=409):
        super().__init__(code)
        self.code, self.message, self.status = code, message, status


class EnsembleInput(BaseModel):
    """단지와 전용면적·층. 건축연도·날짜·참조 기간은 서버가 정한다."""
    model_config = ConfigDict(extra='forbid')
    apartment_id: str = Field(pattern=ID_PATTERN, max_length=40)
    area: float = Field(gt=0, le=400, allow_inf_nan=False, description='전용면적(㎡)')
    floor: int = Field(ge=-5, le=120)


class Context(BaseModel):
    service_version: Literal['ensemble-web-20261112-v1'] = SERVICE
    model_version: str
    as_of_date: str = Field(description='실제 한국 조회일')
    reference_end_exclusive: str = Field(description='이 날짜 전 거래만 참조(조회일−30일과 자료 마지막 날 다음 중 이른 날)')
    data_end_date: str
    price_unit: Literal['만원'] = '만원'
    adoption_status: str = Field(description='pending_provisional_evaluation 등 정책 파일의 상태')
    final_evaluation_complete: Literal[False] = False


class Status(Context):
    available: Literal[True] = True
    region_codes: list[str]
    apartments: int
    minimum_reference_rows: Literal[3] = 3


class Comparison(BaseModel):
    baseline_rf: Optional[float] = Field(description='현재 서비스 방식 RF')
    naive_complex_median: Optional[float] = Field(description='단지 365일 ㎡당 중위가 × 면적')


class PriceRange(BaseModel):
    level: Literal['80', '90']
    low: float
    high: float
    september_coverage: float = Field(description='9월 실제 거래가 이 범위에 든 비율(진단)')


class SignalDriver(BaseModel):
    label: str
    detail: str
    effect: float = Field(description='예측 변화율에 대한 기여(비율, +는 상승 쪽)')


class DirectionSignal(BaseModel):
    status: Literal['experimental'] = 'experimental'
    direction: Literal['up', 'down', 'flat']
    change: float = Field(description='오늘 예상가 대비 3년 뒤 예측 변화율(모델 예측의 절반만 반영)')
    base_effect: float = Field(description='26개 지역 평균 3년 흐름 몫')
    drivers: list[SignalDriver]
    information_month: str = Field(description='쓴 통계·거래의 마지막 달')
    flat_mape: float = Field(description='같은 검증의 보합(지금 그대로) 평균 오차율')
    flat_within10: float
    years_better: int
    years: int
    direction_accuracy: float = Field(description='청주 4개 구 방향 정확도(과거 검증)')
    always_up_accuracy: float


class FutureRange(BaseModel):
    horizon_months: Literal[12, 36]
    point: float = Field(gt=0, description='그래프의 점: 범위 중앙값, 또는 3년 뒤는 착공·미분양 모델 예측')
    point_method: Literal['range_median', 'supply_model'] = 'range_median'
    point_mape: float = Field(description='점의 과거 검증 평균 오차율')
    point_within10: float = Field(description='점이 실제 가격 ±10% 안에 든 비율')
    signal: Optional[DirectionSignal] = None
    low: float = Field(gt=0)
    high: float = Field(gt=0)
    backtest_coverage: float = Field(description='2009~2025 과거 시점 검증에서 실제 거래가 범위에 든 비율')
    worst_year_coverage: float = Field(description='검증 연도 중 가장 낮았던 포함률(급등락기)')
    worst_year: int


class RecentTrades(BaseModel):
    median: float = Field(gt=0, description='만원, 최근 6개월 같은 면적(±0.5㎡) 실거래 중앙값')
    count: int = Field(ge=1)
    start: str = Field(description='집계 시작일(자료 마지막 날 기준 6개월)')
    end: str = Field(description='집계 마지막 날 = 자료 마지막 날')
    scope: str = Field(description="'같은 면적·중층' 같은 층대, 그 층대 거래가 없으면 '같은 면적·전체 층'")


def floor_band(floor):
    # Same bands as the predict page (1~5 저층, 6~15 중층, 16+ 고층).
    return '저층' if floor <= 5 else '중층' if floor <= 15 else '고층'


class Prediction(Context):
    apartment_id: str
    region_code: str
    area: float
    floor: int
    built_year: int
    predicted_price: float = Field(gt=0, allow_inf_nan=False, description='만원, 두 구성 모델 가격의 평균')
    calculation_path: Literal['ensemble_mean', 'partial_components']
    components: dict[str, Optional[float]]
    comparison: Comparison
    reference_rows_365d: int = Field(ge=3)
    price_ranges: list[PriceRange] = Field(description='개발 구간 오차 분포로 만든 범위. 보장 구간이 아님')
    recent_trades_summary: Optional[RecentTrades] = Field(
        default=None, description='화면 비교용 최근 실거래 요약. 모델 입력이 아니며 해당 거래가 없으면 null')
    future_ranges: list[FutureRange] = Field(
        default_factory=list, description='1년·3년 뒤 참고 범위(오늘 예상가 × 과거 시세 변동). 예측이나 보장이 아님')


class ApartmentItem(BaseModel):
    apartment_id: str
    region_code: str
    district_name: str
    name: str
    display_name: str
    dong_name: str
    built_year: int
    recent_trades: int = Field(description='조회일 기준 참조 기간(최근 1년) 안의 거래 수')
    prediction_available: bool


class ApartmentPage(BaseModel):
    catalog_version: str
    total: int
    limit: int
    offset: int
    items: list[ApartmentItem]


class AreaOption(BaseModel):
    area: float
    floors: list[int]


class Configurations(BaseModel):
    apartment_id: str
    as_of_date: str
    source: Literal['observed_trades_2024_01_to_data_end'] = 'observed_trades_2024_01_to_data_end'
    complete_inventory: Literal[False] = False
    areas: list[AreaOption]


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def today_kst():
    return pd.Timestamp(datetime.now(KST).date())


def clean(value):
    value = float(value)
    return value if math.isfinite(value) else None


class EnsembleEstimator:
    def __init__(self, bundle, trades, policy, today=today_kst, catalog=None, long_horizon=None, long_direction=None):
        self.spec = SPECS[policy.get('model_module', 'cheongju_candidate_20261111')]['module']
        names = list(self.spec.COMPONENTS) + ['baseline_rf']
        if (bundle.get('version') != self.spec.VERSION or policy['model_version'] != self.spec.VERSION
                or set(bundle['models']) != set(names)
                or {k: tuple(v) for k, v in bundle['components'].items()} != self.spec.COMPONENTS):
            raise ValueError('Unexpected ensemble bundle')
        self.models = bundle['models']
        self.policy = policy
        self.today = today
        self.long_horizon = long_horizon
        self.long_direction = long_direction
        # Stable sort: same-day order must match training (t_last_adj takes the last same-type trade).
        self.pool = trades.sort_values('date', kind='mergesort').reset_index(drop=True)
        self.data_end = pd.Timestamp(policy['data_end_date'])
        if self.pool.date.max() > self.data_end:
            raise ValueError('Trades extend past the bound data end date')
        static = list(dict.fromkeys(ex.SPATIAL + ex.STATIC))
        first = self.pool.drop_duplicates('aptSeq').set_index('aptSeq')
        self.complexes = first[['sggCd', 'umdCd', 'built_year'] + static]
        if self.pool.groupby('aptSeq').built_year.nunique().gt(1).any():
            raise ValueError('Ambiguous built year')
        grouped = self.pool.groupby('aptSeq')
        self.area_range = grouped.area.agg(['min', 'max'])
        self.floor_max = grouped.floor.max()
        self.cache = {}
        self.lock = RLock()
        self.trade_dates = {a: g.date.to_numpy() for a, g in grouped}
        self.trade_rows = {a: g[['date', 'area', 'floor', 'price_manwon']] for a, g in grouped}
        self.observed = {a: g.groupby(g.area.round(2)).floor.agg(lambda v: sorted({int(x) for x in v if x >= 1}))
                         for a, g in grouped}
        if catalog is None:
            catalog = {'catalog_version': 'from-trades', 'items': [
                {'apartment_id': a, 'region_code': str(r.sggCd), 'district_name': str(r.sggCd), 'name': a,
                 'display_name': a, 'dong_name': str(r.umdCd), 'built_year': int(r.built_year)}
                for a, r in self.complexes.iterrows()]}
        self.catalog_version = catalog['catalog_version']
        self.catalog = [i for i in catalog['items'] if i['apartment_id'] in self.complexes.index
                        and int(self.complexes.loc[i['apartment_id'], 'built_year']) == i['built_year']]

    def context(self):
        as_of = self.today()
        end = min(as_of - pd.Timedelta(days=ex.GAP), self.data_end + pd.Timedelta(days=1))
        return Context(model_version=self.spec.VERSION,
                       as_of_date=str(as_of.date()), reference_end_exclusive=str(end.date()),
                       data_end_date=str(self.data_end.date()),
                       adoption_status=self.policy['adoption_status']).model_dump()

    def status(self):
        return Status(**self.context(), region_codes=sorted(self.complexes.sggCd.astype(str).unique()),
                      apartments=len(self.complexes)).model_dump()

    def recent_trades(self, identifier, context):
        dates = self.trade_dates[identifier]
        start = np.datetime64(pd.Timestamp(context['as_of_date']) - pd.Timedelta(days=ex.LOOK))
        end = np.datetime64(pd.Timestamp(context['as_of_date']) - pd.Timedelta(days=ex.GAP))
        return int(((dates >= start) & (dates < end)).sum())

    def search(self, query, limit, offset):
        context = self.context()
        words = query.split()
        found = [i for i in self.catalog if all(
            w in f"{i['district_name']} {i['dong_name']} {i['name']} {i['display_name']}" for w in words)]
        items = []
        for item in found[offset:offset + limit]:
            n = self.recent_trades(item['apartment_id'], context)
            items.append(ApartmentItem(**item, recent_trades=n, prediction_available=n >= 3))
        return ApartmentPage(catalog_version=self.catalog_version, total=len(found), limit=limit, offset=offset,
                             items=items).model_dump()

    def configurations(self, identifier):
        if identifier not in self.complexes.index:
            raise Unavailable('apartment_not_found', '등록된 단지를 찾을 수 없습니다.', 404)
        options = [AreaOption(area=float(a), floors=f) for a, f in self.observed[identifier].items() if f]
        return Configurations(apartment_id=identifier, as_of_date=self.context()['as_of_date'],
                              areas=options).model_dump()

    def warm(self):
        # Build the monthly index for today's cutoff once, outside request handling.
        q = self.query(self.complexes.index[0], float(self.area_range.iloc[0]['min']), 1, self.today())
        with self.lock:
            ex.features(q, self.pool, self.cache)

    def query(self, identifier, area, floor, day):
        item = self.complexes.loc[identifier]
        row = {'aptSeq': identifier, 'sggCd': str(item.sggCd), 'umdCd': str(item.umdCd),
               'area': float(area), 'floor': int(floor), 'built_year': int(item.built_year), 'date': day,
               **{c: item[c] for c in self.complexes.columns if c not in ('sggCd', 'umdCd', 'built_year')}}
        return pd.DataFrame([row])

    def predict(self, values):
        context = self.context()
        identifier = values.apartment_id
        if identifier not in self.complexes.index:
            raise Unavailable('apartment_not_found', '등록된 단지를 찾을 수 없습니다.', 404)
        low, high = self.area_range.loc[identifier]
        if not low - 3 <= values.area <= high + 3:
            raise Unavailable('outside_supported_range', '이 단지에서 거래된 적 있는 전용면적 범위를 벗어났습니다.')
        top = np.nanmax([self.floor_max.loc[identifier], self.complexes.loc[identifier, 'kapt_top_floor']])
        if not 1 <= values.floor <= top:
            raise Unavailable('outside_supported_range', '이 단지의 층수 범위를 벗어났습니다.')
        q = self.query(identifier, values.area, values.floor, pd.Timestamp(context['as_of_date']))
        with self.lock:
            f = ex.features(q, self.pool, self.cache)
        rows = pd.concat([q, f.drop(columns=[c for c in f if c in q])], axis=1)
        for c in ['floor', 'area', 'age', 'dong', 'sgg']:
            rows[c] = f[c]
        rows['rel_floor'] = rows.floor / rows.kapt_top_floor
        if not rows.c_n365.ge(3).iloc[0]:
            raise Unavailable('insufficient_own_history',
                              '최근 1년(조회일 30일 전까지) 이 단지 거래가 3건 미만이라 예측하지 않습니다.')
        out = self.spec.predict(self.models, rows).iloc[0]
        price = clean(out.candidate) if out.in_scope else None
        if price is None or price <= 0:
            raise ValueError('Invalid ensemble output')
        components = {k: clean(out[k]) for k in self.spec.COMPONENTS}
        if self.context() != context:
            raise Unavailable('date_changed', '조회일이 변경됐습니다. 다시 조회하세요.')
        return Prediction(
            **context, apartment_id=identifier, region_code=str(rows.sggCd.iloc[0]),
            area=values.area, floor=values.floor, built_year=int(rows.built_year.iloc[0]),
            predicted_price=price,
            calculation_path='ensemble_mean' if None not in components.values() else 'partial_components',
            components=components,
            comparison=Comparison(baseline_rf=clean(out.baseline_rf),
                                  naive_complex_median=clean(out.naive_complex_median)),
            reference_rows_365d=int(rows.c_n365.iloc[0]),
            price_ranges=self.ranges(price),
            recent_trades_summary=self.recent_summary(identifier, values.area, values.floor),
            future_ranges=self.future_ranges(price, str(rows.sggCd.iloc[0]))).model_dump()

    def future_ranges(self, price, region=None):
        if not self.long_horizon:
            return []
        out = []
        for h in self.long_horizon['horizons']:
            low, high = round(price * math.exp(h['log_low']), 1), round(price * math.exp(h['log_high']), 1)
            item = dict(horizon_months=h['horizon_months'], point=round(price * math.exp(h['log_mid']), 1),
                        point_mape=h['point_backtest']['mape'], point_within10=h['point_backtest']['within10'],
                        low=low, high=high, backtest_coverage=h['backtest']['coverage'],
                        worst_year_coverage=h['backtest']['worst_year_coverage'], worst_year=h['backtest']['worst_year'])
            signal = direction_signal(self.long_direction, region, h['horizon_months'])
            if signal is not None:
                point = round(price * math.exp(signal['log_shift']), 1)
                if low <= point <= high:
                    bt = self.long_direction['backtest']
                    item.update(point=point, point_method='supply_model', point_mape=bt['cheongju_mape'],
                                point_within10=bt['cheongju_within10'], signal=signal['signal'])
            out.append(FutureRange(**item))
        return out

    def recent_summary(self, identifier, area, floor):
        """Median of the last six months of data (same area ±0.5㎡), same floor band first."""
        start = self.data_end + pd.Timedelta(days=1) - pd.DateOffset(months=6)
        rows = self.trade_rows[identifier]
        rows = rows[rows.date.between(start, self.data_end) & rows.area.sub(area).abs().le(0.5)]
        band = floor_band(floor)
        for subset, scope in ((rows[rows.floor.map(floor_band) == band], f'같은 면적·{band}'),
                              (rows, '같은 면적·전체 층')):
            if len(subset):
                return RecentTrades(median=round(float(subset.price_manwon.median()), 1), count=len(subset),
                                    start=str(start.date()), end=str(self.data_end.date()), scope=scope)
        return None

    def ranges(self, price):
        interval = self.policy.get('price_interval')
        if not interval:
            return []
        return [PriceRange(level=level, low=round(price * math.exp(lo), 1), high=round(price * math.exp(hi), 1),
                           september_coverage=interval['september_coverage'][level])
                for level, (lo, hi) in sorted(interval['log_error_quantiles'].items())]


def _pct(v):
    return f'{v * 100:+.1f}%'


def direction_signal(data, region, horizon):
    """Experimental 3-year supply/unsold signal for a district, with plain-language drivers."""
    if not data or horizon != data['horizon_months'] or region not in data['districts']:
        return None
    d = data['districts'][region]
    f, c = d['features'], d['contributions']
    sido, city = data['region_names']['sido'], data['region_names']['city']
    texts = {
        'start_chg': (f'{sido} 착공 물량(최근 1년)', lambda v: f'과거 평균의 {math.exp(v) * 100:.0f}%'),
        'start_rel': (f'{sido} 착공 물량(최근 2년)', lambda v: f'과거 평균의 {math.exp(v) * 100:.0f}%'),
        'permit_rel': (f'{sido} 인허가 물량(최근 2년)', lambda v: f'과거 평균의 {math.exp(v) * 100:.0f}%'),
        'unsold_chg12': (f'{city} 미분양(1년 변화)',
                         lambda v: f"{d['unsold']['unsold_12m_ago']:,.0f}호 → {d['unsold']['unsold']:,.0f}호"),
        'unsold_lvl': (f'{city} 미분양 수준', lambda v: f'최근 5년 평균의 {math.exp(v):.1f}배'),
    }
    drivers = [SignalDriver(label=texts[k][0], detail=texts[k][1](f[k]), effect=round(math.expm1(c[k]), 4))
               for k in sorted(c, key=lambda k: -abs(c[k])) if f.get(k) is not None]
    shift = d['log_shift']
    change = math.expm1(shift)
    bt = data['backtest']
    signal = DirectionSignal(
        direction='flat' if abs(change) < 0.01 else 'up' if change > 0 else 'down', change=round(change, 4),
        base_effect=round(math.expm1(shift - sum(c.values())), 4), drivers=drivers,
        information_month=data['information_month'], flat_mape=bt['cheongju_flat_mape'],
        flat_within10=bt['cheongju_flat_within10'], years_better=bt['years_better'], years=bt['years'],
        direction_accuracy=bt['cheongju_direction_accuracy'], always_up_accuracy=bt['cheongju_always_up_accuracy'])
    return {'log_shift': shift, 'signal': signal}


def load_long_direction(trades_path, path=LONG_DIRECTION):
    """Optional experimental 3-year signal; skipped unless built from the same service trades."""
    path = Path(path)
    if not path.exists() or trades_path is None:
        return None
    data = json.loads(path.read_text())
    if data['service_trades_sha256'] != sha256(trades_path):
        LOGGER.warning('Long-horizon direction was built from other trades; not served')
        return None
    if any(abs(d['log_shift']) > 0.5 for d in data['districts'].values()):
        raise ValueError('Invalid long-horizon direction')
    return data


def load_long_horizon(trades_path, path=LONG_HORIZON):
    """Optional 1-year/3-year reference ranges; skipped unless built from the same service trades."""
    path = Path(path)
    if not path.exists() or trades_path is None:
        return None
    ranges = json.loads(path.read_text())
    if ranges['data']['service_trades_sha256'] != sha256(trades_path):
        LOGGER.warning('Long-horizon ranges were built from other trades; not served')
        return None
    if any(not (h['log_low'] < 0 < h['log_high'] and h['log_low'] < h['log_mid'] < h['log_high'])
           for h in ranges['horizons']):
        raise ValueError('Invalid long-horizon range')
    return ranges


def load_ensemble(bundle_path=None, policy_path=POLICY):
    policy = json.loads(Path(os.environ.get('ECONMETRICS_MODEL_POLICY') or policy_path).read_text())
    spec = SPECS[policy.get('model_module', 'cheongju_candidate_20261111')]
    path = Path(bundle_path or os.environ.get('ECONMETRICS_ENSEMBLE_BUNDLE') or spec['bundle'])
    # Committed digests are checked before any local weights are deserialized.
    if sha256(path) != policy['bundle_sha256'] or sha256(spec['plan']) != policy['plan_sha256']:
        raise ValueError('Ensemble bundle or plan digest mismatch')
    if {k: sha256(v) for k, v in spec['inputs']().items()} != policy['inputs_sha256']:
        raise ValueError('Ensemble input digest mismatch')
    trades = spec['load']()
    estimator = EnsembleEstimator(joblib.load(path), trades, policy, catalog=json.loads(CATALOG.read_text()),
                                  long_horizon=load_long_horizon(spec['inputs']().get('trades_cheongju.csv')),
                                  long_direction=load_long_direction(spec['inputs']().get('trades_cheongju.csv')))
    estimator.warm()
    return estimator


def register_ensemble(application, loader=load_ensemble):
    original = application.router.lifespan_context
    application.state.ensemble = None

    @asynccontextmanager
    async def lifespan(app):
        async with original(app):
            try:
                app.state.ensemble = loader()
            except Exception as error:
                LOGGER.error('Ensemble initialization failed (%s)', type(error).__name__)
            try:
                yield
            finally:
                app.state.ensemble = None
    application.router.lifespan_context = lifespan

    def guard(call):
        estimator = application.state.ensemble
        if estimator is None:
            raise HTTPException(503, detail={'code': 'ensemble_unavailable',
                                             'message': '앙상블 모델을 불러오지 못했습니다.'})
        try:
            return call(estimator)
        except Unavailable as error:
            raise HTTPException(error.status, detail={'code': error.code, 'message': error.message}) from None
        except Exception as error:
            LOGGER.error('Ensemble calculation failed (%s)', type(error).__name__)
            raise HTTPException(503, detail={'code': 'ensemble_unavailable',
                                             'message': '계산하지 못했습니다. 서버 상태를 확인해주세요.'}) from None

    @application.get('/api/v1/ensemble/model', response_model=Status, tags=['앙상블'])
    def ensemble_status():
        return guard(lambda estimator: estimator.status())

    @application.get('/api/v1/ensemble/apartments', response_model=ApartmentPage, tags=['앙상블'])
    def ensemble_apartments(q: str = Query(default='', max_length=80), limit: int = Query(default=20, ge=1, le=100),
                            offset: int = Query(default=0, ge=0)):
        return guard(lambda estimator: estimator.search(q, limit, offset))

    @application.get('/api/v1/ensemble/apartments/{apartment_id}/configurations', response_model=Configurations,
                     tags=['앙상블'])
    def ensemble_configurations(apartment_id: str = PathParameter(pattern=ID_PATTERN, max_length=40)):
        return guard(lambda estimator: estimator.configurations(apartment_id))

    @application.post('/api/v1/ensemble/predictions', response_model=Prediction, tags=['앙상블'])
    def ensemble_prediction(values: EnsembleInput):
        return guard(lambda estimator: estimator.predict(values))
