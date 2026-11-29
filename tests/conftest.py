"""Test world.

The library targets Python 3.14 and compiled Cython; this sandbox has neither the compiler
nor picows. So the tests run the .pyx files through tests/pyx_shim.py (plain-Python
translation) with tests/fake_picows.py, and emulate 3.14 deferred annotations on older Pythons.

WORLD_PATCHES are the *minimum* edits needed to get past blockers that already exist in the
original upload, so the logic behind them can be tested at all. Each one is proven separately,
on the untouched source, by tests/test_blockers.py. Nothing here is applied to the project.
"""
import __future__
import importlib
import importlib.machinery
import pathlib
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PKG = ROOT / "stylecord"

sys.dont_write_bytecode = True

PY_PATCHES = {}

PYX_PATCHES = {}

WORLD_PATCHES = {"py": PY_PATCHES, "pyx": PYX_PATCHES}


def apply_patches(table, path, text):
    posix = pathlib.Path(path).as_posix()
    for suffix, edits in table.items():
        if posix.endswith("/stylecord/" + suffix):
            for old, new in edits:
                if old not in text:
                    raise RuntimeError(f"world patch no longer applies to {suffix}: {old!r}")
                text = text.replace(old, new, 1)
    return text


if not getattr(importlib.machinery.SourceFileLoader, "_stylecord_hooked", False):
    _orig_source_to_code = importlib.machinery.SourceFileLoader.source_to_code

    def _source_to_code(self, data, path, *, _optimize=-1):
        if str(path).startswith(str(PKG)) and str(path).endswith(".py"):
            data = apply_patches(PY_PATCHES, path, bytes(data).decode("utf-8")).encode("utf-8")
            if sys.version_info < (3, 14):
                return compile(data, path, "exec", flags=__future__.annotations.compiler_flag, dont_inherit=True, optimize=_optimize)
        return _orig_source_to_code(self, data, path, _optimize=_optimize)

    importlib.machinery.SourceFileLoader.source_to_code = _source_to_code
    importlib.machinery.SourceFileLoader._stylecord_hooked = True

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pyx_shim  # noqa: E402

pyx_shim.install()
pyx_shim.PATCH_HOOK = lambda path, text: apply_patches(PYX_PATCHES, path, text)

try:
    import picows  # noqa: F401
except ImportError:
    import fake_picows

    sys.modules["picows"] = fake_picows

if "stylecord" not in sys.modules:
    package = types.ModuleType("stylecord")
    package.__path__ = [str(PKG)]
    sys.modules["stylecord"] = package


import pytest  # noqa: E402


class Box:
    """Minimal stand-in for Guild/Channel/Message/Author so StateManager and REST can be tested alone."""

    def __init__(self, data, member=None, restapi=None):
        self.raw_data = data
        self.restapi = restapi
        self.id = data.get("id")
        self.user = data
        self.member = member

    @classmethod
    async def create(cls, data, restapi=None):
        return cls(data)

    from_dict = create


class FakeAuthor(Box):
    def __init__(self, data, restapi=None):
        super().__init__(data, member=data if ("member" in data or "roles" in data) else None)


@pytest.fixture
def stub_models(monkeypatch):
    import stylecord.models.channel as channel_mod
    import stylecord.models.guild as guild_mod
    import stylecord.models.message as message_mod
    import stylecord.models.user as user_mod

    monkeypatch.setattr(guild_mod, "Guild", Box)
    monkeypatch.setattr(channel_mod, "Channel", Box)
    monkeypatch.setattr(message_mod, "Message", Box)
    monkeypatch.setattr(user_mod, "Author", FakeAuthor)
