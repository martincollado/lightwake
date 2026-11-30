# SPDX-License-Identifier: AGPL-3.0-or-later
"""Admin-side check that LiteLLM holds the prompts Lightwake will ask for, byte for byte.

    ADMIN_URL=http://localhost:14001 HEADER_FILE=/path/h_admin \
        [LITELLM_PROMPTS='{"director": "lightwake-director@2"}'] \
        uv run --package lightwake-domain python deploy/litellm/check_prompts.py

Why it exists: LiteLLM does NOT fail a request that names an unknown `prompt_id` or version, and the
virtual key cannot list prompts. The request then runs with no system prompt, so none of the ADR-025
rules apply, and nothing in the response tells. With `LITELLM_MANAGED_PROMPTS=on` this is the guard:
run it before switching the flag on, after every `apply.py --update`, and in any routine check. For each
managed prompt it fetches the version Lightwake pins (`id@N` in LITELLM_PROMPTS; the latest when
unpinned) and compares its content with the file generated from the code (`generate_prompts.py`).
It checks what the app will really send: the path -> `id@version` map the app builds from
LITELLM_PROMPTS (the same parser, `lightwake_domain.ai.gateway_features`), so a typo'd or swapped id fails
here instead of running unmanaged. Exit 0 only when every one is present and identical. `HEADER_FILE` holds `Authorization: Bearer <admin key>`
(mode 0600; the key is never on argv).
"""

import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = Path(__file__).parent
BASE = os.environ.get("ADMIN_URL", "http://localhost:4001").rstrip("/")
NAME, _, VALUE = Path(os.environ["HEADER_FILE"]).read_text(encoding="utf-8").strip().partition(": ")


def get(path: str) -> tuple[int, dict]:
    req = urllib.request.Request(BASE + path, headers={NAME: VALUE})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def refs() -> dict[str, tuple[str, int | None]]:
    """path -> (prompt id, pinned version or None), exactly as the app resolves them."""
    from lightwake_domain.ai.gateway_features import parse_features

    features = parse_features(managed_prompts=True, prompts=os.environ.get("LITELLM_PROMPTS", ""))
    out: dict[str, tuple[str, int | None]] = {}
    for path, ref in features.prompts:
        pid, _, version = ref.partition("@")
        out[path] = (pid, int(version) if version else None)
    return out


def main() -> int:
    bad = 0
    for path, (pid, version) in sorted(refs().items()):
        file = HERE / "prompts" / f"{pid}.prompt"
        if not file.exists():
            print(f"UNKNOWN  {path}: `{pid}` is not a prompt this repository generates")
            bad += 1
            continue
        query = f"?version={version}" if version else ""
        status, body = get(f"/prompts/{urllib.parse.quote(pid)}{query}")
        spec = body.get("prompt_spec") or {}
        have = (spec.get("litellm_params") or {}).get("dotprompt_content")
        label = f"{pid}@{spec.get('version', version or 'latest')}"
        if status != 200 or have is None:
            print(f"MISSING  {path}: {pid}{'@' + str(version) if version else ''} (HTTP {status})")
            bad += 1
        elif have != file.read_text(encoding="utf-8"):
            print(f"DIFFERS  {path}: {label} is not the generated file")
            bad += 1
        elif version and spec.get("version") != version:
            print(f"VERSION  {path}: asked for {version}, got {spec.get('version')}")
            bad += 1
        else:
            print(f"ok       {path}: {label}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
