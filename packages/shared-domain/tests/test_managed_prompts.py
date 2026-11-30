# SPDX-License-Identifier: AGPL-3.0-or-later
"""The code prompts are the source of truth; `deploy/litellm/prompts/*.prompt` are generated from them.
A test that fails when a code prompt changed and the files were not regenerated (the LiteLLM copy
would silently drift: the gateway gives no error for stale or missing prompts)."""

import importlib.util
from pathlib import Path
import sys

from lightwake_domain.ai import vocabulary
from lightwake_domain.ai.assistant import AssistantInput

SCRIPT = Path(__file__).parents[3] / "deploy" / "litellm" / "generate_prompts.py"


def load():
    spec = importlib.util.spec_from_file_location("lw_generate_prompts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generated_prompt_files_match_the_code(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["generate_prompts.py", "--check"])
    code = load().main()
    out = capsys.readouterr().out
    assert code == 0, f"regenerate with `uv run python deploy/litellm/generate_prompts.py`: {out}"


def test_the_canvas_template_renders_to_what_the_code_sends():
    data = AssistantInput(
        request="x",
        doc={"title": 'A & "B"', "shots": []},
        language="es",
        criteria=[{"key": "pace", "name": "Pace", "explanation": "Keep it moving."}],
        findings=[{"criterion": "pace", "shots": ["1.1", "1.2"]}],
    )
    values = vocabulary.canvas_variables(data)
    rendered = load().render(load().PROMPTS["lightwake-canvas-bar"], **values)
    assert rendered == vocabulary.build_system(data)
