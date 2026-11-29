from ..._shareability.lazy import package_exports
from ._exports import EXPORTS, SUBMODULES

__getattr__, __dir__, __all__ = package_exports(__name__, EXPORTS, SUBMODULES)
