"""Market summary, rankings and trends computed from recorded trades only.

These endpoints never call the prediction model. Every price is a median of
reported trade prices (만원). Default data: the four Cheongju districts
(runtime/data/trades_cheongju.csv + data/processed/cheongju_catalog_20261112.json).
A single-district catalog (the older Heungdeok files) still works.
"""
from contextlib import asynccontextmanager
import json
import logging
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import HTTPException, Path as PathParameter, Query
from pydantic import BaseModel

from backend.apartment_catalog import ROOT

LOGGER = logging.getLogger(__name__)
TRADES_FILE = ROOT / 'runtime/data/trades_cheongju.csv'
CATALOG_FILE = ROOT / 'data/processed/cheongju_catalog_20261112.json'
VALIDATION_FILE = ROOT / 'reports/cheongju_public_20261112/provisional_october_evaluation.json'
PUBLIC_MODEL_VERSION = 'cheongju-public-20261112-v1'
LEGACY_MODEL_VERSION = 'school-bus-residual-20261106-v1'
DISTRICTS = {'43111': '상당구', '43112': '서원구', '43113': '흥덕구', '43114': '청원구'}
CITY_CODE, CITY_NAME, PRICE_UNIT = '43110', '청주시', '만원'
AREA_BANDS = {
    'all': ('전체 면적', None, None),
    'up_to_60': ('60㎡ 이하', None, 60.0),
    '60_85': ('60~85㎡', 60.0, 85.0),
    'over_85': ('85㎡ 초과', 85.0, None),
}
PERIODS = {'3m': ('최근 3개월', 3), '6m': ('최근 6개월', 6), '12m': ('최근 12개월', 12)}
SUMMARY_MONTHS = 5
SortKey = Literal['price', 'price_per_m2', 'change_rate', 'trade_count']
AreaBand = Literal['all', 'up_to_60', '60_85', 'over_85']
Period = Literal['3m', '6m', '12m']
TAGS = ['시세·랭킹']
AREA_TOLERANCE = 0.5


class MonthlyPoint(BaseModel):
    month: str
    median_price: float | None
    price_per_m2: float | None
    trade_count: int


class ModelValidation(BaseModel):
    model_version: str
    validation_period_start: str
    validation_period_end: str
    validation_rows: int
    mae_manwon: float
    within_10_percent_rate: float
    note: str


class Summary(BaseModel):
    region_code: str
    region_name: str
    region_codes: list[str]
    price_unit: str
    data_start_date: str
    data_end_date: str
    trade_count: int
    apartment_count: int
    latest_month: str
    latest_median_price: float | None
    latest_median_price_change_rate: float | None
    monthly_median_prices: list[MonthlyPoint]
    model: ModelValidation | None


class Option(BaseModel):
    value: str
    label: str
    apartment_count: int | None = None


class RankingFilters(BaseModel):
    districts: list[Option]
    dongs: list[Option]
    area_bands: list[Option]
    periods: list[Option]
    data_end_date: str


class RankingCriteria(BaseModel):
    sort: str
    district: str
    dong: str
    area_band: str
    period: str
    min_trades: int
    period_start: str
    period_end: str
    compare_start: str
    compare_end: str
    price_basis: Literal['trade_median'] = 'trade_median'
    price_unit: str = PRICE_UNIT


class RankingItem(BaseModel):
    rank: int
    apartment_id: str
    name: str
    district_name: str
    dong_name: str
    built_year: int
    representative_area: float
    median_price: float
    price_per_m2: float
    trade_count: int
    previous_median_price: float | None
    previous_price_per_m2: float | None
    previous_trade_count: int
    change_rate: float | None
    sparkline: list[float | None]


class RankingPage(BaseModel):
    criteria: RankingCriteria
    items: list[RankingItem]
    total: int
    limit: int
    offset: int


class Trend(BaseModel):
    apartment_id: str | None = None
    district: str = ''
    dong: str
    area_band: str
    price_unit: str = PRICE_UNIT
    points: list[MonthlyPoint]


def dong_group(name):
    """'오송읍 연제리' → '오송읍'; urban dongs stay as they are."""
    return name.split()[0]


def _round(value, digits=1):
    return None if value is None or pd.isna(value) else round(float(value), digits)


def _invalid(field):
    return HTTPException(422, detail={'code': 'invalid_input', 'message': '입력 형식과 범위를 확인해주세요.', 'fields': [field]})


