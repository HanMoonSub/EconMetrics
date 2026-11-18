"""Collect 2024-01..2026-09 apartment trades for the other three Cheongju districts.

Asks for the data.go.kr key once (hidden input, or MOLIT_SERVICE_KEY) and reuses the
existing validated collector. Output: .work/cheongju_trades/<region>/ (git-ignored).
"""
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'model_training'))
from collect_trade_data import collect  # noqa: E402

REGIONS = {'43111': '상당구', '43112': '서원구', '43114': '청원구'}


def main():
    key = os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('data.go.kr API key (hidden): ').strip()
    if not key:
        sys.exit('No key entered.')
    failed = []
    for code, name in REGIONS.items():
        out = ROOT / '.work/cheongju_trades' / code
        if (out / 'apt_trade_heungdeok_raw.csv').exists():
            print(f'{name} ({code}): already collected, skipping')
            continue
        print(f'== {name} ({code})', flush=True)
        try:
            collect('202401', '202609', out, region=code, key=key)
        except (ValueError, RuntimeError) as error:
            print(f'{name}: FAILED - {error}')
            failed.append(code)
    print('DONE' if not failed else f'DONE WITH FAILURES: {failed}')


if __name__ == '__main__':
    main()
