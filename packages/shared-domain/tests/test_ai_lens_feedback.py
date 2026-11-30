# SPDX-License-Identifier: AGPL-3.0-or-later
"""Feedback to Lens: the body, the retry while the trace is exported, and that it never raises."""

import json

from lightwake_domain.ai import lens
from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError

CONFIG = lens.LensFeedback("http://backend.invalid:4001/", "sk-secret")
TRACE = "f2c580121a8d8424faad6405901b23c2"


class Recorder:
    def __init__(self, *outcomes: int | Exception):
        self.outcomes = list(outcomes)
        self.requests: list[HttpRequest] = []

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return HttpResponse(status=out, body=b"{}")


async def send(rec: Recorder, thumb: int = 1, comment: str | None = "great"):
    return await lens.send_feedback(
        rec, CONFIG, trace_id=TRACE, thumb=thumb, comment=comment, person_id="person-1",
        backoff=(0, 0, 0),
    )  # fmt: skip


def test_thumbs_map_to_the_zero_to_ten_scale():
    assert (lens.lens_score(1), lens.lens_score(0)) == (10, 0)


async def test_the_request_is_a_put_with_the_person_as_user():
    rec = Recorder(200)
    assert await send(rec)
    req = rec.requests[0]
    assert (req.method, req.url) == ("PUT", "http://backend.invalid:4001/lens/feedback")
    assert req.json_body == {"trace_id": TRACE, "score": 10, "user": "person-1", "comment": "great"}
    assert req.headers["Authorization"] == "Bearer sk-secret"


async def test_a_thumbs_down_without_a_comment_sends_no_comment():
    rec = Recorder(200)
    assert await send(rec, thumb=0, comment=None)
    assert rec.requests[0].json_body == {"trace_id": TRACE, "score": 0, "user": "person-1"}


async def test_an_unknown_trace_is_retried_until_it_is_exported():
    rec = Recorder(404, 404, 200)
    assert await send(rec) and len(rec.requests) == 3


async def test_a_refusal_is_not_retried_and_nothing_raises():
    rec = Recorder(403)
    assert not await send(rec) and len(rec.requests) == 1
    assert not await send(Recorder(ProviderError("down"), RuntimeError("x"), 500))
    assert not await send(Recorder(404, 404, 404))
    assert json.dumps(rec.requests[0].redacted()).count("sk-secret") == 0
