"""3-year direction signal from housing supply and unsold stock (experimental, Cheongju service).

Inputs (git-ignored, see docs/LONG_HORIZON_RANGES.md):
  .work/history_trades/  Cheongju MOLIT trades 2006-2023 (collect_trade_data)
  runtime/data/trades_cheongju.csv  Cheongju 2024-01..data end
  .work/region_trades/   22 comparison districts 2006-2026 (collect_region_history_20261202)
  .work/kosis/           KOSIS unsold (시군구), permits / starts / completions (시도) (collect_kosis_housing_20261202)
Output: backend/long_horizon_direction_20261202.json

Model: ridge regression (alpha 100, standardized) of each district's 36-month index move on five
supply/unsold features, pooled over 26 districts; the service applies HALF of the predicted move
(shrinkage toward 'flat'). Origin T sees trades and statistics up to month T-2.
Backtest: retrained every January on origins whose 36-month label was known, scored on
(a) district index moves and (b) Cheongju trades (flat forecast × exp(shift) vs actual price).
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'model_training'))
import long_horizon_ranges_20261202 as lh  # noqa: E402

OUTPUT = ROOT / 'backend/long_horizon_direction_20261202.json'
VERSION = 'long-horizon-direction-20261202-v1'
H = 36
SHRINK = 0.5
ALPHA = 100.0
FEATURES = ['start_rel', 'start_chg', 'permit_rel', 'unsold_chg12', 'unsold_lvl']
LABELS = {'start_rel': '시도 착공 물량(최근 2년, 과거 평균 대비)', 'start_chg': '시도 착공 물량(최근 1년, 과거 평균 대비)',
          'permit_rel': '시도 인허가 물량(최근 2년, 과거 평균 대비)', 'unsold_chg12': '미분양 1년 변화',
          'unsold_lvl': '미분양 수준(최근 5년 평균 대비)'}
CJ = ['43111', '43112', '43113', '43114']
UNSOLD_MAP = {
    '30110': [('대전', '동구')], '30140': [('대전', '중구')], '30170': [('대전', '서구')],
    '30200': [('대전', '유성구')], '30230': [('대전', '대덕구')],
    '31110': [('울산', '중구')], '31140': [('울산', '남구')], '31170': [('울산', '동구')],
    '31200': [('울산', '북구')], '31710': [('울산', '울주군')],
    '44131': [('충남', '천안시')], '44133': [('충남', '천안시')], '44200': [('충남', '아산시')],
    '52111': [('전북', '전주시')], '52113': [('전북', '전주시')],
    '47111': [('경북', '포항시')], '47113': [('경북', '포항시')], '47190': [('경북', '구미시')],
    '48250': [('경남', '김해시')], '36110': [('세종', '세종시'), ('세종', '조치원읍'), ('충남', '연기군')],
    '51110': [('강원', '춘천시')], '51130': [('강원', '원주시')],
    **{c: [('충북', '청주시'), ('충북', '청원군')] for c in CJ}}


def ym_of(prd):
    return int(prd[:4]) * 12 + int(prd[4:6]) - 1


def label(m):
    return f'{m // 12}-{m % 12 + 1:02d}'


def raw_trades(files, sgg_from_path):
    frames = []
    for f in files:
        d = pd.read_csv(f, dtype=str)
        d = d[d['cdealType'].fillna('').str.strip() == '']
        frames.append(pd.DataFrame({
            'aptSeq': d['aptSeq'], 'sgg': f.parent.parent.name if sgg_from_path else d['sggCd'],
            'area': d['excluUseAr'].astype(float), 'price': d['dealAmount'].str.replace(',', '').astype(float),
            'ym': d['dealYear'].astype(int) * 12 + d['dealMonth'].astype(int) - 1}))
    return pd.concat(frames, ignore_index=True)


def load_trades():
    hist = raw_trades(sorted(lh.HISTORY.glob('*/*/apt_trade_heungdeok_raw.csv')), False)
    r = pd.read_csv(lh.SERVICE_TRADES, dtype=str)
    r = r[r['cdealType'].fillna('').str.strip() == '']
    dt = pd.to_datetime(r['contract_date'])
    cur = pd.DataFrame({'aptSeq': r['aptSeq'], 'sgg': r['sggCd'], 'area': r['area'].astype(float),
                        'price': r['price_manwon'].astype(float), 'ym': dt.dt.year * 12 + dt.dt.month - 1})
    other = raw_trades(sorted((ROOT / '.work/region_trades').glob('*/*/apt_trade_heungdeok_raw.csv')), True)
    df = pd.concat([hist[hist['ym'] < cur['ym'].min()], cur, other], ignore_index=True).dropna()
    df = df[(df['area'] > 10) & (df['price'] > 0)]
    df = df[df.groupby(['aptSeq', 'ym'])['price'].transform('size') < lh.BULK].copy()
    df['grp'] = df['aptSeq'] + '|' + df['area'].round().astype(int).astype(str)
    df['y'] = np.log(df['price'] / df['area'])
    return df.reset_index(drop=True)


def kosis():
    k = ROOT / '.work/kosis'
    un = pd.DataFrame(json.loads((k / 'data_DT_MLTM_2082.json').read_text()))
    un['ym'] = un['PRD_DE'].map(ym_of)
    un['v'] = pd.to_numeric(un['DT'], errors='coerce')
    pairs = list(zip(un['C1_NM'], un['C2_NM']))
    unsold = {c: un[[p in parts for p in pairs]].groupby('ym')['v'].sum(min_count=1) for c, parts in UNSOLD_MAP.items()}

    def sido(name, cumulative=False):
        d = pd.DataFrame(json.loads((k / name).read_text()))
        d = d[(d['C1_NM'].str.replace(' ', '') == '총계') & (d['C2_NM'].str.replace(' ', '') == '총계')]
        d['ym'] = d['PRD_DE'].map(ym_of)
        d['v'] = pd.to_numeric(d['DT'], errors='coerce')
        out = {}
        for s, g in d.groupby('C3_NM'):
            ser = g.groupby('ym')['v'].sum().sort_index()
            if cumulative:
                ser = ser.groupby(ser.index // 12).diff().fillna(ser)
            out[s] = ser
        return out
    return unsold, sido('data_DT_MLTM_1946.json', True), sido('data_DT_MLTM_5386.json')


def features(code, e_, unsold, permits, starts):
    def window(ser, a, b):
        v = ser.reindex(range(a, b + 1))
        return float(v.sum()) if v.notna().sum() >= (b - a + 1) * 0.8 else np.nan

    def rel(ser, span):
        cur = window(ser, e_ - span + 1, e_)
        hist = [window(ser, e_ - span + 1 - k, e_ - k) for k in range(span, 97, 12)]
        hist = [h for h in hist if not np.isnan(h)]
        return np.nan if np.isnan(cur) or len(hist) < 2 else np.log1p(cur) - np.log1p(np.mean(hist))
    u = unsold[code]
    sd = '세종' if code == '36110' else UNSOLD_MAP[code][0][0]
    hist = np.log1p(u.reindex(range(e_ - 59, e_ + 1)).dropna())
    ul = lambda m: np.log1p(u.get(m, np.nan))
    return {'start_rel': rel(starts[sd], 24), 'start_chg': rel(starts[sd], 12), 'permit_rel': rel(permits[sd], 24),
            'unsold_chg12': ul(e_) - ul(e_ - 12), 'unsold_lvl': ul(e_) - hist.mean() if len(hist) >= 12 else np.nan,
            'raw': {'unsold': float(u.get(e_, np.nan)), 'unsold_12m_ago': float(u.get(e_ - 12, np.nan))}}


def fit(train):
    med = train[FEATURES].median().fillna(0)  # a feature not yet observed in early years -> 0 (its mean)
    model = make_pipeline(StandardScaler(), Ridge(alpha=ALPHA)).fit(train[FEATURES].fillna(med), train['move'])
    return model, med


def main():
    df = load_trades()
    first, last = int(df['ym'].min()), int(df['ym'].max())
    unsold, permits, starts = kosis()
    full = {s: lh.fe_index(g, first, last) for s, g in df.groupby('sgg') if s in UNSOLD_MAP}
    rows = []
    for T in range(first + 60, last + lh.LAG + 1):
        e_ = T - lh.LAG
        for s in full:
            f = features(s, e_, unsold, permits, starts)
            f.pop('raw')
            move = full[s][T + H - first] - full[s][e_ - first] if T + H <= last else np.nan
            rows.append({'origin': T, 'year': T // 12, 'sgg': s, 'tgt': T + H, 'move': move, **f})
    U = pd.DataFrame(rows)
    lab = U.dropna(subset=['move'])

    # backtest
    preds = []
    for y in sorted(lab['year'].unique()):
        test = lab[lab['year'] == y]
        train = lab[lab['tgt'] <= y * 12 - lh.LAG]
        if train['origin'].nunique() < 36:
            continue
        model, med = fit(train)
        preds.append(test.assign(shift=SHRINK * model.predict(test[FEATURES].fillna(med))))
    P = pd.concat(preds, ignore_index=True)
    move_err = float(np.abs(np.expm1(P['shift'] - P['move'])).mean())
    flat_err = float(np.abs(np.expm1(-P['move'])).mean())
    acc = float(((P['shift'] > 0) == (P['move'] > 0)).mean())
    base = float((P['move'] > 0).mean())
    cjp = P[P['sgg'].isin(CJ)]
    cj_acc, cj_base = float(((cjp['shift'] > 0) == (cjp['move'] > 0)).mean()), float((cjp['move'] > 0).mean())

    # Cheongju trades: flat forecast at each origin vs actual 36 months later
    cj = df[df['sgg'].isin(CJ)]
    by_month = dict(tuple(cj.groupby('ym')))
    trade_rows = []
    for T in sorted(cjp['origin'].unique()):
        e_ = T - lh.LAG
        info = cj[cj['ym'] <= e_]
        iv = lh.fe_index(info, first, e_)
        recent = info[info['ym'] >= e_ - 11]
        adj = recent['y'] + iv[-1] - iv[recent['ym'].to_numpy() - first]
        bg, bc = adj.groupby(recent['grp']).median(), adj.groupby(recent['aptSeq']).median()
        tg = by_month.get(T + H)
        b = tg['grp'].map(bg).fillna(tg['aptSeq'].map(bc))
        ok = b.notna()
        trade_rows.append(pd.DataFrame({'origin': T, 'sgg': tg.loc[ok, 'sgg'].to_numpy(),
                                        'e': (tg.loc[ok, 'y'] - b[ok]).to_numpy()}))
    TR = pd.concat(trade_rows, ignore_index=True).merge(cjp[['origin', 'sgg', 'shift', 'year']], on=['origin', 'sgg'])
    ape, ape0 = np.abs(np.expm1(TR['shift'] - TR['e'])), np.abs(np.expm1(-TR['e']))
    yearly = TR.assign(a=ape, a0=ape0).groupby('year')[['a', 'a0']].mean()

    # today's signal: train on every labelled origin, predict at the latest origin
    model, med = fit(lab)
    now = last + lh.LAG
    scaler, ridge = model[0], model[-1]
    districts = {}
    for s in CJ:
        f = features(s, last, unsold, permits, starts)
        raw = f.pop('raw')
        x = pd.DataFrame([f])[FEATURES].fillna(med)
        z = (x.to_numpy()[0] - scaler.mean_) / scaler.scale_
        contrib = {c: round(float(SHRINK * w * v), 5) for c, w, v in zip(FEATURES, ridge.coef_, z)}
        districts[s] = {'log_shift': round(float(SHRINK * model.predict(x)[0]), 5),
                        'features': {c: (None if np.isnan(f[c]) else round(float(f[c]), 4)) for c in FEATURES},
                        'contributions': contrib, 'unsold': raw}
    out = {
        'version': VERSION, 'built_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='seconds'),
        'horizon_months': H, 'shrink': SHRINK, 'status': 'experimental',
        'information_month': label(last), 'origin_month': label(now),
        'service_trades_sha256': hashlib.sha256(lh.SERVICE_TRADES.read_bytes()).hexdigest(),
        'feature_labels': LABELS, 'region_names': {'sido': '충북', 'city': '청주'},
        'coefficients_per_sd': {c: round(float(w), 5) for c, w in zip(FEATURES, ridge.coef_)},
        'districts': districts,
        'backtest': {
            'origins': f"{label(int(P['origin'].min()))}~{label(int(P['origin'].max()))}",
            'regions': int(P['sgg'].nunique()),
            'direction_accuracy': round(acc, 3), 'always_up_accuracy': round(base, 3),
            'cheongju_direction_accuracy': round(cj_acc, 3), 'cheongju_always_up_accuracy': round(cj_base, 3),
            'region_move_error': round(move_err, 4), 'region_flat_error': round(flat_err, 4),
            'cheongju_trades': int(len(TR)), 'cheongju_mape': round(float(ape.mean()), 4),
            'cheongju_flat_mape': round(float(ape0.mean()), 4),
            'cheongju_within10': round(float((ape <= .1).mean()), 3),
            'cheongju_flat_within10': round(float((ape0 <= .1).mean()), 3),
            'years_better': int((yearly['a'] < yearly['a0']).sum()), 'years': int(len(yearly)),
            'yearly_mape': {int(y): [round(float(r['a']), 4), round(float(r['a0']), 4)] for y, r in yearly.iterrows()}},
    }
    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
