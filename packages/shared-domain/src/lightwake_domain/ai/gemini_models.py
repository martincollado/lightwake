# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gemini model ids and prices for the Vertex backend (ADR-033).

The prices are estimates for budgeting and the monthly cap, not a quote: Google bills the GCP
project and the in-app cap is the only limit. Edit `PRICES` when Google changes them.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final

DEFAULT_MODEL: Final = "gemini-4-argon"  # chosen in the 2026-11-23 evaluation (ADR-033)
#: Image generation on Vertex (the keys path keeps `GeminiImage.DEFAULT_MODEL`).
#: Nano Banana 3 since 2026-12-10: Vertex serves it only on `global` (404 on `eu`), so the gateway
#: routes it there with no regional fallback.
VERTEX_IMAGE_MODEL: Final = "gemini-nano-banana-3"
#: where a direct Vertex call sends it, whatever `VERTEX_LOCATION` says (a gateway maps its own)
VERTEX_IMAGE_LOCATION: Final = "global"

#: USD per generated image (1K, one image per request), for the estimate the budget, the monthly cap
#: and the Cloud metering are charged on. Must never be below what Google bills.
#: - gemini-3.1-flash-image: measured 2026-11-30 from 3 generations through LiteLLM (1,120 output
#:   tokens each, USD 0.0739 per image), checked against the billing export (SKU "Gemini 3.1 Flash
#:   Image Regional Image Output"). Rounded up to 0.075.
#: - gemini-2.5-flash-image: 1,290 output tokens at USD 30 per 1M (list price), USD 0.039.
#: - gemini-nano-banana-3: NOT yet checked against the billing export. Google's list price (pinned in
#:   the gateway): image output USD 30 per 1M tokens (~1,120 tokens, ~0.034) plus its reasoning,
#:   billed as text output at USD 7.50 per 1M. An A/B through the gateway on 2026-12-10 (two frame
#:   prompts) cost 0.042-0.051 per image with 1,100-2,300 reasoning tokens; 0.06 covers ~3,500.
IMAGE_PRICES: Final[dict[str, Decimal]] = {
    "gemini-nano-banana-3": Decimal("0.06"),
    "gemini-3.1-flash-image": Decimal("0.075"),
    "gemini-2.5-flash-image": Decimal("0.04"),
}


def image_price(model: str) -> Decimal:
    """USD per image; an unknown model costs as the dearest row, so an estimate never comes out low."""
    return IMAGE_PRICES.get(model, max(IMAGE_PRICES.values()))


@dataclass(frozen=True)
class Price:
    """USD per 1M tokens."""

    input: Decimal
    output: Decimal
    cached: Decimal


def _p(inp: str, out: str, cached: str) -> Price:
    return Price(Decimal(inp), Decimal(out), Decimal(cached))


# USD per 1M tokens, global endpoint, from cloud.google.com/vertex-ai/generative-ai/pricing as of
# 2026-11-23. Argon's promo (until 2026-11-30, paid as credits) is ignored: list price.
# `price_for` adds `REGIONAL_MARKUP` on top: these rows are the published global prices.
PRICES: Final[dict[str, Price]] = {
    "gemini-3.8-flash": _p("1.50", "7.50", "0.075"),  # standard price, from 2027-01-01
    "gemini-4-neon": _p("3.00", "15.00", "0.15"),
    "gemini-4-argon": _p("4.00", "20.00", "0.20"),
    "gemini-4-carbon": _p("4.00", "20.00", "0.20"),
    # Output price not published: 7.50 is a conservative guess.  # unverified
    "gemini-4-hydrogen": _p("1.50", "7.50", "0.075"),
}
#: gemini-3.8-flash is cheaper until this date (inclusive); the table above holds the later price.
INTRO_END: Final = date(2026, 12, 31)
INTRO_PRICES: Final[dict[str, Price]] = {"gemini-3.8-flash": _p("0.75", "3.75", "0.0375")}

#: A regional or multi-region endpoint (the gateway calls Vertex at `eu`, so the data stays in the EU)
#: bills every Gemini text SKU 10 % above the global one: "Gemini 4 Argon Regional Text Input" is
#: USD 4.40 per 1M against 4.00 global, output 22.00 against 20.00, cached 0.22 against 0.20 (GCP
#: pricing export, checked 2026-12-02 against the billed usage of the gateway's project). The
#: estimate prices every call at the regional rate: a call to `global` comes out 10 % high, never low.
REGIONAL_MARKUP: Final = Decimal("1.10")


def _regional(p: Price) -> Price:
    return Price(p.input * REGIONAL_MARKUP, p.output * REGIONAL_MARKUP, p.cached * REGIONAL_MARKUP)


def price_for(model: str, on: date | None = None) -> Price:
    """The regional price of a model on a day (`REGIONAL_MARKUP` over the table); an unknown model
    costs as the most expensive row, so an estimate never comes out low."""
    on = on or date.today()
    if model in INTRO_PRICES and on <= INTRO_END:
        return _regional(INTRO_PRICES[model])
    if model in PRICES:
        return _regional(PRICES[model])
    return _regional(max(PRICES.values(), key=lambda p: (p.output, p.input)))


def tokens_cost(
    model: str, input_tokens: int, output_tokens: int, on: date | None = None
) -> Decimal:
    p = price_for(model, on)
    return (Decimal(input_tokens) * p.input + Decimal(output_tokens) * p.output) / 1_000_000
