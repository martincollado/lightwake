# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec-sheet researchers (ADR-031 §6 bis): a model with web search finds one gear model's data.

`SpecsResearcher` is the seam. `AnthropicSpecsResearcher` uses the Messages API with the web search
server tool (basic variant, called directly: no dynamic filtering, so no code execution);
`GeminiSpecsResearcher` uses generateContent with Google Search grounding. Both go through the
domain `Transport`, so tests inject a fake transport or `FakeSpecsResearcher` and never reach the
network. The researcher returns raw JSON text + the sources the provider really retrieved; what is
official and what is valid is decided by `gear_enrich`, not by the model.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
import json
import re
from typing import Any, Final, Protocol

from lightwake_domain import gear_enrich
from lightwake_domain.ai import gemini_models
from lightwake_domain.ai.endpoints import GeminiEndpoint, VertexConfig, gemini_endpoint
from lightwake_domain.ai.generators import Estimate, GenerationResult
from lightwake_domain.ai.transport import HttpRequest, ProviderError, Transport
from lightwake_domain.ai.vocabulary import API_URL, API_VERSION, DEFAULT_MODEL
from lightwake_domain.errors import ValidationError

KIND: Final = "gear_specs"
WEB_SEARCH_TOOL: Final = "web_search_20250305"  # basic search, called directly (no code execution)
MAX_PAUSE_CONTINUATIONS: Final = 3
GEMINI_DEFAULT_MODEL: Final = "gemini-2.5-flash"
REQUEST_TIMEOUT_S: Final = 180.0


@dataclass(frozen=True)
class ResearchResult:
    fields_json: str
    sources: list[dict[str, str]] = field(default_factory=list)
    actual_cost: Decimal | None = None
    model: str | None = None


class SpecsResearcher(Protocol):
    provider: str
    kind: str
    model: str

    def estimate(self, params: dict[str, Any]) -> Estimate: ...

    async def research(self, query: str, category: str | None, mode: str) -> ResearchResult: ...

    async def generate(self, params: dict[str, Any]) -> GenerationResult: ...


#: (provider, api key or None for estimate-only) -> researcher. Tests inject a fake one.
SpecsResearcherFactory = Callable[[str, str | None], SpecsResearcher]


class _Base:
    """Gives every researcher the `Generator` surface `generations.budget` needs."""

    provider: str
    model: str
    kind = KIND

    def _price_model(self) -> str | None:
        return None

    def estimate(self, params: dict[str, Any]) -> Estimate:
        return Estimate(
            cost=gear_enrich.estimate(self.provider, self._price_model()),
            detail={"mode": params.get("mode", "specs"), "provider": self.provider},
        )

    async def research(self, query: str, category: str | None, mode: str) -> ResearchResult:
        raise NotImplementedError

    async def generate(self, params: dict[str, Any]) -> GenerationResult:
        r = await self.research(
            str(params.get("query", "")), params.get("category"), str(params.get("mode", "specs"))
        )
        return GenerationResult(
            content=r.fields_json.encode(),
            mime="application/json",
            external_ids={"sources": r.sources},
            actual_cost=r.actual_cost,
            model=r.model,
        )


def _check(query: str, mode: str) -> None:
    if not query.strip():
        raise ValidationError("a query is required")
    if mode not in gear_enrich.MODES:
        raise ValidationError("unknown mode", mode=mode)


