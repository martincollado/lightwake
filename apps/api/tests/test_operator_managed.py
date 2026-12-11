# SPDX-License-Identifier: AGPL-3.0-or-later
"""The set of providers the instance serves is computed ONCE (`ai.endpoints.instance_managed`): the
API's `Settings.managed_providers`, the worker's and the operator entry points (ADR-055) all give
the same answer for the same two settings, so the metering sees the same origin whoever approves."""

import pytest

from lightwake_api.settings import Settings
from lightwake_domain.ai.endpoints import instance_managed

GW = {"litellm_base_url": "http://gw.invalid:4000", "litellm_api_key": "sk-x"}


@pytest.mark.parametrize("backend", ["keys", "vertex", "litellm"])
@pytest.mark.parametrize("voice", [False, True])
def test_the_api_and_the_operator_entry_points_agree_on_what_is_managed(backend, voice):
    extra = {} if backend == "keys" else {"vertex_project": "p", **GW}
    api = Settings(ai_backend=backend, litellm_elevenlabs_voice=voice, **extra)
    assert api.managed_providers == instance_managed(backend, voice)
    assert api.managed_providers.kinds == instance_managed(backend, voice).kinds
