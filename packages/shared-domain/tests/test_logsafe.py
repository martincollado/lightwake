# SPDX-License-Identifier: AGPL-3.0-or-later
"""Credential censorship (`lightwake_domain.logsafe`) and the strict start-up check."""

import logging

from pydantic import SecretStr
import pytest

from lightwake_domain import logsafe, secrets_policy

ANTHROPIC = "sk-ant-api03-ZQ7K2WX9PL4MN8RT5VB1cd34"
GEMINI = (
    "AIza" + "SyD-9tSrke72PouQMnMX-a7eZSW0jkFMBWY"
)  # split: not a literal key for secret scanners
BEARER = "Bearer eyJhbGciOiJIUzI1NiJ9.payload.signature1234"


@pytest.fixture(autouse=True)
def _no_registry():
    logsafe.forget_secrets()
    yield
    logsafe.forget_secrets()


def test_prefixes_are_kept_short_and_only_the_last_four_remain():
    out = logsafe.redact(f"calling with {ANTHROPIC} now")
    assert out == "calling with sk-ant-…cd34 now"
    assert ANTHROPIC[:8] not in out
    assert logsafe.redact(f"key {GEMINI}") == "key AIza…BWY".replace("BWY", GEMINI[-4:])
    assert logsafe.redact(f"Authorization: {BEARER}") == "Authorization: Bearer …1234"
    assert logsafe.redact("token rdj_abcdefghijklmnop0123") == "token rdj_…0123"
    assert logsafe.redact("lws_abcdefghijklmnop0123") == "lws_…0123"


def test_url_parameters_lose_their_value():
    url = "GET https://api.example.test/v1/forecast?lat=1&apikey=abcdef0123456789abcdef&units=si"
    out = logsafe.redact(url)
    assert "abcdef0123456789abcdef" not in out
    assert out.startswith("GET https://api.example.test/v1/forecast?lat=1&apikey=…cdef&units=si")
    assert "key=…" in logsafe.redact("https://x.test/?key=0123456789abcdefghij")
    assert logsafe.redact('{"api_key": "plainsecretvalue12"}') == '{"api_key": "…"}'
    assert logsafe.redact("password=hunter2hunter2") == "password=…"


def test_redaction_is_idempotent_and_leaves_normal_text_alone():
    once = logsafe.redact(f"{ANTHROPIC} {BEARER} ?apikey=0123456789abcdef0123")
    assert logsafe.redact(once) == once
    text = (
        "job 4 done in 120 ms; max_tokens=4096; sk is short; key=1; "
        "task_notification_cleanup_failed; disk-usage-report-2026-12-05; ask_for_review_please_now; "
        "Basic authentication required; Bearer authentication is missing; "
        "see https://h.test/disk-usage-report-2026-12-05"
    )
    assert logsafe.redact(text) == text
    assert logsafe.redact("") == ""


def test_a_key_without_a_recognisable_shape_is_found_by_value_once_registered():
    pexels = "563492ad6f91700001000001a1b2c3d4e5f60718293a4b5c6d7e8f90"
    assert logsafe.redact(f"failed for {pexels}") == f"failed for {pexels}"
    logsafe.register_secret(pexels)
    out = logsafe.redact(f"failed for {pexels}")
    assert pexels not in out and pexels[:8] not in out and out.endswith(pexels[-4:])
    logsafe.register_secret("short")  # too short to be worth matching: ignored
    assert logsafe.redact("a short one") == "a short one"


def test_the_structlog_processor_masks_by_field_name_and_by_value_recursively():
    event = {
        "event": f"started with {ANTHROPIC}",
        "api_key": "whatever-it-is",
        "Authorization": "Bearer abc",
        "headers": {"x-api-key": "v" * 30, "accept": "json"},
        "tokens_used": 1200,
        "max_tokens": None,
        "credential": b"bytes",
        "items": [f"https://h.test/?token={GEMINI}", "plain"],
        "provider": "anthropic",
    }
    out = logsafe.censor(None, "info", event)
    assert out["api_key"] == out["Authorization"] == out["credential"] == "[redacted]"
    assert out["headers"] == {"x-api-key": "[redacted]", "accept": "json"}
    assert out["tokens_used"] == 1200 and out["max_tokens"] is None
    assert out["provider"] == "anthropic"
    assert ANTHROPIC not in str(out) and GEMINI not in str(out)


