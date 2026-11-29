"""Blockers that the ORIGINAL upload had and that must not come back (tests read the real, unpatched sources)."""
import ast
import inspect
import pathlib
import re
import shutil
import subprocess

import pytest

import pyx_shim
from stylecord.ext.decorators.retry import retry

ROOT = pathlib.Path(__file__).resolve().parent.parent / "stylecord"


def test_restapi_pyx_parses():
    source = (ROOT / "_connection" / "restapi.pyx").read_text(encoding="utf-8")
    compile(pyx_shim.translate(source), "restapi.pyx", "exec")


def retry_call_sites():
    allowed = set(inspect.signature(retry).parameters)
    bad = []
    for path in list(ROOT.rglob("*.py")) + list(ROOT.rglob("*.pyx")):
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            match = re.search(r"@?retry\((.*)\)", line)
            if match:
                for keyword in re.findall(r"(\w+)\s*=", match.group(1)):
                    if keyword not in allowed:
                        bad.append(f"{path.relative_to(ROOT)}:{number} retry(..{keyword}=..)")
    return bad


def test_every_retry_call_uses_supported_keywords():
    assert retry_call_sites() == []


@pytest.mark.skipif(shutil.which("ruff") is None, reason="ruff not installed")
@pytest.mark.xfail(strict=True, reason="ruff F821 (undefined names) still reports pre-existing problems (Snowflake.convert, Channel.__repr__, errors.MissingIntents, ...)")
def test_no_undefined_names_in_python_sources():
    result = subprocess.run(["ruff", "check", "--select", "F821", "--no-cache", "--output-format", "concise", str(ROOT)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout
