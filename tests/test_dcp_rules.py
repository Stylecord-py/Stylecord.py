"""Source-level invariants of the DCP refactor (layout, shared layer, renames, secrets)."""
import ast
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent / "stylecord"
SOURCES = sorted(list(ROOT.rglob("*.py")) + list(ROOT.rglob("*.pyx")))


def rel(path):
    return path.relative_to(ROOT).as_posix()


def code_lines(path):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        yield number, line


EXPECTED = [
    "_connection/protocol.pyx", "_connection/geteway.pyx", "_connection/restapi.pyx", "_utils/manager.pyx",
    "_utils/convert.py", "_utils/tools.py", "_shareability/jsonlib.py", "_shareability/aio.py", "_shareability/runner.py",
]
OBSOLETE = ["models/bot.py"]


@pytest.mark.parametrize("path", EXPECTED)
def test_expected_modules_exist(path):
    assert (ROOT / path).is_file()


@pytest.mark.parametrize("path", OBSOLETE)
def test_obsolete_modules_are_gone(path):
    assert not (ROOT / path).exists()


def test_no_build_artifacts_or_caches_in_the_package():
    junk = [rel(p) for p in ROOT.rglob("*") if p.suffix in {".c", ".so", ".pyd", ".pyc"} or p.name == "__pycache__"]
    assert junk == []


def test_only_the_shared_layer_touches_json_and_asyncio():
    offenders = []
    pattern = re.compile(r"^\s*(import|from)\s+(json|orjson|asyncio)\b|\b(asyncio|orjson)\.\w+|\bjson\.(dumps|loads)\b")
    for path in SOURCES:
        if rel(path).startswith("_shareability/"):
            continue
        for number, line in code_lines(path):
            if pattern.search(line):
                offenders.append(f"{rel(path)}:{number}: {line.strip()}")
    assert offenders == []


def test_shared_layer_has_no_top_level_dependency_on_the_rest_of_the_package():
    for path in (ROOT / "_shareability").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.level:
                assert node.level == 1 and (node.module or "") in {"", "jsonlib", "aio", "runner"}, f"{rel(path)}: {ast.unparse(node)}"
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith("stylecord") for a in node.names)


@pytest.mark.parametrize("old", ["indentify", "Forbiden", "match_errror", "_geteway_enconding", "_sequencial"])
def test_renamed_identifiers_are_gone(old):
    hits = [f"{rel(p)}:{n}" for p in SOURCES for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if re.search(rf"\b{old}\b", line)]
    assert hits == []


@pytest.mark.parametrize("new", ["identify", "Forbidden", "match_error", "_geteway_encoding", "_sequence"])
def test_renamed_identifiers_are_used(new):
    assert any(re.search(rf"\b{new}\b", p.read_text(encoding="utf-8")) for p in SOURCES)


def test_no_discord_token_or_secret_in_sources():
    token = re.compile(r"[MNO][A-Za-z\d_-]{23,27}\.[\w-]{6}\.[\w-]{27,}")
    leaks = [rel(p) for p in SOURCES if token.search(p.read_text(encoding="utf-8"))]
    assert leaks == []


def test_every_python_file_parses():
    for path in ROOT.rglob("*.py"):
        ast.parse(path.read_text(encoding="utf-8"), str(path))