class MarketData:
    def __init__(self, trades_path=TRADES_FILE, catalog_path=CATALOG_FILE, validation_path=VALIDATION_FILE):
        catalog = json.loads(Path(catalog_path).read_text(encoding='utf-8'))
        self.items = {}
        for item in catalog['items']:
            code = item['apartment_id'].split('-')[0]
            if code not in DISTRICTS:
                raise ValueError('Unexpected catalog region')
            self.items[item['apartment_id']] = {**item, 'region_code': code, 'district_name': DISTRICTS[code]}
        self.region_codes = sorted({item['region_code'] for item in self.items.values()})
        trades = pd.read_csv(trades_path, dtype={'aptSeq': str, 'sggCd': str, 'umdCd': str}, encoding='utf-8-sig')
        required = {'aptSeq', 'sggCd', 'area', 'price_manwon', 'contract_date'}
        if not required <= set(trades.columns):
            raise ValueError('Trade file is missing columns')
        if 'cdealType' in trades:  # cancelled deals are not prices
            trades = trades[trades.cdealType.isna()]
        if 'identical_raw_row_flag' in trades:  # same quarantine as the model inputs
            trades = trades[trades.identical_raw_row_flag.eq(0)]
        if not trades.sggCd.isin(self.region_codes).all() or not trades.aptSeq.isin(self.items.keys()).all():
            raise ValueError('Trade rows outside the catalog')
        frame = pd.DataFrame({
            'apartment_id': trades.aptSeq,
            'date': pd.to_datetime(trades.contract_date, format='%Y-%m-%d'),
            'area': trades.area.astype(float),
            'price': trades.price_manwon.astype(float),
        })
        if (frame.area <= 0).any() or (frame.price <= 0).any():
            raise ValueError('Non-positive trade values')
        frame['month'] = frame.date.dt.to_period('M')
        frame['price_per_m2'] = frame.price / frame.area
        frame['dong'] = frame.apartment_id.map(lambda key: dong_group(self.items[key]['dong_name']))
        frame['district'] = frame.apartment_id.str.split('-').str[0]
        self.trades = frame
        self.start_date, self.end_date = frame.date.min().date(), frame.date.max().date()
        self.last_month = frame.month.max()
        self.dongs = sorted({dong_group(item['dong_name']) for item in self.items.values()})
        self.model = self._load_validation(validation_path)

    @staticmethod
    def _load_validation(path):
        try:
            report = json.loads(Path(path).read_text(encoding='utf-8'))
            if 'models' in report:  # public model evaluation (October provisional or September diagnostic)
                scores = report['models']['candidate']
                month = pd.Period(report.get('period', '2026-09'), 'M')
                label = f'{month.year}년 {month.month}월'
                note = (f'학습에 쓰지 않은 {label} 거래(2026-11-17까지 신고분)에 대한 평가이며 미래 정확도를 보장하지 않습니다.'
                        if report.get('provisional') else
                        f'{label} 거래에 대한 회고 진단이며 미래 정확도를 보장하지 않습니다.')
                return ModelValidation(
                    model_version=PUBLIC_MODEL_VERSION, validation_period_start=month.start_time.date().isoformat(),
                    validation_period_end=month.end_time.date().isoformat(), validation_rows=int(scores['n']),
                    mae_manwon=round(float(scores['mae_manwon']), 1),
                    within_10_percent_rate=round(float(scores['within10']), 4), note=note)
            scores = report['pooled']['contract_lag']['school_bus']
            folds = report['folds']
            last_day = (pd.Timestamp(folds[-1]['end_exclusive']) - pd.Timedelta(days=1)).date().isoformat()
            return ModelValidation(
                model_version=LEGACY_MODEL_VERSION, validation_period_start=folds[0]['start_inclusive'],
                validation_period_end=last_day, validation_rows=int(scores['rows']),
                mae_manwon=round(float(scores['mae_manwon']), 1),
                within_10_percent_rate=round(float(scores['within_10_percent_rate']), 4),
                note='과거 거래에 대한 시간순 회고 검증 결과이며 미래 정확도를 보장하지 않습니다.')
        except Exception as error:
            LOGGER.warning('Model validation summary unavailable (%s)', type(error).__name__)
            return None

    # ----- helpers -----
    def _filter(self, dong='', area_band='all', district=''):
        frame = self.trades
        if district:
            if district not in self.region_codes:
                raise _invalid('district')
            frame = frame[frame.district.eq(district)]
        if dong:
            if dong not in self.dongs:
                raise _invalid('dong')
            frame = frame[frame.dong.eq(dong)]
        _, low, high = AREA_BANDS[area_band]
        if low is not None:
            frame = frame[frame.area > low]
        if high is not None:
            frame = frame[frame.area <= high]
        return frame

    def _months(self, count, end=None):
        end = end or self.last_month
        return [end - offset for offset in range(count - 1, -1, -1)]

    @staticmethod
    def _monthly(frame, months):
        grouped = frame.groupby('month').agg(median_price=('price', 'median'),
            price_per_m2=('price_per_m2', 'median'), trade_count=('price', 'size'))
        points = []
        for month in months:
            row = grouped.loc[month] if month in grouped.index else None
            points.append(MonthlyPoint(month=str(month),
                median_price=_round(row.median_price) if row is not None else None,
                price_per_m2=_round(row.price_per_m2) if row is not None else None,
                trade_count=int(row.trade_count) if row is not None else 0))
        return points

    # ----- endpoints -----
    def summary(self):
        months = self._monthly(self.trades, self._months(SUMMARY_MONTHS))
        latest, previous = months[-1], months[-2]
        change = None
        if latest.median_price is not None and previous.median_price:
            change = round(latest.median_price / previous.median_price - 1, 4)
        single = len(self.region_codes) == 1
        name = (f'{CITY_NAME} {DISTRICTS[self.region_codes[0]]}' if single
                else f"{CITY_NAME} ({'·'.join(DISTRICTS[c][:-1] for c in self.region_codes)}구)")
        return Summary(region_code=self.region_codes[0] if single else CITY_CODE, region_name=name,
            region_codes=self.region_codes, price_unit=PRICE_UNIT,
            data_start_date=self.start_date.isoformat(), data_end_date=self.end_date.isoformat(),
            trade_count=len(self.trades), apartment_count=len(self.items),
            latest_month=str(self.last_month), latest_median_price=latest.median_price,
            latest_median_price_change_rate=change, monthly_median_prices=months, model=self.model)

    def filters(self):
        counts = {}
        for item in self.items.values():
            counts[dong_group(item['dong_name'])] = counts.get(dong_group(item['dong_name']), 0) + 1
        districts = [Option(value='', label='전체', apartment_count=len(self.items))]
        districts += [Option(value=code, label=DISTRICTS[code],
                             apartment_count=sum(i['region_code'] == code for i in self.items.values()))
                      for code in self.region_codes]
        dongs = [Option(value='', label='전체', apartment_count=len(self.items))]
        dongs += [Option(value=name, label=name, apartment_count=counts[name])
                  for name in sorted(self.dongs, key=lambda name: (-counts[name], name))]
        return RankingFilters(districts=districts, dongs=dongs,
            area_bands=[Option(value=key, label=label) for key, (label, _, _) in AREA_BANDS.items()],
            periods=[Option(value=key, label=label) for key, (label, _) in PERIODS.items()],
            data_end_date=self.end_date.isoformat())

    def rankings(self, sort='price', dong='', area_band='all', period='3m', min_trades=3, limit=20, offset=0,
                 district=''):
        length = PERIODS[period][1]
        current_months = self._months(length)
        previous_months = self._months(length, current_months[0] - 1)
        frame = self._filter(dong, area_band, district)
        current = frame[frame.month.isin(current_months)]
        previous = frame[frame.month.isin(previous_months)]
        prev_stats = previous.groupby('apartment_id').agg(median=('price', 'median'),
            per_m2=('price_per_m2', 'median'), size=('price', 'size'))
        rows = []
        for identifier, group in current.groupby('apartment_id'):
            if len(group) < min_trades:
                continue
            median = float(group.price.median())
            per_m2 = float(group.price_per_m2.median())
            prev_median, prev_per_m2, prev_count = None, None, 0
            if identifier in prev_stats.index:
                prev_count = int(prev_stats.loc[identifier, 'size'])
                if prev_count >= min_trades:
                    prev_median = float(prev_stats.loc[identifier, 'median'])
                    prev_per_m2 = float(prev_stats.loc[identifier, 'per_m2'])
            areas = group.area.value_counts()
            representative = float(sorted(areas.index, key=lambda area: (-areas[area], area))[0])
            monthly = group.groupby('month').price.median()
            item = self.items[identifier]
            rows.append({
                'apartment_id': identifier, 'name': item['display_name'], 'district_name': item['district_name'],
                'dong_name': item['dong_name'],
                'built_year': int(item['built_year']), 'representative_area': representative,
                'median_price': _round(median), 'price_per_m2': _round(per_m2),
                'trade_count': len(group), 'previous_median_price': _round(prev_median),
                'previous_price_per_m2': _round(prev_per_m2), 'previous_trade_count': prev_count,
                # Per-㎡ medians so a shift in which sizes traded is not reported as a price change.
                'change_rate': round(per_m2 / prev_per_m2 - 1, 4) if prev_per_m2 else None,
                'sparkline': [_round(monthly.get(month)) for month in current_months],
            })
        if sort == 'change_rate':
            rows = [row for row in rows if row['change_rate'] is not None]
        column = 'median_price' if sort == 'price' else sort
        rows.sort(key=lambda row: (-row[column], int(row['apartment_id'].split('-')[1])))
        page = [RankingItem(rank=offset + index + 1, **row) for index, row in enumerate(rows[offset:offset + limit])]
        return RankingPage(criteria=RankingCriteria(sort=sort, district=district, dong=dong, area_band=area_band,
                period=period,
                min_trades=min_trades,
                period_start=current_months[0].start_time.date().isoformat(),
                period_end=current_months[-1].end_time.date().isoformat(),
                compare_start=previous_months[0].start_time.date().isoformat(),
                compare_end=previous_months[-1].end_time.date().isoformat()),
            items=page, total=len(rows), limit=limit, offset=offset)

    def trend(self, dong='', area_band='all', months=12, district=''):
        frame = self._filter(dong, area_band, district)
        return Trend(district=district, dong=dong, area_band=area_band,
                     points=self._monthly(frame, self._months(months)))

    def apartment_trend(self, identifier, area_band='all', months=12, area=None):
        if identifier not in self.items:
            raise HTTPException(404, detail={'code': 'apartment_not_found', 'message': '단지를 찾을 수 없습니다.'})
        frame = self._filter('', area_band)
        frame = frame[frame.apartment_id.eq(identifier)]
        if area is not None:  # 같은 평형만: 신고 면적의 소수점 차이(±0.5㎡)는 같은 면적으로 본다
            frame = frame[(frame.area - area).abs() <= AREA_TOLERANCE]
        return Trend(apartment_id=identifier, dong='', area_band=area_band,
            points=self._monthly(frame, self._months(months)))


