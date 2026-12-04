"""Import immutable v0.2 parser/transport without polluting module lookup."""
from pathlib import Path
import importlib.util
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


world = _load("_progression_v03_legacy_world", HERE.parent / "v0.2/world.py")
_previous = sys.modules.get("world")
_paths = list(sys.path)
sys.modules["world"] = world
try:
    base = _load("_progression_v03_legacy_runner", HERE.parent / "v0.2/runner.py")
finally:
    sys.path[:] = _paths
    if _previous is None:
        sys.modules.pop("world", None)
    else:
        sys.modules["world"] = _previous
