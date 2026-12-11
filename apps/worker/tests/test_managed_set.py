# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker computes what the instance serves with the same function as the API and the operator
entry points (`ai.endpoints.instance_managed`, ADR-055)."""

import pytest

from lightwake_domain.ai.endpoints import instance_managed
from lightwake_worker.settings import Settings

GW = {"litellm_base_url": "http://gw.invalid:4000", "litellm_api_key": "sk-x"}


@pytest.mark.parametrize("backend", ["keys", "vertex", "litellm"])
@pytest.mark.parametrize("voice", [False, True])
def test_the_worker_serves_what_the_operator_entry_points_assume(backend, voice):
    extra = {} if backend == "keys" else {"vertex_project": "p", **GW}
    worker = Settings(ai_backend=backend, litellm_elevenlabs_voice=voice, **extra)
    assert worker.managed_providers == instance_managed(backend, voice)
    assert worker.managed_providers.kinds == instance_managed(backend, voice).kinds
