"""Preserve POSIX keys in frozen data manifests on Windows.

The frozen validators derive relative dictionary keys with str(Path). Windows
accepts forward slashes for filesystem access; using the same spelling avoids
changing source bytes, plans, hashes, or numerical inference implementations.
"""
import os
from pathlib import Path


def contract_path_class(base):
    class ContractPath(base):
        __slots__ = ()

        def __str__(self):
            return super().__str__().replace('\\', '/')

    return ContractPath


def configure_contract_paths():
    if os.name != 'nt':
        return
    import trade_snapshot_pipeline
    import versioned_model_data
    compatible = contract_path_class(type(Path()))
    # Only these validators derive manifest keys from relative Path strings.
    # pathlib itself and third-party libraries retain their normal behavior.
    trade_snapshot_pipeline.Path = compatible
    versioned_model_data.Path = compatible