class AnthropicSpecsResearcher(_Base):
    provider = "anthropic"

    def __init__(
        self,
        api_key: str,
        transport: Transport,
        model: str = DEFAULT_MODEL,
        max_searches: int = gear_enrich.ANTHROPIC_MAX_SEARCHES,
    ) -> None:
        self._api_key = api_key
        self._transport = transport
        self.model = model
        self.max_searches = max_searches

    def build_request(self, messages: list[dict[str, Any]]) -> HttpRequest:
        return HttpRequest(
            method="POST",
            url=API_URL,
            headers={
                "x-api-key": self._api_key,
                "anthropic-version": API_VERSION,
                "content-type": "application/json",
            },
            json_body={
                "model": self.model,
                "max_tokens": 4096,
                "system": gear_enrich.SYSTEM_PROMPT,
                "tools": [
                    {"type": WEB_SEARCH_TOOL, "name": "web_search", "max_uses": self.max_searches}
                ],
                "tool_choice": {"type": "auto"},
                "messages": messages,
            },
            timeout_s=REQUEST_TIMEOUT_S,
        )

    async def research(self, query: str, category: str | None, mode: str) -> ResearchResult:
        _check(query, mode)
        messages: list[dict[str, Any]] = [
            {"role": "user", "content": gear_enrich.build_prompt(query, category, mode)}
        ]
        texts: list[str] = []
        sources: dict[str, str] = {}
        tokens_in = tokens_out = searches = 0
        for _ in range(MAX_PAUSE_CONTINUATIONS + 1):
            response = await self._transport(self.build_request(messages))
            if not response.ok:
                raise ProviderError("spec search provider error", status=response.status)
            body = response.json()
            usage = body.get("usage") or {}
            tokens_in += int(usage.get("input_tokens") or 0) + int(
                usage.get("cache_creation_input_tokens") or 0
            )
            tokens_out += int(usage.get("output_tokens") or 0)
            searches += int((usage.get("server_tool_use") or {}).get("web_search_requests") or 0)
            if body.get("stop_reason") == "refusal":
                raise ProviderError("the model declined the request")
            content = body.get("content") or []
            texts = []  # only the final turn's text is the answer
            for block in content:
                kind = block.get("type")
                if kind == "text":
                    texts.append(block.get("text", ""))
                    for cite in block.get("citations") or []:
                        if cite.get("url"):
                            sources.setdefault(cite["url"], str(cite.get("title") or ""))
                elif kind == "web_search_tool_result" and isinstance(block.get("content"), list):
                    for hit in block["content"]:  # an error is an object, not a list: skipped
                        if hit.get("url"):
                            sources.setdefault(hit["url"], str(hit.get("title") or ""))
            if body.get("stop_reason") != "pause_turn":
                break
            messages.append({"role": "assistant", "content": content})
        else:
            raise ProviderError("the search did not finish")
        answer = "".join(texts).strip()
        if not answer:
            raise ProviderError("the provider returned no answer")
        cost = (
            tokens_cost(tokens_in, tokens_out, "anthropic")
            + searches * gear_enrich.ANTHROPIC_SEARCH_USD
        )
        return ResearchResult(
            fields_json=answer,
            sources=[{"url": u, "title": t} for u, t in sources.items()],
            actual_cost=cost.quantize(Decimal("0.0001")),
            model=self.model,
        )


def tokens_cost(tokens_in: int, tokens_out: int, provider: str) -> Decimal:
    if provider == "anthropic":
        return gear_enrich.tokens_cost(
            tokens_in,
            tokens_out,
            gear_enrich.ANTHROPIC_IN_USD_PER_M,
            gear_enrich.ANTHROPIC_OUT_USD_PER_M,
        )
    return gear_enrich.tokens_cost(
        tokens_in, tokens_out, gear_enrich.GEMINI_IN_USD_PER_M, gear_enrich.GEMINI_OUT_USD_PER_M
    )


#: Google Search grounding hands out opaque redirect links instead of the page itself.
_REDIRECT: Final = re.compile(
    r"https://vertexaisearch\.cloud\.google\.com/grounding-api-redirect/[A-Za-z0-9_\-=%.]+"
)
REDIRECT_TIMEOUT_S: Final = 10.0


