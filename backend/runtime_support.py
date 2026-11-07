"""Explicit inference compatibility, separate from historical training records."""
import json
from pathlib import Path
import sys

POLICY = Path(__file__).with_name('python_support.json')
FINGERPRINT_FIELDS = {'python', 'scikit_learn', 'numpy', 'pandas', 'joblib'}


def supported_python_versions(system=None):
    policy = json.loads(POLICY.read_text(encoding='utf-8'))
    return tuple(policy['platforms'].get(system or sys.platform, ()))


def python_supported(version, system=None):
    return version in supported_python_versions(system)


def fingerprints_compatible(training, actual, system=None):
    policy = json.loads(POLICY.read_text(encoding='utf-8'))
    return (set(training) == set(actual) == FINGERPRINT_FIELDS
            and training['python'] == policy['training_python']
            and python_supported(actual['python'], system)
            and all(training[key] == actual[key] for key in FINGERPRINT_FIELDS - {'python'}))
