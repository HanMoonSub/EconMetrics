"""Redacted publication checks for the Git tree, index, or local candidates.

This is a repository policy check, not a guarantee or a source-use permission.
Never prints a matched value. Uses the standard library and never loads models.
"""
import argparse
import csv
import fnmatch
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CONTACT_FIELDS = {'kaptTel', 'kaptFax', 'kaptUrl'}
PRIVATE_PATTERNS = (
    '.env', '.env.*', '*.pem', '*.key', '*.p12', '*.pfx', '*.keystore',
    '*.7z', '*.zip', '*.rar', '*.tar', '*.tar.gz', '*.tgz', '*.bundle',
    '*내비게이션*', '*내비게이션*', '*보안서약*', '*서약서*', '*신청서*',
    '*스크린샷*', '*스크린샷*', 'Screenshot*', 'Screen Shot*',
    'credentials*.json', 'service-account*.json',
    'match_build_*.txt', 'match_jibun_*.txt', 'match_rs_entrc*.txt', 'entrances.csv',
    'trades_with_locations.csv', 'trades_with_spatial_features.csv',
    'trades_with_macro_features.csv',
)
PRIVATE_DIRS = (
    '.work/', 'outputs/', '.aws/', '.ssh/', 'artifacts/location_private/',
    'data/external/address_location/', 'data/external/facilities_local/',
    'data/external/macro_source_cache/', 'reports/location_join_local/',
    'reports/spatial_features_local/', 'reports/macro_features_local/',
)
PRIVATE_FILES = {'docs/file_organization_manifest.json'}
BINARY_SUFFIXES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.pdf', '.pkl', '.pickle',
                   '.joblib', '.pt', '.pth', '.onnx', '.h5', '.keras', '.xlsx', '.docx'}
PATTERNS = {
    'private-key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----'),
    'provider-token': re.compile(r'(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[0-9A-Z]{16}|sk-(?:proj-)?[A-Za-z0-9_-]{30,})'),
    'credential-literal': re.compile(r'''(?i)(?:service[_-]?key|api[_-]?key|access[_-]?token|password|secret)\s*["']?\s*[:=]\s*["']([A-Za-z0-9%+/=_-]{24,})'''),
    'credential-url': re.compile(r'(?i)(?:serviceKey|api_key|access_token|token)=(?![\[<{])[A-Za-z0-9%+/_=-]{24,}'),
    'personal-path': re.compile(r'(?:/(?:Users|home)/[A-Za-z0-9_.-]+/|[A-Z]:\\Users\\[A-Za-z0-9_.-]+\\)'),
    'personal-id': re.compile(r'\b\d{6}-[1-8]\d{6}\b'),
    'unclassified-hex': re.compile(r'\b[0-9a-fA-F]{48,128}\b'),
}
EMAIL = re.compile(r'[A-Za-z0-9_.+%-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})')
SAFE_EMAIL_DOMAINS = {'users.noreply.github.com', 'noreply.github.com', 'example.com',
                      'example.org', 'example.net', 'example.invalid', 'example.test'}
SAFE_SYSTEM_EMAILS = {'noreply@github.com'}
SAFE_COMMIT_EMAILS = SAFE_SYSTEM_EMAILS | {'redacted@example.invalid'}


def private_path(path):
    parts = path.split('/')
    return (path in PRIVATE_FILES or any(path.startswith(d) or '/'+d in '/'+path for d in PRIVATE_DIRS)
            or any(fnmatch.fnmatch(part, p) for part in parts for p in PRIVATE_PATTERNS)
            and parts[-1] != '.env.example')


def without_digests(value):
    if isinstance(value, dict):
        return {k: without_digests(v) for k, v in value.items()
                if not (k.endswith('sha256') or k in {'source_signature', 'fingerprint'})}
    if isinstance(value, list):
        return [without_digests(v) for v in value]
    return value


def sensitive_location_field(name):
    return (name.lower() in {'x', 'y', 'latitude', 'longitude', 'lat', 'lon', 'lng',
                            'source_feature_id', 'entrance_x', 'entrance_y'}
            or name.startswith('loc_'))


