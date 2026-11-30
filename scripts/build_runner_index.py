#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turn a folder of wheels into a PEP 503 "simple" index the web app serves as static files.

    build_runner_index.py WHEEL_DIR OUT_DIR
    build_runner_index.py --stamp PYPROJECT [SUFFIX]

writes `OUT_DIR/index.html` (the project list) and, per project, `OUT_DIR/<name>/index.html`
next to a copy of its wheels. Links are relative and carry `#sha256=<digest>`, and every wheel
keeps its `Requires-Python`, so `uvx --index https://<host>/runner/simple/ lightwake-local`
works without PyPI or a git remote. `--stamp` appends `.post<SUFFIX>` (default: the epoch) to the
static `version = "X.Y.Z"` of a pyproject before the wheel is built: uv caches a wheel by version,
so without it a runner rebuilt at the same version would never reach a Mac that already ran it.
Stdlib only: it runs in a bare python image at build time.
"""

from __future__ import annotations

import hashlib
from html import escape
from pathlib import Path
import re
import shutil
import sys
import time
import zipfile

_WHEEL = re.compile(
    r"^(?P<name>[A-Za-z0-9_.]+)-(?P<version>[^-]+)(-\d[^-]*)?-[^-]+-[^-]+-[^-]+\.whl$"
)


def normalize(name: str) -> str:
    """PEP 503 project name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requires_python(wheel: Path) -> str | None:
    """`Requires-Python` from the wheel's METADATA (PEP 658 data attribute), if present."""
    with zipfile.ZipFile(wheel) as zf:
        for member in zf.namelist():
            if member.endswith(".dist-info/METADATA"):
                for line in zf.read(member).decode("utf-8", "replace").splitlines():
                    if line.lower().startswith("requires-python:"):
                        return line.split(":", 1)[1].strip()
                    if not line.strip():
                        break
    return None


def _page(title: str, body: str) -> str:
    return (
        "<!DOCTYPE html>\n<html><head>"
        '<meta name="pypi:repository-version" content="1.0">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)}</title></head>\n<body>\n<h1>{escape(title)}</h1>\n{body}</body></html>\n"
    )


def build(wheel_dir: Path, out_dir: Path) -> dict[str, list[str]]:
    """Writes the index; returns {project: [wheel file names]}."""
    wheels = sorted(wheel_dir.glob("*.whl"))
    if not wheels:
        raise SystemExit(f"no wheels in {wheel_dir}")
    projects: dict[str, list[Path]] = {}
    for wheel in wheels:
        match = _WHEEL.match(wheel.name)
        if not match:
            raise SystemExit(f"not a wheel file name: {wheel.name}")
        projects.setdefault(normalize(match["name"]), []).append(wheel)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    for project, files in projects.items():
        folder = out_dir / project
        folder.mkdir()
        links = []
        for wheel in files:
            shutil.copy2(wheel, folder / wheel.name)
            digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
            attr = ""
            if python := requires_python(wheel):
                attr = f' data-requires-python="{escape(python)}"'
            links.append(
                f'<a href="{escape(wheel.name)}#sha256={digest}"{attr}>{escape(wheel.name)}</a><br>\n'
            )
        (folder / "index.html").write_text(_page(f"Links for {project}", "".join(links)), "utf-8")
    names = "".join(f'<a href="{p}/">{p}</a><br>\n' for p in sorted(projects))
    (out_dir / "index.html").write_text(_page("Simple index", names), "utf-8")
    return {p: [f.name for f in files] for p, files in projects.items()}


_VERSION = re.compile(r'^(version\s*=\s*")(\d+(?:\.\d+)*)("\s*)$', re.MULTILINE)


def stamp(pyproject: Path, suffix: str) -> str:
    """Rewrites the project's `version` as `X.Y.Z.post<suffix>` and returns it."""
    if not suffix.isdigit():
        raise SystemExit("the stamp must be digits only (PEP 440 post release)")
    text = pyproject.read_text("utf-8")
    found = _VERSION.search(text)
    if not found:
        raise SystemExit(f'{pyproject}: no plain `version = "X.Y.Z"` line to stamp')
    version = f"{found[2]}.post{suffix}"
    pyproject.write_text(_VERSION.sub(lambda m: f"{m[1]}{version}{m[3]}", text, count=1), "utf-8")
    return version


def main(argv: list[str]) -> int:
    if len(argv) in (3, 4) and argv[1] == "--stamp":
        print(stamp(Path(argv[2]), argv[3] if len(argv) == 4 else str(int(time.time()))))
        return 0
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    built = build(Path(argv[1]), Path(argv[2]))
    for project, files in built.items():
        print(f"{project}: {', '.join(files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
