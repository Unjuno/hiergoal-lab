"""Import the frozen v0.3 machinery under private module names.

Only the new runner constructs paid transport. Importing these helpers neither
reads credentials nor calls a model. Original source files remain unchanged.
"""
from pathlib import Path
import importlib.util
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = HERE.parent / "v0.3"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


legacy_compat = _load("_factorial_v03_compat", SOURCE / "compat.py")
allocation = _load("_factorial_v03_allocation", SOURCE / "allocation.py")
artifact = _load("_factorial_v03_artifact", SOURCE / "artifact.py")
_prior = {name: sys.modules.get(name) for name in ("compat", "allocation", "artifact")}
_paths = list(sys.path)
sys.modules.update(compat=legacy_compat, allocation=allocation, artifact=artifact)
try:
    base = _load("_factorial_v03_runner", SOURCE / "runner.py")
finally:
    sys.path[:] = _paths
    for _name, _module in _prior.items():
        if _module is None:
            sys.modules.pop(_name, None)
        else:
            sys.modules[_name] = _module
