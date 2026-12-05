"""Read the frozen factorial machinery without editing or sharing its globals."""
from pathlib import Path
import importlib.util
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = HERE.parent / "factorial-v0.1"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


legacy_compat = _load("_replication_factorial_compat", SOURCE / "compat.py")
previous = sys.modules.get("compat")
paths = list(sys.path)
sys.modules["compat"] = legacy_compat
try:
    factorial = _load("_replication_factorial_runner", SOURCE / "runner.py")
finally:
    sys.path[:] = paths
    if previous is None:
        sys.modules.pop("compat", None)
    else:
        sys.modules["compat"] = previous

base, allocation, artifact = factorial.base, factorial.allocation, factorial.artifact
