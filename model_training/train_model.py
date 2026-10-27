"""Reproduce notebook EDA, chronological model comparison, and model export."""
import argparse
from importlib import metadata as package_metadata
import json
from pathlib import Path

import joblib
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import sklearn
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CLEAN = ROOT / 'model_training/data/apt_trade_heungdeok_clean.csv'
if not DEFAULT_CLEAN.is_file() and (ROOT / 'data/processed/apt_trade_heungdeok_clean.csv').is_file():
    DEFAULT_CLEAN = ROOT / 'data/processed/apt_trade_heungdeok_clean.csv'
FEATURES = ['area', 'floor', 'built_year']
TARGET = 'price_manwon'


def chronological_split(data, test_months=2):
    if test_months < 1:
        raise ValueError('test_months must be at least 1')
    data = data.copy()
    data['contract_date'] = pd.to_datetime(data['contract_date'], errors='raise')
    data = data.sort_values('contract_date').reset_index(drop=True)
    months = sorted(data['contract_date'].dt.to_period('M').unique())
    if len(months) < test_months + 1:
        raise ValueError('Not enough months for chronological train/test separation')
    test_start = months[-test_months].start_time
    train = data[data['contract_date'] < test_start].copy()
    test = data[data['contract_date'] >= test_start].copy()
    if train.empty or test.empty or train['contract_date'].max() >= test['contract_date'].min():
        raise ValueError('Invalid chronological split')
    return train, test


def save_eda(data, output_dir):
    figures = output_dir / 'figures'
    figures.mkdir(parents=True, exist_ok=True)
    price = data[TARGET] / 10000
    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    axes[0, 0].hist(price, bins=40, color='steelblue', edgecolor='white')
    axes[0, 0].set(title='Apartment Price Distribution', xlabel='Price (100 million KRW)', ylabel='Number of Transactions')
    for ax, column, title, label, color in [
        (axes[0, 1], 'area', 'Area vs Price', 'Area (square meters)', 'teal'),
        (axes[1, 0], 'floor', 'Floor vs Price', 'Floor', 'darkorange'),
        (axes[1, 1], 'built_year', 'Construction Year vs Price', 'Construction Year', 'mediumpurple'),
    ]:
        ax.scatter(data[column], price, alpha=0.3, s=15, color=color)
        ax.set(title=title, xlabel=label, ylabel='Price (100 million KRW)')
    for ax in axes.flat:
        ax.grid(alpha=0.2)
    fig.tight_layout()
    fig.savefig(figures / 'eda_overview.png', dpi=200, bbox_inches='tight')
    plt.close(fig)
    data[FEATURES + [TARGET]].describe().to_csv(output_dir / 'descriptive_statistics.csv', encoding='utf-8-sig')


def train_model(source, output_dir, test_months=2):
    data = pd.read_csv(source)
    required = FEATURES + [TARGET, 'contract_date']
    if not set(required).issubset(data.columns) or data.empty:
        raise ValueError('Missing required features/date/target or empty input')
    if data[required].isna().any().any() or not np.isfinite(data[FEATURES + [TARGET]]).all().all():
        raise ValueError('Missing or non-finite training values')
    if data['area'].le(0).any() or data[TARGET].le(0).any():
        raise ValueError('Area and prices must be positive')
    train, test = chronological_split(data, test_months)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    save_eda(data, output_dir)
    x_train, y_train = train[FEATURES], train[TARGET]
    x_test, y_test = test[FEATURES], test[TARGET]
    models = {
        'Mean baseline': DummyRegressor(strategy='mean'),
        'Linear regression': LinearRegression(),
        'Random forest': RandomForestRegressor(n_estimators=300, min_samples_leaf=5,
                                               random_state=42, n_jobs=-1),
    }
    comparison = []
    for name, model in models.items():
        model.fit(x_train, y_train)
        prediction = model.predict(x_test)
        comparison.append({'Model': name, 'MAE (만원)': float(mean_absolute_error(y_test, prediction)),
                           'RMSE (만원)': float(mean_squared_error(y_test, prediction) ** 0.5),
                           'R2': float(r2_score(y_test, prediction))})
    forest = models['Random forest']
    prediction = forest.predict(x_test)
    check = test.copy()
    check['actual_price'] = y_test.to_numpy()
    check['predicted_price'] = prediction
    check['absolute_error'] = np.abs(y_test.to_numpy() - prediction)
    relative_error = check['absolute_error'] / check['actual_price']
    rf = comparison[-1]
    info = {
        'model_name': 'RandomForestRegressor', 'features': FEATURES, 'target': TARGET,
        'price_unit': '만원', 'region_code': '43113', 'train_rows': len(train), 'test_rows': len(test),
        'train_start': str(train['contract_date'].min().date()), 'train_end': str(train['contract_date'].max().date()),
        'test_start': str(test['contract_date'].min().date()), 'test_end': str(test['contract_date'].max().date()),
        'sklearn_version': sklearn.__version__, 'model_parameters': forest.get_params(),
        'metrics': {'mae_manwon': rf['MAE (만원)'], 'rmse_manwon': rf['RMSE (만원)'], 'r2': rf['R2']},
        'error_summary': {'median_absolute_error_manwon': float(check['absolute_error'].median()),
                          'p90_absolute_error_manwon': float(check['absolute_error'].quantile(0.9)),
                          'max_absolute_error_manwon': float(check['absolute_error'].max()),
                          'mape_percent': float(relative_error.mean() * 100),
                          'within_10_percent_count': int(relative_error.le(0.1).sum()),
                          'within_10_percent_rate': float(relative_error.le(0.1).mean())},
        'versions': {name: package_metadata.version(name) for name in ['scikit-learn', 'numpy', 'pandas', 'scipy', 'joblib', 'matplotlib']},
        'kapt_features_used': False,
    }
    joblib.dump(forest, output_dir / 'model.pkl')
    reloaded = joblib.load(output_dir / 'model.pkl')
    np.testing.assert_allclose(reloaded.predict(x_test), prediction)
    info['reload_prediction_check_passed'] = True
    (output_dir / 'metadata.json').write_text(json.dumps(info, ensure_ascii=False, indent=2) + '\n')
    pd.DataFrame(comparison).to_csv(output_dir / 'model_comparison.csv', index=False, encoding='utf-8-sig')
    check.to_csv(output_dir / 'test_predictions.csv', index=False, encoding='utf-8-sig')
    check.nlargest(10, 'absolute_error').to_csv(output_dir / 'largest_errors.csv', index=False, encoding='utf-8-sig')
    print(pd.DataFrame(comparison).to_string(index=False))
    print(f'Train: {len(train):,}; test: {len(test):,}; saved/reloaded model verified')
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=DEFAULT_CLEAN)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'model_training/results/model_v1_py')
    parser.add_argument('--test-months', type=int, default=2)
    args = parser.parse_args()
    try:
        train_model(args.source, args.output_dir, args.test_months)
    except ValueError as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
