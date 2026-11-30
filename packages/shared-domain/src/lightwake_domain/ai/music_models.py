# SPDX-License-Identifier: AGPL-3.0-or-later
"""Music and sound-effect models and their prices (README phase 5), for budgeting only.

Like `gemini_models`, the prices are estimates for the budget and the monthly cap, not a quote:
the provider bills the account and the real figure is whatever it reports. They are chosen so an
estimate never comes out low. Edit this table when a provider changes its prices.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

#: Vertex AI Lyria 2 (instrumental music, US English prompts, no duration parameter).
LYRIA_MODEL: Final = "lyria-002"
#: Docs say 30 s on the reference page and "maximum audio clip length 32.8 s" on the model page.
LYRIA_CLIP_S: Final = Decimal("30")
LYRIA_CLIP_MAX_S: Final = Decimal("32.8")
#: The docs list `global` on the model page and show `us-central1` in the request sample. Measured
#: 2026-11-24 with project `lightwake`: `us-central1` answered, `global` gave no response within
#: 180 s (httpx error; whether it billed is unknown). So the location is its own setting
#: (`VERTEX_MUSIC_LOCATION`), not `VERTEX_LOCATION`.
LYRIA_DEFAULT_LOCATION: Final = "us-central1"
LYRIA_SOURCE: Final = (
    "https://docs.cloud.google.com/vertex-ai/generative-ai/docs/model-reference/"
    "lyria-music-generation"
)

ELEVENLABS_SFX_MODEL: Final = "eleven_text_to_sound_v2"
ELEVENLABS_MUSIC_MODEL: Final = "music_v1"
SFX_MIN_S: Final = Decimal("0.5")
SFX_MAX_S: Final = Decimal("30")
MUSIC_MIN_S: Final = Decimal("3")
MUSIC_MAX_S: Final = Decimal("600")


@dataclass(frozen=True)
class AudioPrice:
    """USD per second of output (per clip for Lyria), with where it comes from and when."""

    usd_per_second: Decimal
    as_of: str
    source: str
    verified: bool = True


# Lyria 2: "$0.06 per 30 seconds of output music generated" (2026-11-24). Priced per second over
# the longest documented clip (32.8 s) so a clip a little over 30 s never costs more than quoted.
LYRIA_PRICE: Final = AudioPrice(
    Decimal("0.002"),
    "2026-11-24",
    LYRIA_SOURCE,
    verified=False,  # the 32.8 s clip is a reading
)

PRICES: Final[dict[str, AudioPrice]] = {
    # elevenlabs.io/pricing/api lists USD 0.12 per minute for sound effects, but the help centre
    # says 40 credits per second with a set duration. 40 credits/s at about USD 0.0002 a credit
    # (Starter plan) is USD 0.48 per minute: the highest credible figure is used.
    ELEVENLABS_SFX_MODEL: AudioPrice(
        Decimal("0.008"), "2026-11-24", "https://elevenlabs.io/pricing/api", verified=False
    ),
    # The API page lists USD 0.15 per minute; the app's own history is 531 credits for 35 s
    # (about 900 credits a minute, USD 0.18 at Starter's credit price). The higher one is used.
    ELEVENLABS_MUSIC_MODEL: AudioPrice(
        Decimal("0.003"), "2026-11-24", "https://elevenlabs.io/pricing/api", verified=False
    ),
}


def lyria_cost(clips: int = 1) -> Decimal:
    return (LYRIA_PRICE.usd_per_second * LYRIA_CLIP_MAX_S * clips).quantize(Decimal("0.0001"))


def seconds_cost(model: str, seconds: Decimal) -> Decimal:
    """Estimate for `seconds` of output; an unknown model costs as the dearest row."""
    price = PRICES.get(model) or max(PRICES.values(), key=lambda p: p.usd_per_second)
    return (price.usd_per_second * seconds).quantize(Decimal("0.0001"))
