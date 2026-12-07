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