class GeminiSpecsResearcher(_Base):
    provider = "gemini"

    def __init__(
        self,
        api_key: str,
        transport: Transport,
        model: str = GEMINI_DEFAULT_MODEL,
        endpoint: GeminiEndpoint | None = None,
    ) -> None:
        self._endpoint = endpoint or GeminiEndpoint(api_key)
        # unbound: resolving a grounding redirect must never carry the Vertex bearer token
        self._raw_transport = transport
        self._transport = self._endpoint.bind(transport)
        self.model = model

    def _price_model(self) -> str | None:
        """Vertex models (or any model in the table) are priced from the table; the keys path with
        its default model keeps the `gear_enrich` constants."""
        if self._endpoint.vertex is not None or self.model in gemini_models.PRICES:
            return self.model
        return None

    def build_request(self, query: str, category: str | None, mode: str) -> HttpRequest:
        return self._endpoint.request(
            self.model,
            {
                "systemInstruction": {"parts": [{"text": gear_enrich.SYSTEM_PROMPT}]},
                "contents": [
                    {
                        "role": "user",
                        "parts": [{"text": gear_enrich.build_prompt(query, category, mode)}],
                    }
                ],
                # grounding and a JSON response mime type cannot be combined: the JSON is parsed
                "tools": [{"google_search": {}}],
                "generationConfig": {"maxOutputTokens": 4096},
            },
            timeout_s=REQUEST_TIMEOUT_S,
        )

    async def research(self, query: str, category: str | None, mode: str) -> ResearchResult:
        _check(query, mode)
        response = await self._transport(self.build_request(query, category, mode))
        if not response.ok:
            raise ProviderError("spec search provider error", status=response.status)
        body = response.json()
        candidates = body.get("candidates") or []
        if not candidates:
            raise ProviderError("the provider returned no answer")
        cand = candidates[0]
        text = "".join(
            p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if p.get("text")
        ).strip()
        if not text:
            raise ProviderError("the provider returned no answer")
        grounding = cand.get("groundingMetadata") or {}
        sources: dict[str, str] = {}
        for chunk in grounding.get("groundingChunks") or []:
            web = chunk.get("web") or {}
            if web.get("uri"):
                sources.setdefault(web["uri"], str(web.get("title") or ""))
        usage = body.get("usageMetadata") or {}
        tokens_in = int(usage.get("promptTokenCount") or 0)
        tokens_out = int(usage.get("candidatesTokenCount") or 0) + int(
            usage.get("thoughtsTokenCount") or 0
        )
        if self._price_model():
            cost = gemini_models.tokens_cost(self.model, tokens_in, tokens_out)
        else:
            cost = tokens_cost(tokens_in, tokens_out, "gemini")
        if grounding.get("webSearchQueries"):
            cost += gear_enrich.GEMINI_GROUNDED_PROMPT_USD
        real = await self._resolve_redirects({*sources, *_REDIRECT.findall(text)})
        for redirect, url in real.items():
            text = text.replace(redirect, url)
        sources = {real.get(u, u): t for u, t in sources.items()}
        return ResearchResult(
            fields_json=text,
            sources=[{"url": u, "title": t} for u, t in sources.items()],
            actual_cost=cost.quantize(Decimal("0.0001")),
            model=self.model,
        )

    async def _resolve_redirects(self, urls: set[str]) -> dict[str, str]:
        """Grounding redirect -> the real page (its `Location`), so a source can be read and
        judged official or not. Unresolved links stay as they are; nothing here raises."""
        found: dict[str, str] = {}
        for url in sorted(u for u in urls if _REDIRECT.fullmatch(u)):
            try:
                response = await self._raw_transport(
                    HttpRequest(method="GET", url=url, timeout_s=REDIRECT_TIMEOUT_S)
                )
            except ProviderError:
                continue
            location = next((v for k, v in response.headers.items() if k.lower() == "location"), "")
            if 300 <= response.status < 400 and location.startswith("https://"):
                found[url] = location
        return found


class FakeSpecsResearcher(_Base):
    """Offline and deterministic: answers with the `sheet` it was built with (a dict shaped like the
    model's JSON) and the URLs found in it as the retrieved sources."""

    def __init__(
        self,
        sheet: dict[str, Any] | str | None = None,
        provider: str = "anthropic",
        cost: Decimal = Decimal("0.0900"),
        fail: bool = False,
    ) -> None:
        self.provider, self.model = provider, "fake-1"
        self.sheet, self.cost, self.fail = sheet, cost, fail
        self.calls = 0
        self.queries: list[tuple[str, str | None, str]] = []

    async def research(self, query: str, category: str | None, mode: str) -> ResearchResult:
        self.calls += 1
        self.queries.append((query, category, mode))
        if self.fail:
            raise ProviderError("fake provider failure")
        sheet = self.sheet if self.sheet is not None else {"fields": {}}
        text = sheet if isinstance(sheet, str) else json.dumps(sheet)
        urls: list[str] = []
        if isinstance(sheet, dict):
            for entry in (sheet.get("fields") or {}).values():
                url = entry.get("source_url") if isinstance(entry, dict) else None
                if url and url not in urls:
                    urls.append(url)
        return ResearchResult(
            fields_json=text,
            sources=[{"url": u, "title": u} for u in urls],
            actual_cost=self.cost,
            model=self.model,
        )


def default_researcher(
    provider: str,
    api_key: str | None,
    transport: Transport,
    vertex: VertexConfig | None = None,
    gemini_model: str | None = None,
) -> AnthropicSpecsResearcher | GeminiSpecsResearcher:
    """The adapter for a provider; `api_key` None is for estimate-only use (or Vertex, which has no
    key: `vertex` sends Gemini through Vertex AI, ADR-033). Claude has no Vertex path."""
    if provider == "anthropic":
        return AnthropicSpecsResearcher(api_key or "", transport)
    if provider == "gemini":
        return GeminiSpecsResearcher(
            api_key or "",
            transport,
            model=gemini_model or (gemini_models.DEFAULT_MODEL if vertex else GEMINI_DEFAULT_MODEL),
            endpoint=gemini_endpoint(api_key, vertex),
        )
    raise ValidationError("no spec search for this provider", provider=provider)
