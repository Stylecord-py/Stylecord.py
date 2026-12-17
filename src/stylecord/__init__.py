import importlib

from .compatibility.lazy import package_exports
from ._exports import EXPORTS, SUBMODULES

_getattr, __dir__, __all__ = package_exports(__name__, EXPORTS, SUBMODULES)

_ALIASES = {"commands": "ext.commands"}

def __getattr__(name):
    alias = _ALIASES.get(name)
    if alias:
        module = importlib.import_module(f"{__name__}.{alias}")
        globals()[name] = module
        return module

    return _getattr(name)