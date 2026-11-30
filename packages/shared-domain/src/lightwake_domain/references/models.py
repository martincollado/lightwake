# SPDX-License-Identifier: AGPL-3.0-or-later
"""The normalised result every adapter returns, whatever the provider."""

from dataclasses import dataclass, field
import uuid

from lightwake_domain.ai.transport import ProviderError
from lightwake_domain.errors import ValidationError

ORIENTATIONS = ("landscape", "portrait", "square")
COLORS = (
    "red",
    "orange",
    "yellow",
    "green",
    "teal",
    "blue",
    "purple",
    "pink",
    "brown",
    "black",
    "white",
    "gray",
)


class RateLimitedError(ProviderError):
    """The provider answered 429. Not retried: the caller says «limit reached»."""

    code = "rate_limited"


class ProviderBlockedError(ProviderError):
    """An anti-bot wall (Cloudflare challenge) answered instead of the provider's JSON.

    Typical when the instance runs in a datacenter. It is not a key problem and not a crash: the
    search comes back with status `blocked`, and saving from that provider says so.
    """

    code = "provider_blocked"


class ReferencesOfflineError(ValidationError):
    """`references_network_enabled` is off, so nothing can leave this instance."""

    code = "references_offline"


@dataclass(frozen=True)
class License:
    code: str  # cc0, pdm, cc-by, cc-by-sa, cc-by-nc, ..., pexels, unsplash, other
    name: str
    url: str | None = None


@dataclass(frozen=True)
class ReferenceResult:
    provider: str
    id: str
    title: str
    thumb_url: str | None
    preview_url: str | None
    width: int | None
    height: int | None
    author: str
    author_url: str | None
    license: License
    source_url: str  # the original page, always
    attribution: str
    color: str | None = None
    # "copy": the image is downloaded into storage; "link": only the link and thumbnail are kept
    store_policy: str = "copy"
    # Where `save` downloads from (copy) or the image URL that is kept (link). `save` re-resolves
    # the result by id, so a URL sent by the browser is never fetched.
    download_url: str | None = None
    # Set by the workspace's own library, which shows its asset instead of a remote thumbnail.
    asset_id: uuid.UUID | None = None
    # Unsplash: the `download_location` to ping when the photo is used (their guidelines).
    track_url: str | None = None
    tags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SearchPage:
    provider: str
    status: str  # ok | offline | blocked
    items: list[ReferenceResult] = field(default_factory=list)
    page: int = 1
    has_more: bool = False
    total: int | None = None
    # Filters the provider cannot apply (the UI says so instead of pretending).
    ignored_filters: list[str] = field(default_factory=list)
