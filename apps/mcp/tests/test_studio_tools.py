# SPDX-License-Identifier: AGPL-3.0-or-later
"""The voice studio tools (ADR-029) over the real MCP path: scopes, cue codes, idempotence."""

import uuid

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import Asset
from lightwake_domain.services import studio
from lightwake_domain.services.studio import RecordedTakeIn

from .conftest import API_KEY
from .test_music_tools import _seed, call
from .test_user_tokens import _token_for

TEXT = "Aquí estaba el faro. Después se hizo el silencio."
SPLIT = TEXT.index("Después")
READS = {"studio_view"}
WRITES = {
    "split_voice_cue",
    "set_voice_cue",
    "request_retake",
    "choose_take",
    "set_voice_direction",
}


async def _voice_asset(engines, slug: str) -> str:
    async with AsyncSession(engines) as s, s.begin():
        ws, pid = (
            await s.execute(
                text("SELECT workspace_id, id FROM projects WHERE slug = :s"), {"s": slug}
            )
        ).one()
        asset = Asset(
            workspace_id=ws,
            project_id=pid,
            kind="voice",
            storage="object",
            key=f"{ws}/voice/{uuid.uuid4()}.wav",
            mime="audio/wav",
            bytes=10,
            original_name="t.wav",
        )
        s.add(asset)
        await s.flush()
        return str(asset.id)


def _cue(view, code):
    return next(c for b in view["blocks"] for c in b["cues"] if c["code"] == code)


async def test_studio_flow_is_idempotent_and_activate_take_takes_cue_codes(connect, engines):
    async with connect(API_KEY) as c:
        names = {t.name for t in await c.list_tools()}
        assert names >= (READS | WRITES)
        slug = await _seed(c)
        await call(c, "upsert_voice_blocks", project=slug, blocks=[{"code": "V1", "text": TEXT}])
        view = await call(c, "studio_view", project=slug)
        assert [x["code"] for x in view["blocks"][0]["cues"]] == ["V1.1"]

        for _ in range(2):  # the second call changes nothing and does not fail
            view = await call(c, "split_voice_cue", project=slug, block="V1", position=SPLIT)
            assert [x["code"] for x in view["blocks"][0]["cues"]] == ["V1.1", "V1.2"]
        for _ in range(2):
            view = await call(
                c, "set_voice_cue", project=slug, cue="V1.1", patch={"speaker": "Narrador"}
            )
            assert _cue(view, "V1.1")["speaker"] == "Narrador"

        a1, a2 = await _voice_asset(engines, slug), await _voice_asset(engines, slug)
        async with AsyncSession(engines) as s, s.begin():
            ws = (
                await s.execute(
                    text("SELECT workspace_id FROM projects WHERE slug = :s"), {"s": slug}
                )
            ).scalar_one()
            await bind_workspace(s, ws)
            actor = Actor(workspace_id=ws, user_id="u", role=Role.OWNER)
            for a in (a1, a2):
                await studio.add_recorded_take(
                    s,
                    actor,
                    slug,
                    "V1.1",
                    RecordedTakeIn(asset_id=uuid.UUID(a), voice="Ana", duration_s=3),
                )
        view = await call(c, "studio_view", project=slug)
        t1, t2 = (t["id"] for t in _cue(view, "V1.1")["takes"])

        for _ in range(2):
            view = await call(c, "choose_take", project=slug, cue="V1.1", take_id=t2)
            assert [t["id"] for t in _cue(view, "V1.1")["takes"] if t["active"]] == [t2]
        # the legacy tool accepts a cue code and delegates to choose_take
        view = await call(c, "activate_take", project=slug, block="V1.1", take_id=t1)
        assert [t["id"] for t in _cue(view, "V1.1")["takes"] if t["active"]] == [t1]

        for _ in range(2):
            view = await call(
                c, "request_retake", project=slug, cue="V1.1", take_id=t1, text="más lento"
            )
            assert _cue(view, "V1.1")["retake_request"]
        for _ in range(2):
            view = await call(c, "set_voice_direction", project=slug, body_md="Voz cálida.")
            assert view["vision"]["body_md"] == "Voz cálida."

        with pytest.raises(ToolError):
            await call(c, "choose_take", project=slug, cue="V9.9", take_id=t1)


async def test_viewer_scope_sees_only_the_read_tool(connect, engines):
    token, _ = await _token_for(engines, Role.VIEWER)
    async with connect(token) as c:
        names = {t.name for t in await c.list_tools()}
        assert names >= READS
        assert not (WRITES & names)
        with pytest.raises(ToolError):
            await c.call_tool("set_voice_direction", {"project": "x", "body_md": "x"})
