# SPDX-License-Identifier: AGPL-3.0-or-later
"""Telling a guardrail's refusal from its failure from any other provider error."""

from pydantic_ai.exceptions import ModelHTTPError

from lightwake_domain.ai import guardrails

BLOCK = {
    "error": {
        "message": "Content blocked: aws_access_key pattern detected",
        "provider_specific_fields": {
            "pattern": "aws_access_key",
            "guardrail_name": "lightwake-secrets-block",
            "guardrail_mode": "pre_call",
        },
    }
}


def error(status: int, body) -> ModelHTTPError:
    return ModelHTTPError(status_code=status, model_name="m", body=body)


def test_a_400_that_names_a_guardrail_is_a_refusal_and_says_only_a_coarse_why():
    exc = error(400, BLOCK)
    assert guardrails.blocked(exc) and not guardrails.failed(exc)
    assert guardrails.reason(exc) == "secrets"
    other = error(400, {"error": {"message": "Violated guardrail policy: prompt injection"}})
    assert guardrails.blocked(other) and guardrails.reason(other) == "other"


def test_a_server_error_that_names_a_guardrail_is_a_failure_to_check_not_a_refusal():
    exc = error(503, {"error": {"message": "Guardrail lightwake-pii-ids failed to run"}})
    assert guardrails.failed(exc) and not guardrails.blocked(exc)


def test_anything_else_stays_a_plain_provider_error():
    for exc in (
        error(400, "bad schema"),
        error(503, "upstream down"),
        error(429, "guardrail mentioned but rate limited"),
        ValueError("guardrail"),
    ):
        assert not guardrails.blocked(exc) and not guardrails.failed(exc), exc