def test_the_logging_filter_censors_message_arguments_and_tracebacks(caplog):
    logsafe.install()
    logger = logging.getLogger("lightwake.test.logsafe")
    with caplog.at_level(logging.INFO, logger="lightwake.test.logsafe"):
        logger.info('HTTP Request: GET https://h.test/v1?apikey=%s "200 OK"', ANTHROPIC)
        try:
            raise RuntimeError(f"upstream refused {ANTHROPIC}")
        except RuntimeError:
            logger.exception("boom")
    text = caplog.text
    assert ANTHROPIC not in text and ANTHROPIC[:8] not in text
    assert "apikey=…cd34" in text and "upstream refused sk-ant-…cd34" in text


def test_last4_is_only_shown_for_long_keys():
    assert logsafe.last4("x" * 19) == "****"
    assert logsafe.last4("a" * 16 + "wxyz") == "wxyz"


def test_start_up_check_is_strict_outside_development_only():
    good = SecretStr("g" * 48)
    none = SecretStr("")
    ring = secrets_policy.check_secrets_key(good, none, environment="pro")
    assert ring.current == "g" * 48 and ring.previous == ""
    for env in ("pro", "stg", "production", "Staging"):
        for bad in ("", "short-key", "dev-secrets-key-change-me", "change-me" + "x" * 40):
            with pytest.raises(ValueError, match="SECRETS_KEY"):
                secrets_policy.check_secrets_key(SecretStr(bad), none, environment=env)
    # development and an unset environment only warn
    for env in ("", "dev", "LOCAL", "test"):
        secrets_policy.check_secrets_key(SecretStr("short"), none, environment=env)
    # the key being rotated away may be as weak as it was: it only warns, in every environment
    for weak in ("short", "dev-secrets-key-change-me"):
        ring = secrets_policy.check_secrets_key(good, SecretStr(weak), environment="pro")
        assert ring.previous == weak
    secrets_policy.check_secrets_key(good, good, environment="pro")
    ring = secrets_policy.check_secrets_key(good, SecretStr("o" * 40), environment="pro")
    assert ring.previous == "o" * 40
    assert "o" * 40 not in repr(ring) and "g" * 48 not in repr(ring)


def test_a_field_named_exactly_key_is_censored_but_its_relatives_are_not():
    out = logsafe.censor(
        None,
        "info",
        {"key": "0123456789abcdef", "key_id": "k-123", "prefix": "sk-ant-", "last4": "1234"},
    )
    assert out == {"key": "[redacted]", "key_id": "k-123", "prefix": "sk-ant-", "last4": "1234"}


def test_a_bearer_token_without_a_digit_is_masked_and_a_word_is_not():
    token = "abcdefghijklmnopqrstuvwxyz"
    assert token not in logsafe.redact(f"Authorization: Bearer {token}")
    assert logsafe.redact("Bearer authentication is missing") == "Bearer authentication is missing"


def test_extra_fields_of_a_log_record_are_censored(caplog):
    logsafe.install()
    with caplog.at_level(logging.INFO):
        logging.getLogger("lightwake.test").info(
            "called", extra={"api_key": "plain-secret-value-1", "url": f"x?apikey={ANTHROPIC}"}
        )
    record = next(r for r in caplog.records if r.getMessage() == "called")
    assert record.api_key == "[redacted]"  # ty: ignore[unresolved-attribute]
    assert ANTHROPIC not in record.url  # ty: ignore[unresolved-attribute]


# ── the registry cannot be poisoned or flooded ────────────────────────────────


def test_a_candidate_under_test_is_masked_in_its_own_context_only():
    text = "ProviderError: provider unreachable"
    assert logsafe.redact(text) == text
    with logsafe.scoped_secret(text):
        assert "unreachable" not in logsafe.redact(text)
    assert logsafe.redact(text) == text  # nothing was left behind


