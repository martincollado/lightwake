# SPDX-License-Identifier: AGPL-3.0-or-later
"""ElevenLabs text-to-speech models (ADR-055): which ones may be asked for, which perform audio
tags, and the price used for the budget.

Audio tags are free-form words in square brackets (`[warmly]`, `[pause]`, `[laughs softly]`) placed
before the words they colour. `eleven_v4` and `eleven_v3` perform them; `eleven_multilingual_v2`
speaks them as words, so for that model they are taken out of the text before it is estimated and
sent (the estimate and the request count the same characters).

The price is an estimate for the budget and the monthly cap, not a quote, chosen so it never comes
out low: the provider (or the LiteLLM gateway, with its own pinned price) reports the real figure.
"""

from dataclasses import dataclass
from decimal import Decimal
import re
from typing import Final

from lightwake_domain.errors import ValidationError


@dataclass(frozen=True)
class VoiceModel:
    id: str
    #: performs `[tags]`; False means they would be read aloud, so they are removed
    audio_tags: bool
    #: USD per 1000 characters sent (budget estimate)
    usd_per_1k_chars: Decimal = Decimal("0.18")


DEFAULT_MODEL: Final = "eleven_multilingual_v2"

MODELS: Final[dict[str, VoiceModel]] = {
    m.id: m
    for m in (
        VoiceModel("eleven_multilingual_v2", audio_tags=False),
        VoiceModel("eleven_v3", audio_tags=True),
        VoiceModel("eleven_v4", audio_tags=True),
    )
}

#: A bracketed tag: starts with a letter, words, spaces, commas, apostrophes and hyphens, at most
#: 48 characters. SSML `<break>` is left alone (it is not bracketed).
_TAG: Final = re.compile(r"\[[^\W\d_][\w ,'\-]{0,47}\]")
_SPACES: Final = re.compile(r"[ \t]{2,}")


def model(model_id: object) -> VoiceModel:
    """The model asked for (the default when none), or ValidationError naming the allowed ones."""
    if model_id is None:
        model_id = DEFAULT_MODEL
    found = MODELS.get(model_id) if isinstance(model_id, str) else None
    if found is None:
        raise ValidationError(
            "unknown voice model", model=str(model_id)[:64], allowed=sorted(MODELS)
        )
    return found


def has_tags(text: str) -> bool:
    return _TAG.search(text) is not None


def spoken_text(text: str, voice_model: VoiceModel) -> str:
    """The text as it is sent: unchanged for a model that performs tags; without them (and without
    the double spaces they leave) for one that would read them aloud."""
    if voice_model.audio_tags:
        return text.strip()
    stripped = _TAG.sub("", text)
    lines = (_SPACES.sub(" ", line).strip() for line in stripped.splitlines())
    return "\n".join(line for line in lines if line).strip()
