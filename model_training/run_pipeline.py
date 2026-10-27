"""Run collection (optional), preprocessing, EDA and v1 model evaluation."""
import argparse
from pathlib import Path

from collect_trade_data import collect
from preprocess_data import DEFAULT_RAW, preprocess
from train_model import train_model

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw-csv', type=Path, default=DEFAULT_RAW)
    parser.add_argument('--xml-dir', type=Path, help='Recreate raw CSV from existing XML without network requests')
    parser.add_argument('--start', default='202509')
    parser.add_argument('--end', default='202608')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'model_training/results/model_v1_py')
    args = parser.parse_args()
    source = args.raw_csv
    if args.xml_dir:
        source = collect(args.start, args.end, args.output_dir / 'collection', xml_dir=args.xml_dir)
    clean = preprocess(source, args.output_dir / 'data')
    train_model(clean, args.output_dir)
    print(f'Pipeline completed: {args.output_dir.resolve()}')


if __name__ == '__main__':
    main()
