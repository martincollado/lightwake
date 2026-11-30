# SPDX-License-Identifier: AGPL-3.0-or-later
"""The wheel index the web image serves at /runner/simple/ (PEP 503)."""

import hashlib
import importlib.util
from pathlib import Path
import re
import zipfile

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "build_runner_index", Path(__file__).resolve().parents[1] / "build_runner_index.py"
)
assert _SPEC and _SPEC.loader
idx = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(idx)


def _wheel(folder: Path, name: str, version: str, python: str | None = ">=3.15") -> Path:
    path = folder / f"{name}-{version}-py3-none-any.whl"
    meta = f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n"
    if python:
        meta += f"Requires-Python: {python}\n"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{name}-{version}.dist-info/METADATA", meta + "\nbody\n")
    return path


def test_normalize_follows_pep_503():
    assert idx.normalize("Lightwake_Local") == "lightwake-local"
    assert idx.normalize("a.b__c--d") == "a-b-c-d"


def test_index_lists_the_wheels_with_hashes_and_relative_links(tmp_path):
    wheels, out = tmp_path / "w", tmp_path / "out" / "simple"
    wheels.mkdir()
    wheel = _wheel(wheels, "lightwake_local", "0.1.0.post7")
    built = idx.build(wheels, out)
    assert built == {"lightwake-local": [wheel.name]}

    root = (out / "index.html").read_text()
    assert '<a href="lightwake-local/">lightwake-local</a>' in root

    page = (out / "lightwake-local" / "index.html").read_text()
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    assert f'href="{wheel.name}#sha256={digest}"' in page
    assert 'data-requires-python="&gt;=3.15"' in page
    assert (out / "lightwake-local" / wheel.name).read_bytes() == wheel.read_bytes()
    assert 'name="pypi:repository-version" content="1.0"' in page


def test_several_wheels_and_projects(tmp_path):
    wheels, out = tmp_path / "w", tmp_path / "simple"
    wheels.mkdir()
    _wheel(wheels, "lightwake_local", "0.1.0")
    _wheel(wheels, "lightwake_local", "0.2.0", python=None)
    _wheel(wheels, "lightwake_domain", "0.1.0")
    idx.build(wheels, out)
    page = (out / "lightwake-local" / "index.html").read_text()
    assert page.count("<a href=") == 2
    assert page.count("data-requires-python") == 1  # only when the wheel declares one
    assert (out / "lightwake-domain" / "index.html").exists()


def test_empty_folder_and_odd_names_fail(tmp_path):
    with pytest.raises(SystemExit):
        idx.build(tmp_path, tmp_path / "out")
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "nope.whl").write_bytes(b"")
    with pytest.raises(SystemExit):
        idx.build(tmp_path / "w", tmp_path / "out")


def test_stamp_makes_a_newer_post_release(tmp_path):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "x"\nversion = "0.1.0"\nrequires-python = ">=3.15"\n')
    assert idx.stamp(pyproject, "1764000000") == "0.1.0.post1764000000"
    assert 'version = "0.1.0.post1764000000"' in pyproject.read_text()
    assert re.search(r'requires-python = ">=3.15"', pyproject.read_text())
    with pytest.raises(SystemExit):  # stamping twice is a mistake, not a silent second suffix
        idx.stamp(pyproject, "1")
    with pytest.raises(SystemExit):
        idx.stamp(pyproject, "abc")