def test_registry_entries_need_twenty_characters():
    assert logsafe._KNOWN_MIN_LEN >= 20
    logsafe.register_secret("a" * 19)
    assert "a" * 19 in logsafe.redact("x " + "a" * 19)
    logsafe.register_secret("b" * 20)
    assert "b" * 20 not in logsafe.redact("x " + "b" * 20)


def test_flooding_the_registry_does_not_evict_a_real_key_before_thousands_of_entries():
    real = "563492ad6f91700001000001a1b2c3d4e5f60718293a4b5c6d7e8f90"
    logsafe.register_secret(real)
    for i in range(1000):  # far more than the old cap of 256
        logsafe.register_secret(f"flood-entry-{i:08d}-xxxxxxxxxxxx")
    assert real not in logsafe.redact(f"leak {real}")
    assert logsafe._KNOWN_MAX >= 4096


def test_only_key_shaped_values_are_registered():
    for prose in (
        "ProviderError: provider unreachable",
        "a long sentence with spaces in it, twenty-plus",
        '"quoted":value-that-is-long-enough',
    ):
        logsafe.register_secret(prose)
        assert logsafe.redact(prose) == prose
    token = "AbCdEfGhIjKlMnOpQrSt0123456789"
    logsafe.register_secret(token)
    assert token not in logsafe.redact(f"x {token} y")
    # a longer entry is replaced before a shorter one it contains
    logsafe.register_secret(token + "tail" + "9" * 10)
    assert logsafe.redact(f"y {token}tail{'9' * 10}") == f"y …{'9' * 4}"
    logsafe.forget_secrets()
    assert logsafe.redact(f"x {token} y") == f"x {token} y"


def test_the_scoped_secret_is_per_context_and_ends_with_the_block():
    import contextvars

    candidate = "0123456789abcdef0123456789abcdef"
    other = contextvars.copy_context()
    with logsafe.scoped_secret(candidate):
        assert candidate not in logsafe.redact(f"echoed {candidate}")
        # a context that did not inherit the value (another request) sees the text as it is
        assert other.run(logsafe.redact, f"echoed {candidate}") == f"echoed {candidate}"
    assert logsafe.redact(f"echoed {candidate}") == f"echoed {candidate}"
    assert candidate not in logsafe.redact(f"echoed {candidate}", also=(candidate,))


# ── values that are not strings ──────────────────────────────────────────────


def test_an_exception_in_an_event_is_censored_before_the_renderer_prints_it():
    out = logsafe.censor(None, "error", {"event": "x", "error": ValueError(f"bad {ANTHROPIC}")})
    assert isinstance(out["error"], str)
    assert out["error"] == "ValueError: bad sk-ant-…cd34"
    assert ANTHROPIC not in str(out)


def test_bytes_sets_and_namedtuples_are_censored_and_never_raise():
    from collections import namedtuple
    import json

    Pair = namedtuple("Pair", "a b")
    event = {
        "event": "x",
        "raw": ANTHROPIC.encode(),
        "ba": bytearray(f"k {ANTHROPIC}".encode()),
        "seen": {ANTHROPIC, "ok"},
        "frozen": frozenset({f"Bearer {'z' * 24}"}),
        "pair": Pair(ANTHROPIC, 1),
        "nested": [(ANTHROPIC,), {"k": {ANTHROPIC}}],
        "obj": object(),
    }
    out = logsafe.censor(None, "info", event)
    assert ANTHROPIC not in str(out) and "z" * 24 not in str(out)
    assert out["pair"] == ("sk-ant-…cd34", 1)
    assert sorted(out["seen"]) == ["ok", "sk-ant-…cd34"]
    assert out["raw"] == "sk-ant-…cd34"
    json.dumps(out, default=str)
    # data that is not text stays as it is
    import datetime as dt
    from decimal import Decimal
    import uuid

    keep = {"n": 3, "f": 1.5, "b": True, "none": None, "d": Decimal(1), "u": uuid.uuid4()}
    keep["t"] = dt.datetime.now(dt.UTC)
    assert logsafe.censor(None, "info", keep) == keep


