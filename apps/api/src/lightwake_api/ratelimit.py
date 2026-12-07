# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API's limits on its unauthenticated endpoints (share links, the internal admission check).

The limiter is `lightwake_domain.ratelimit` (shared with the MCP). It is per process, so with N API replicas the real
ceiling is N times the limit: fine for a handful of client links, and the token itself carries 256
bits of entropy, so this is about abuse and runaway pages, not about guessing.

Keys are NOT client addresses: behind the web proxy every request comes from one address, so an
address bucket would throttle every client at once. Valid links are limited per link (a hash of
the token, never the token); unknown or malformed tokens all share one bucket, so a guessing run
throttles itself without touching real clients.
"""

from fastapi import HTTPException

from lightwake_domain.ratelimit import SlidingWindow

# bucket -> (hits, window in seconds)
LIMITS: dict[str, tuple[int, float]] = {
    "view": (120, 60.0),  # the page and its data
    "frame": (600, 60.0),  # one image per shot, loaded together
    "mark": (30, 60.0),  # favourites and comments
    "invalid": (30, 60.0),  # unknown, malformed, private or revoked tokens, all together
    "admission": (300, 60.0),  # the web asking "may this email get a login?" (internal)
    "mail_render": (300, 60.0),  # the web asking for the sign-in mail's body (internal)
    # Per person (workspace + user), not per address: the clipper and the phone queue captures and
    # replay them in bursts (ADR-044). 429 + Retry-After tells the client when to resume.
    "capture": (60, 60.0),
    "capture_targets": (60, 60.0),
    # The native app (ADR-049), per person too. Reads are more frequent than captures (lists,
    # pull to refresh); writes, sketch saves and photo uploads are capped like a capture.
    "mobile_read": (120, 60.0),
    "mobile_write": (60, 60.0),
    "mobile_photo": (30, 60.0),
    "space_key": (30, 60.0),  # a space key (F5b), per key: a brief is a person's shoot, not a feed
    "space_key_invalid": (30, 60.0),  # unknown or revoked keys, all together
    "mobile_image": (600, 60.0),  # a list of shots loads one image each, like the share page
    # Per workspace (not per person: the owner is who may do either). Pasting a provider key and
    # testing one (a real call to the provider) are rare, deliberate acts: the cap bounds repeated
    # attempts and the calls they make to the provider. Like every bucket here the counters live in
    # the memory of one process: the cap is per replica, so N replicas allow up to N times as many.
    "credential_write": (10, 3600.0),
    "credential_test": (10, 3600.0),
}

_window = SlidingWindow(LIMITS)


def reset() -> None:
    _window.reset()


def hit(bucket: str, key: str, now: float | None = None) -> None:
    """Counts one request; raises 429 with `Retry-After` when the bucket is full."""
    retry = _window.hit(bucket, key, now)
    if retry is not None:
        raise HTTPException(
            status_code=429,
            detail="too many requests",
            headers={"Retry-After": str(retry)},
        )
