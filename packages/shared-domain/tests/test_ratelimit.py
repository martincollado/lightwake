# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shared limiter and the client address behind trusted proxies. No database."""

from lightwake_domain.ratelimit import SHARED_KEY, SlidingWindow, client_ip, parse_networks

TRUSTED = parse_networks(None)


def test_client_ip_takes_the_first_untrusted_hop_from_the_right():
    # what the public gateway forwards: anything the client wrote, then the address it saw
    assert client_ip("198.51.100.6, 203.0.113.9", "10.244.1.7", TRUSTED) == "203.0.113.9"
    assert client_ip("203.0.113.9", "10.244.1.7", TRUSTED) == "203.0.113.9"
    # a proxy chain of private hops is walked past
    assert client_ip("203.0.113.9, 10.0.0.5, 172.16.0.2", "127.0.0.1", TRUSTED) == "203.0.113.9"
    # IPv6 too
    assert client_ip("2001:db8::1", "fc00::5", TRUSTED) == "2001:db8::1"


def test_client_ip_without_a_proxy_is_the_peer():
    assert client_ip(None, "203.0.113.4", TRUSTED) == "203.0.113.4"
    # the client may not claim another address when nothing trusted stands in front of it
    assert client_ip("198.51.100.1", "203.0.113.4", TRUSTED) == "203.0.113.4"


def test_no_usable_address_means_the_shared_bucket():
    assert client_ip(None, None, TRUSTED) == SHARED_KEY
    assert client_ip("10.0.0.1", "127.0.0.1", TRUSTED) == SHARED_KEY  # only internal hops
    assert client_ip("203.0.113.9, garbage", "10.0.0.1", TRUSTED) == SHARED_KEY


def test_trusted_proxies_can_be_configured():
    nets = parse_networks("203.0.113.0/24")
    assert client_ip("198.51.100.7, 203.0.113.9", None, nets) == "198.51.100.7"
    assert parse_networks("") == TRUSTED and parse_networks(" , ") == TRUSTED


def test_sliding_window_blocks_then_frees():
    w = SlidingWindow({"b": (2, 10.0)})
    assert w.hit("b", "k", now=0) is None
    assert w.hit("b", "k", now=1) is None
    assert w.hit("b", "k", now=2) == 9  # wait until the first hit leaves the window
    assert w.hit("b", "other", now=2) is None  # keys are independent
    assert w.hit("b", "k", now=10.5) is None
    w.reset()
    assert w.hit("b", "k", now=10.6) is None
