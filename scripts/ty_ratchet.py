# SPDX-License-Identifier: AGPL-3.0-or-later
"""ty gate with a baseline: fails only on diagnostics that are not in the baseline.

The key is file + rule + message (no line or column), so moving code does not break it.
Diagnostics that disappear do not fail; clean them with `--update`.
Usage: `uv run python scripts/ty_ratchet.py [--update]`.
"""

from pathlib import Path
import re
import subprocess
import sys

BASELINE = Path(__file__).resolve().parent.parent / ".ty-baseline.txt"
LINE = re.compile(r"^(?P<file>[^:\s]+):\d+:\d+: (?:error|warning)\[(?P<rule>[\w-]+)\] (?P<msg>.*)$")


def current() -> list[str]:
    out = subprocess.run(
        ["uv", "run", "--frozen", "ty", "check", "--output-format", "concise"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    matches = (LINE.match(ln) for ln in out.splitlines())
    return sorted(f"{m['file']} {m['rule']} {m['msg']}" for m in matches if m)


def main() -> int:
    keys = current()
    if "--update" in sys.argv:
        BASELINE.write_text("\n".join(keys) + "\n", encoding="utf-8")
        print(f"baseline updated: {len(keys)} diagnostics")
        return 0
    known = BASELINE.read_text(encoding="utf-8").splitlines() if BASELINE.exists() else []
    pool = list(known)
    new = []
    for k in keys:
        if k in pool:
            pool.remove(k)
        else:
            new.append(k)
    if new:
        print(f"ty: {len(new)} new diagnostic(s) compared with the baseline:")
        print("\n".join(f"  {k}" for k in new))
        return 1
    print(f"ty: no new diagnostics ({len(keys)} inherited, {len(pool)} already fixed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