def test_the_processor_never_raises():
    class Hostile:
        def __str__(self) -> str:
            raise RuntimeError("no")

    cyclic: list = []
    cyclic.append(cyclic)
    out = logsafe.censor(None, "info", {"event": "x", "h": Hostile(), "c": cyclic, "ok": "fine"})
    assert out["h"] == "[redacted]" and out["c"] == "[redacted]" and out["ok"] == "fine"


# ── more shapes ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("xi-api-key: 0123456789abcdef0123456789abcdef", "0123456789abcdef0123456789abcdef"),
        ("x-goog-api-key: 0123456789abcdef0123456789abcdef", "0123456789abcdef0123456789abcdef"),
        ("{'xi-api-key': 'f00dfeedf00dfeedf00dfeedf00dfeed'}", "f00dfeedf00dfeedf00dfeed"),
        ("Authorization: token abcdefghijklmnop0123", "abcdefghijklmnop0123"),
        ("Authorization: 563492ad6f91700001000001a1b2c3d4", "563492ad6f91700001000001a1b2c3d4"),
        ("Authorization: Basic dXNlcjpwYXNzd29yZDEyMzQ1Ng==", "dXNlcjpwYXNzd29yZDEyMzQ1Ng"),
        ("sent Api-Key 0123456789abcdef0123456789abcdef", "0123456789abcdef0123456789abcdef"),
        ("Authorization: Client-ID 0a1b2c3d4e5f60718293a4b5c6d7", "0a1b2c3d4e5f60718293a4b5c6d7"),
        ("sent Client-ID 0a1b2c3d4e5f60718293a4b5c6d7e8f9", "0a1b2c3d4e5f60718293a4b5c6d7e8f9"),
        ("GET https://deploy:s3cr3tPassw0rd@git.example.test/x.git", "s3cr3tPassw0rd"),
        ("postgresql://u:pw-long-enough@db:5432/x", "pw-long-enough"),
        ("replicate r8_" + "abcdEFGH0123" * 3, "abcdEFGH0123"),
        ("token ghp_" + "abcdEFGH0123" * 3, "abcdEFGH0123"),
        ("token github_pat_" + "abcdEFGH0123" * 3, "abcdEFGH0123"),
    ],
)
def test_more_credential_shapes_are_masked(text, secret):
    out = logsafe.redact(text)
    assert secret not in out, out
    assert logsafe.redact(out) == out  # idempotent
    assert "…" in out


def test_the_new_shapes_keep_the_names_and_leave_prose_alone():
    assert logsafe.redact("Authorization: Bearer abc") == "Authorization: Bearer abc"
    assert logsafe.redact("the Api-Key authentication-methods page") == (
        "the Api-Key authentication-methods page"
    )
    assert logsafe.redact("https://user@host.test/x and http://h.test:8080/p") == (
        "https://user@host.test/x and http://h.test:8080/p"
    )
    assert logsafe.redact("Authorization: token abcdefghijklmnop0123").startswith(
        "Authorization: token …"
    )
    assert logsafe.redact("xi-api-key: 0123456789abcdef0123456789abcdef").startswith(
        "xi-api-key: …"
    )


def test_the_patterns_stay_linear_on_adversarial_input():

    blocks = [
        "a" * 100_000,
        "authorization: " + " " * 100_000,
        "authorization: bearer " + " " * 100_000 + "x",
        "authorization: " * 6_000,
        "authorization:" + "a" * 100_000,
        "Api-Key " + "-" * 100_000,
        "Client-ID " * 10_000,
        "https://" + "a:" * 50_000,
        "a://" * 25_000,
        ("a" * 15 + "://" + "u" * 100 + ":") * 800,
        "http://" + "u" * 100_000 + ":",
        "xi-api-key:" + "9" * 100_000,
        "xi-api-key " * 9_000,
        "ghp_" + "_" * 100_000,
        "github_pat_" + "a" * 100_000,
        "key=" * 25_000,
        "Bearer " + "." * 100_000,
        "sk-" + "a" * 100_000,
    ]
    for text in blocks:
        best = min(_timed(text) for _ in range(3))  # best of three: a busy CI box is not a regex
        assert best < 0.05, (text[:30], best)


def _timed(text: str) -> float:
    import time

    start = time.perf_counter()
    logsafe.redact(text)
    return time.perf_counter() - start
