# SPDX-License-Identifier: AGPL-3.0-or-later
"""Parses and renders every prompt with LiteLLM's own dotprompt code (no gateway, no model call).

    uv run --no-project --with 'litellm[proxy]==1.112.0rc1' python deploy/litellm/validate_prompts.py

Checks, per prompt: it loads, renders with the variables below, becomes exactly ONE system message
(a line starting with `System:`, `User:` or `Assistant:` would split it), keeps quotes and
ampersands unescaped, and leaves no `{{` behind. Equality with the code prompts is the job of
`generate_prompts.py --check`.
"""

from pathlib import Path
import sys

from litellm.integrations.dotprompt.dotprompt_manager import DotpromptManager
from litellm.integrations.dotprompt.prompt_manager import PromptManager

HERE = Path(__file__).parent / "prompts"
VARIABLES = {
    "lightwake-canvas-bar": {
        "language": "es",
        "criteria": '- pace: Pace. "quoted" & more',
        "findings": "- pace: shots 1.1, 1.2",
        "project_json": '{"title":"A & B","note":"say \\"hi\\""}',
    },
}
DEFAULT = {"fence_key": "0a1b2c3d4e5f6a7b"}


def main() -> int:
    manager = PromptManager(prompt_directory=str(HERE))
    dot = DotpromptManager.__new__(DotpromptManager)
    failed = 0
    for pid in sorted(manager.list_prompts()):
        variables = VARIABLES.get(pid, DEFAULT)
        rendered = manager.render(pid, variables)
        messages = DotpromptManager._convert_to_messages(dot, rendered)
        problems = []
        if [m["role"] for m in messages] != ["system"]:
            problems.append(f"roles {[m['role'] for m in messages]}")
        if "{{" in rendered or "&#" in rendered or "&amp;" in rendered:
            problems.append("unrendered or escaped text")
        if pid == "lightwake-canvas-bar" and '"quoted" & more' not in rendered:
            problems.append("variable value was escaped")
        print(("FAIL" if problems else "ok  "), pid, len(rendered), "chars", "; ".join(problems))
        failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