def register_market(application, trades_path=None, catalog_path=None, validation_path=None):
    original = application.router.lifespan_context
    application.state.market = None

    @asynccontextmanager
    async def lifespan(app):
        async with original(app):
            try:
                app.state.market = MarketData(trades_path or TRADES_FILE, catalog_path or CATALOG_FILE,
                                              validation_path or VALIDATION_FILE)
            except Exception as error:
                LOGGER.error('Market data initialization failed (%s)', type(error).__name__)
            try:
                yield
            finally:
                app.state.market = None
    application.router.lifespan_context = lifespan

    def market():
        data = application.state.market
        if data is None:
            raise HTTPException(503, detail={'code': 'market_unavailable', 'message': '거래 자료를 불러오지 못했습니다.'})
        return data

    @application.get('/api/v1/summary', response_model=Summary, tags=TAGS)
    def summary():
        return market().summary()

    @application.get('/api/v1/rankings/filters', response_model=RankingFilters, tags=TAGS)
    def ranking_filters():
        return market().filters()

    @application.get('/api/v1/rankings', response_model=RankingPage, tags=TAGS)
    def rankings(sort: SortKey = 'price', district: str = Query(default='', max_length=5),
                 dong: str = Query(default='', max_length=20),
                 area_band: AreaBand = 'all', period: Period = '3m',
                 min_trades: int = Query(default=3, ge=1, le=50),
                 limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0)):
        return market().rankings(sort, dong, area_band, period, min_trades, limit, offset, district)

    @application.get('/api/v1/market/trend', response_model=Trend, tags=TAGS)
    def market_trend(district: str = Query(default='', max_length=5), dong: str = Query(default='', max_length=20),
                     area_band: AreaBand = 'all', months: int = Query(default=12, ge=1, le=36)):
        return market().trend(dong, area_band, months, district)

    @application.get('/api/v1/apartments/{apartment_id}/trend', response_model=Trend, tags=TAGS)
    def apartment_trend(apartment_id: str = PathParameter(pattern=r'^431(11|12|13|14)-\d+$', max_length=40),
                        area_band: AreaBand = 'all', months: int = Query(default=12, ge=1, le=36),
                        area: float | None = Query(default=None, gt=0, le=400)):
        return market().apartment_trend(apartment_id, area_band, months, area)