def scan_content(path, raw, allowlist=None, historical=False):
    findings = set()
    allowed = (allowlist or {}).get(path, {})
    exact_asset = hashlib.sha256(raw).hexdigest() == allowed.get('sha256')
    team_asset = exact_asset and allowed.get('distribution') == 'private-team'
    # A reviewed LFS pointer is checked against the original bytes, not against
    # another pointer. Additional fields/changed content never get this exception.
    if allowed.get('lfs') is True:
        pointer = ('version https://git-lfs.github.com/spec/v1\n'
                   'oid sha256:' + allowed.get('sha256', '') + '\n'
                   'size ' + str(allowed.get('size')) + '\n').encode()
        if raw == pointer:
            return []
    if private_path(path) and not team_asset:
        findings.add('private-path')
    if b'\x00' in raw or Path(path).suffix.lower() in BINARY_SUFFIXES:
        if hashlib.sha256(raw).hexdigest() != allowed.get('sha256'):
            findings.add('unreviewed-binary')
        return sorted(findings)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return sorted(findings | {'unreviewed-encoding'})
    parsed = None
    if Path(path).suffix.lower() in {'.json', '.ipynb'}:
        try:
            parsed = json.loads(text)
        except ValueError:
            findings.add('invalid-json')
        if parsed is not None:
            text = json.dumps(without_digests(parsed), ensure_ascii=False)
            if (team_asset and allowed.get('format') == 'sha256-path-map'
                    and isinstance(parsed, dict) and parsed
                    and all(isinstance(k, str) and '/' in k and not k.startswith('/')
                            and '..' not in Path(k).parts and isinstance(v, str)
                            and re.fullmatch(r'[0-9a-f]{64}', v) for k, v in parsed.items())):
                text = json.dumps(list(parsed), ensure_ascii=False)
    if Path(path).suffix.lower() == '.csv':
        try:
            reader = csv.DictReader(io.StringIO(text))
            rows = list(reader)
            if any(v not in ('', None) for row in rows for k, v in row.items()
                   if k and sensitive_location_field(k)):
                findings.add('populated-location-data')
            if not historical and any(v not in ('', None) for row in rows for k, v in row.items()
                                      if k in CONTACT_FIELDS):
                findings.add('unnecessary-contact')
            text = json.dumps([without_digests(row) for row in rows], ensure_ascii=False)
        except (csv.Error, TypeError):
            findings.add('invalid-csv')
    if isinstance(parsed, dict):
        def walk(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if not historical and k in CONTACT_FIELDS and v not in ('', None):
                        findings.add('unnecessary-contact')
                    if sensitive_location_field(k) and v not in ('', None, [], {}):
                        # Only data JSON; notebook/code fixture strings are not data records.
                        findings.add('populated-location-data')
                    walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    walk(v)
        if not path.endswith('.ipynb'):
            walk(parsed)
        elif not historical:
            for cell in parsed.get('cells', []):
                if cell.get('outputs') or cell.get('execution_count') is not None:
                    findings.add('saved-notebook-output')
    for kind, pattern in PATTERNS.items():
        if pattern.search(text):
            findings.add(kind)
    if any(m.group(1).lower() not in SAFE_EMAIL_DOMAINS and m.group().lower() not in SAFE_SYSTEM_EMAILS
           for m in EMAIL.finditer(text)):
        findings.add('contact-email')
    if team_asset:
        # This exact data/model revision was explicitly selected for the private
        # team repository. Credentials, contacts and personal paths stay blocked.
        findings.discard('populated-location-data')
    return sorted(findings)


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args])


def indexed(root):
    entries = []
    for row in git(root, 'ls-files', '--stage', '-z').split(b'\x00'):
        if row:
            info, name = row.split(b'\t', 1)
            mode, oid, stage = info.decode().split()
            entries.append((mode, oid, name.decode()))
            if stage != '0':
                raise ValueError('Resolve the merge before publication')
    return entries


def tree_entries(root, revision):
    entries = []
    for row in git(root, 'ls-tree', '-rz', revision).split(b'\x00'):
        if row:
            info, name = row.split(b'\t', 1)
            mode, kind, oid = info.decode().split()
            entries.append((mode, oid, name.decode()))
    return entries


