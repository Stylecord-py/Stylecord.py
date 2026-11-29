import importlib, importlib.util, sys

def lazy(name:str):
    module = sys.modules.get(name)
    if module is not None:
        return module

    spec = importlib.util.find_spec(name)
    if spec is None or spec.loader is None:
        raise ImportError(f"No module named '{name}'", name=name)

    spec.loader = importlib.util.LazyLoader(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module

    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise

    return module

def optional(name:str):
    try:
        return lazy(name)
    except ImportError:
        return None

def package_exports(package:str, exports:dict, submodules = ()):
    submodules = frozenset(submodules)

    def __getattr__(name):
        target = exports.get(name)

        if target is not None:
            value = getattr(importlib.import_module(f"{package}.{target}"), name)
            sys.modules[package].__dict__[name] = value
            return value

        if name in submodules:
            return importlib.import_module(f"{package}.{name}")

        if name.startswith("_"):
            raise AttributeError(f"module '{package}' has no attribute '{name}'")

        for sub in sorted(submodules):
            try:
                found = getattr(importlib.import_module(f"{package}.{sub}"), name, None)
            except ImportError:
                continue

            if found is not None:
                sys.modules[package].__dict__[name] = found
                return found

        raise AttributeError(f"module '{package}' has no attribute '{name}'")

    def __dir__():
        return sorted(set(sys.modules[package].__dict__) | set(exports) | submodules)

    return __getattr__, __dir__, list(exports)
