"""Collect K-apt complex list + basic info for all four Cheongju districts.

Reuses model_training/collect_kapt_snapshot.py, but gives each district its own
output root under .work/cheongju_kapt/<code>/ so snapshots never overwrite each other
or the reviewed data/external/kapt_20261026 snapshot. The key is asked once (hidden)
and only kept in this process's memory.
"""
import getpass
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'model_training'))
import collect_kapt_snapshot as kapt  # noqa: E402

REGIONS = {'43112': '서원구', '43114': '청원구', '43111': '상당구', '43113': '흥덕구'}


def probe(key):
    """One basis request first; stop before a full run if access is still blocked."""
    ca = '/etc/ssl/cert.pem' if Path('/etc/ssl/cert.pem').exists() else None
    context = kapt.ssl.create_default_context(cafile=ca)
    try:
        kapt.request('basis', {'kaptCode': 'A10019848'}, key, context)
    except (ValueError, RuntimeError) as error:
        sys.exit(f'PROBE FAILED - {error}. Access still blocked; try again later.')
    print('PROBE OK - access works, starting collection', flush=True)


def main():
    if not os.environ.get('MOLIT_SERVICE_KEY'):
        key = getpass.getpass('data.go.kr API key (hidden): ').strip()
        if not key:
            sys.exit('No key entered.')
        os.environ['MOLIT_SERVICE_KEY'] = key  # this process only; not saved anywhere
    probe(os.environ['MOLIT_SERVICE_KEY'])
    date = '20261111'  # fixed so reruns on later days resume the same snapshot folder
    for code, name in REGIONS.items():
        kapt.ROOT = ROOT / '.work/cheongju_kapt' / code
        for attempt in range(1, 5):
            print(f'== {name} ({code}) attempt {attempt}', flush=True)
            try:
                kapt.collect(date, code, interval=1.5, retries=3)
                break
            except (ValueError, RuntimeError) as error:
                # code 04 = provider-side HTTP error; usually temporary, so wait and resume
                print(f'{name}: FAILED - {error}; waiting 90s before retrying', flush=True)
                time.sleep(90)
    print('DONE')


if __name__ == '__main__':
    main()
