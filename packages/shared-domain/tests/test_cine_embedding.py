# SPDX-License-Identifier: AGPL-3.0-or-later
"""The NumPy E5 encoder against vectors frozen from `transformers` (ADR-030).

Needs the model files (`python -m lightwake_worker.cine_corpus fetch-model`); skipped without them,
so CI without the 470 MB download stays green. The reference values were produced with
transformers 5 + torch on the same revision: mean pooling + L2 norm, max abs diff 1.2e-7.
"""

import numpy as np
import pytest

from lightwake_domain.cine import embedding

pytestmark = pytest.mark.skipif(
    not embedding.model_present(), reason="multilingual-e5-small files not present"
)

FROZEN = {
    ("query", "¿Qué focal uso para un retrato?"): [0.0628, -0.05836, -0.02563, -0.0647, 0.01618],
    ("query", "golden hour lighting for exteriors"): [-0.01571, -0.04753, -0.03176, -0.01952],
    ("passage", "  dos   espacios\n\nsalto\tde línea  "): [0.03725, 0.01731, -0.00301, -0.08821],
}


@pytest.fixture(scope="module")
def embedder() -> embedding.Embedder:
    return embedding.Embedder(verify=False)


@pytest.mark.parametrize(("kind", "text"), list(FROZEN))
def test_matches_the_transformers_reference(embedder, kind, text):
    [vec] = embedder.embed([text], kind=kind)
    assert vec.shape == (embedding.DIMENSIONS,)
    assert abs(float(np.linalg.norm(vec)) - 1.0) < 1e-5
    np.testing.assert_allclose(vec[: len(FROZEN[kind, text])], FROZEN[kind, text], atol=2e-5)


def test_truncates_at_512_tokens(embedder):
    ids = embedder.ids("La regla de los 180 grados mantiene el eje. " * 200, kind="passage")
    assert len(ids) == embedding.MAX_TOKENS


def test_cross_lingual_neighbours(embedder):
    q, es, en, off = embedder.embed(["luz cálida al atardecer"], kind="query") + embedder.embed(
        [
            "La hora dorada da una luz cálida y suave.",
            "Golden hour gives warm, soft light.",
            "El micrófono de corbata se esconde bajo la ropa.",
        ],
        kind="passage",
    )
    assert float(q @ es) > float(q @ off)
    assert float(q @ en) > float(q @ off)
