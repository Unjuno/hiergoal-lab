"""Load the immutable v0.2 apparatus without shadowing this runner."""
from pathlib import Path
import importlib.util
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = HERE.parent / "v0.2"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


world = _load("_isolation_v02_world", SOURCE / "world.py")
_previous = sys.modules.get("world")
_path_before = list(sys.path)
sys.modules["world"] = world
try:
    base = _load("_isolation_v02_runner", SOURCE / "runner.py")
finally:
    # The historical runner prepends its transport directory. Keep that
    # import side effect from shadowing this runner or its test modules.
    sys.path[:] = _path_before
    if _previous is None:
        sys.modules.pop("world", None)
    else:
        sys.modules["world"] = _previous
