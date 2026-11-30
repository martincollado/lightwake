# SPDX-License-Identifier: AGPL-3.0-or-later
"""A small in-process sliding-window limiter, and the client address behind trusted proxies.

No Redis and no new dependency (CLAUDE.md). It is per process: with N replicas the real ceiling is
N times the limit. That is the point of it: it stops floods and runaway clients, not a determined
attacker with many addresses (the public gateway has no WAF; see docs/configuration.md).
"""

from collections import deque
from collections.abc import Iterable
import ipaddress
import threading
import time

# Private, loopback and link-local ranges: the load balancer, the gateway pods, Caddy in compose.
DEFAULT_TRUSTED_PROXIES = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "::1/128",
    "fc00::/7",
    "fe80::/10",
)
SHARED_KEY = "-"


def parse_networks(
    raw: str | Iterable[str] | None,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """`TRUSTED_PROXIES` (comma separated CIDRs); empty or None = the private ranges above."""
    items = raw.split(",") if isinstance(raw, str) else list(raw or [])
    items = [i.strip() for i in items if i and i.strip()] or list(DEFAULT_TRUSTED_PROXIES)
    return tuple(ipaddress.ip_network(i, strict=False) for i in items)


def _ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(value.strip().strip("[]"))
    except ValueError:
        return None


def client_ip(
    forwarded_for: str | None,
    peer: str | None,
    trusted: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> str:
    """The client's address: walk `X-Forwarded-For` from the right (each proxy appends the address
    it saw) and take the first one that is not a trusted proxy. Entries to its left were written by
    the client and are ignored, so a forged header cannot pick its own bucket. With no usable
    address the request goes to one shared bucket (`SHARED_KEY`), which throttles itself."""
    hops = [h for h in (forwarded_for or "").split(",") if h.strip()]
    if peer:
        hops.append(peer)
    for raw in reversed(hops):
        ip = _ip(raw)
        if ip is None:
            return SHARED_KEY  # garbage after the last trusted hop: do not guess further left
        if not any(ip in net for net in trusted):
            return str(ip)
    return SHARED_KEY


class SlidingWindow:
    """`limits` maps a bucket name to (hits, window in seconds). `hit` returns None when the
    request may go on, else the seconds to wait (the `Retry-After` value)."""

    def __init__(self, limits: dict[str, tuple[int, float]], max_keys: int = 10_000) -> None:
        self.limits = limits
        self.max_keys = max_keys
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def hit(self, bucket: str, key: str, now: float | None = None) -> int | None:
        limit, window = self.limits[bucket]
        t = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) > self.max_keys:
                for k in [k for k, q in self._hits.items() if not q or t - q[-1] > window]:
                    del self._hits[k]
                if len(self._hits) > self.max_keys:
                    self._hits.clear()  # a flood of distinct keys: start over rather than grow
            q = self._hits.setdefault((bucket, key), deque())
            while q and t - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(window - (t - q[0])) + 1)
            q.append(t)
            return None
