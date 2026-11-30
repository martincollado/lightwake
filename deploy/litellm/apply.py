# SPDX-License-Identifier: AGPL-3.0-or-later
"""Loads the managed prompts and the guardrails into LiteLLM through its admin API.

    ADMIN_URL=http://localhost:4001 HEADER_FILE=/path/h_admin uv run --no-project --with pyyaml \
        python deploy/litellm/apply.py [--prompts] [--guardrails] [--dry-run]

`HEADER_FILE` holds one line, `Authorization: Bearer <admin key>`, mode 0600 (the key never goes on
argv or in a URL). Nothing here attaches anything to a key or team: that is README section 5.
Existing objects are left alone (prompts get a NEW VERSION only with `--update`).
"""

import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

import yaml

HERE = Path(__file__).parent
BASE = os.environ.get("ADMIN_URL", "http://localhost:4001").rstrip("/")
HEADER = Path(os.environ["HEADER_FILE"]).read_text(encoding="utf-8").strip()
NAME, _, VALUE = HEADER.partition(": ")


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={NAME: VALUE, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, {"error": exc.read().decode()[:300]}


def prompts(dry: bool, update: bool) -> None:
    _, listed = call("GET", "/prompts/list")
    have = {p["prompt_id"] for p in listed.get("prompts", [])}
    for path in sorted((HERE / "prompts").glob("*.prompt")):
        pid = path.stem
        body = {
            "prompt_id": pid,
            "litellm_params": {
                "prompt_id": pid,
                "prompt_integration": "dotprompt",
                "dotprompt_content": path.read_text(encoding="utf-8"),
                # a later edit in the UI must not swap Lightwake's model or add parameters
                "ignore_prompt_manager_model": True,
                "ignore_prompt_manager_optional_params": True,
            },
            "prompt_info": {"prompt_type": "db"},
        }
        if pid in have and not update:
            print(f"prompt {pid}: exists, skipped")
        elif dry:
            print(f"prompt {pid}: would {'update' if pid in have else 'create'}")
        else:
            status, out = call(
                "PUT" if pid in have else "POST",
                f"/prompts/{pid}" if pid in have else "/prompts",
                body,
            )
            print(f"prompt {pid}: {status}", "" if status == 200 else out)


def guardrails(dry: bool) -> None:
    _, listed = call("GET", "/guardrails/list")
    have = {g["guardrail_name"] for g in listed.get("guardrails", [])}
    for g in yaml.safe_load((HERE / "guardrails.yaml").read_text(encoding="utf-8"))["guardrails"]:
        name = g["guardrail_name"]
        if name in have:
            print(f"guardrail {name}: exists, skipped")
        elif dry:
            print(f"guardrail {name}: would create")
        else:
            status, out = call("POST", "/guardrails", {"guardrail": g})
            print(f"guardrail {name}: {status}", "" if status == 200 else out)


if __name__ == "__main__":
    args = set(sys.argv[1:])
    both = not ({"--prompts", "--guardrails"} & args)
    if both or "--prompts" in args:
        prompts("--dry-run" in args, "--update" in args)
    if both or "--guardrails" in args:
        guardrails("--dry-run" in args)