def audit(root, mode='tree', revision='HEAD', history=False, history_revisions=None, fallback_allowlist=None):
    entries = indexed(root) if mode == 'staged' else tree_entries(root, revision)
    working = mode == 'worktree'
    if working:
        names = git(root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z').split(b'\x00')
        entries = [('100644', '', n.decode()) for n in names if n and (root/n.decode()).exists()]
    allow_path = 'docs/publication_allowlist.json'
    allow_entry = next((e for e in entries if e[2] == allow_path), None)
    allowlist = fallback_allowlist or {}
    if allow_entry:
        raw = (root/allow_path).read_bytes() if working else git(root, 'cat-file', 'blob', allow_entry[1])
        allowlist = json.loads(raw)
    if history:
        revisions = history_revisions if history_revisions is not None else ['--all']
        seen = {(oid, name) for _, oid, name in entries}
        for line in git(root, 'rev-list', '--objects', *revisions).decode().splitlines():
            oid, _, name = line.partition(' ')
            if name and (oid, name) not in seen:
                entries.append(('history', oid, name))
                seen.add((oid, name))
    findings, checked = [], 0
    proc = subprocess.Popen(['git', '-C', str(root), 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        for mode_bits, oid, name in entries:
            if working and mode_bits != 'history':
                p = root/name
                if p.is_symlink():
                    findings.append((name, 'symlink-or-submodule'));continue
                raw = p.read_bytes()
            else:
                if mode_bits not in ('100644', '100755', 'history'):
                    findings.append((name, 'symlink-or-submodule'));continue
                proc.stdin.write((oid+'\n').encode());proc.stdin.flush()
                header = proc.stdout.readline().split()
                if len(header) != 3:
                    raise ValueError('Git object could not be read')
                raw = proc.stdout.read(int(header[2]));proc.stdout.read(1)
                if header[1] != b'blob':
                    continue
            checked += 1
            findings.extend((name, kind) for kind in scan_content(name, raw, allowlist, mode_bits == 'history'))
    finally:
        proc.stdin.close();proc.stdout.close();proc.wait()
    identity_count = 0
    if history:
        for email in git(root, 'log', '--format=%ae%n%ce', *revisions).decode().splitlines():
            if email and email.lower() not in SAFE_COMMIT_EMAILS and not email.lower().endswith('@users.noreply.github.com') and not email.lower().endswith('@noreply.github.com'):
                identity_count += 1
    return checked, sorted(set(findings)), identity_count


def published_revisions(root, revision='HEAD'):
    """Exclude local tool/backup refs, while retaining the conservative --history mode."""
    refs = git(root, 'for-each-ref', '--format=%(refname)',
               'refs/heads/', 'refs/remotes/', 'refs/tags/').decode().splitlines()
    return list(dict.fromkeys([revision, *refs]))


def push_findings(root, lines, remote=None):
    """Inspect the commits this push would newly publish; never upload internal refs.

    History already reachable from the remote's tracking refs is published there
    and is left to --published-history; re-checking it would block every branch
    cut from that history. With no matching tracking refs the full history is checked.
    """
    updates = []
    for line in lines:
        parts = line.split()
        if len(parts) != 4:
            return [('push', 'invalid-push-input')]
        _, local_oid, remote_ref, _ = parts
        if not remote_ref.startswith(('refs/heads/', 'refs/tags/')):
            return [('push', 'internal-ref-push-blocked')]
        if not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', local_oid):
            return [('push', 'invalid-push-input')]
        if set(local_oid) != {'0'}:
            updates.append(local_oid)
    # The reviewed baseline also exists on the older front tree, which predates
    # the allowlist. Read the fallback policy from committed main, never a file
    # changed only in the working directory.
    policy = {}
    for ref in ('refs/heads/main', 'HEAD'):
        probe = subprocess.run(['git', '-C', str(root), 'show',
                                ref+':docs/publication_allowlist.json'], capture_output=True)
        if probe.returncode == 0:
            policy = json.loads(probe.stdout)
            break
    findings = []
    published = ['--not', f'--remotes={remote}' if remote else '--remotes']
    for oid in dict.fromkeys(updates):
        _, issues, identities = audit(root, revision=oid, history=True,
                                     history_revisions=[oid, *published], fallback_allowlist=policy)
        findings.extend(issues)
        if identities:
            findings.append(('push', 'historical-personal-email'))
    return sorted(set(findings))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--staged', action='store_true', help='Check the entire index, including force-added files')
    group.add_argument('--worktree', action='store_true', help='Include local untracked, non-ignored candidates')
    group.add_argument('--tree', default='HEAD', help='Git tree to inspect; default HEAD')
    group.add_argument('--push-check', action='store_true', help='Read pre-push updates from stdin and check commits not yet on the remote')
    parser.add_argument('--remote', help='With --push-check: remote name whose tracking refs count as already published')
    histories = parser.add_mutually_exclusive_group()
    histories.add_argument('--history', action='store_true', help='Check all local refs, including private recovery snapshots')
    histories.add_argument('--published-history', action='store_true', help='Check branch/remote/tag histories; local tool snapshots remain separate')
    args = parser.parse_args()
    if args.push_check:
        findings = push_findings(ROOT, sys.stdin, args.remote)
        for path, kind in findings:
            print(f'{kind}: {path}')
        print(f'Push audit: {len(findings)} findings. Matched values are never printed.')
        return 1 if findings else 0
    mode = 'staged' if args.staged else 'worktree' if args.worktree else 'tree'
    revisions = published_revisions(ROOT, args.tree) if args.published_history else None
    checked, findings, identities = audit(ROOT, mode, args.tree,
                                         args.history or args.published_history, revisions)
    print(f'Checked {checked} file versions; {len(findings)} file findings; {identities} historical personal-email records.')
    for path, kind in findings:
        print(f'{kind}: {path}')
    return 1 if findings or identities else 0


if __name__ == '__main__':
    raise SystemExit(main())
