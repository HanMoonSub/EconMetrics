"""Stage only the owner's explicitly selected, hash-checked team assets."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from team_runtime import ROOT, safe_file


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',action='store_true')
    args=parser.parse_args()
    policy=json.loads((ROOT/'docs/publication_allowlist.json').read_text())
    selected=[]
    for name, record in policy.items():
        if record.get('distribution') != 'private-team':
            continue
        path=safe_file(ROOT,name)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=record['sha256']:
            raise ValueError('Selected asset changed or is missing: '+name)
        selected.append(name)
    if args.stage:
        # Ignored parent folders remain protected; never add whole directories.
        subprocess.run(['git','add','-f','--',*selected],cwd=ROOT,check=True)
    print('Selected exact team assets:',len(selected))


if __name__=='__main__':
    main()
