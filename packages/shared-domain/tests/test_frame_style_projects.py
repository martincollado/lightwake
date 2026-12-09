# SPDX-License-Identifier: AGPL-3.0-or-later
"""The frame style of a project in the database (E101): the default of a new project, the patch,
and that every frame generation carries the style once, whoever composed the prompt (the web's
dialog, the MCP, a batch)."""

from lightwake_domain import exchange, frame_styles
from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.enums import FrameStylePreset
from lightwake_domain.schemas import ProjectIn, ProjectPatch, ShotIn
from lightwake_domain.services import generations as g
from lightwake_domain.services import projects as projects_svc

CINEMATIC = frame_styles.FRAGMENTS[FrameStylePreset.CINEMATIC]
CHARCOAL = frame_styles.FRAGMENTS[FrameStylePreset.CHARCOAL]


async def test_a_new_project_starts_cinematic_and_a_written_style_is_custom(scope, owner):
    async with scope(owner) as s:
        plain = await projects_svc.create_project(s, owner, ProjectIn(title="A"))
        written = await projects_svc.create_project(
            s, owner, ProjectIn(title="B", frame_style="soft 35mm look")
        )
        chosen = await projects_svc.create_project(
            s, owner, ProjectIn(title="C", frame_style_preset=FrameStylePreset.COMIC)
        )
    assert plain.frame_style_preset == "cinematic"
    assert written.frame_style_preset == "custom"
    assert chosen.frame_style_preset == "comic"


async def test_the_patch_changes_the_preset_and_a_null_one_keeps_it(scope, owner):
    async with scope(owner) as s:
        p = await projects_svc.create_project(s, owner, ProjectIn(title="P"))
        await projects_svc.update_project(
            s, owner, p.slug, ProjectPatch(frame_style_preset=FrameStylePreset.WATERCOLOR)
        )
        await projects_svc.update_project(
            s, owner, p.slug, ProjectPatch(frame_style_preset=None, frame_style="kept")
        )
        doc = await exchange.export_project(s, owner, p.slug)
    assert doc["project"]["frame_style_preset"] == "watercolor"
    assert doc["project"]["frame_style"] == "kept"  # a custom text survives a preset
    assert (
        doc["project"]["frame_style_prompt"] == frame_styles.FRAGMENTS[FrameStylePreset.WATERCOLOR]
    )


async def test_a_frame_from_the_mcp_gets_the_style_and_the_web_prompt_keeps_one(scope, owner):
    async with scope(owner) as s:
        p = await projects_svc.create_project(
            s, owner, ProjectIn(title="P", frame_style_preset=FrameStylePreset.CHARCOAL)
        )
        bare = await g.budget(
            s, owner, "image", {"shot": "1.1"}, {"prompt": "a pier"}, FakeGenerator(), p.slug
        )
        whole = await g.budget(
            s,
            owner,
            "image",
            {"shot": "1.1"},
            {"prompt": f"a pier\n\n{CHARCOAL}"},
            FakeGenerator(),
            p.slug,
        )
        no_shot = await g.budget(
            s, owner, "image", {}, {"prompt": "a cover"}, FakeGenerator(), p.slug
        )
    assert bare.params["prompt"] == f"a pier\n\n{CHARCOAL}"
    assert bare.params["style_preset"] == "charcoal"
    assert whole.params["prompt"] == f"a pier\n\n{CHARCOAL}"  # not twice
    assert no_shot.params == {"prompt": "a cover"}  # not a frame: left alone


async def test_a_batch_uses_the_preset_and_follows_a_change(scope, owner):
    async with scope(owner) as s:
        p = await projects_svc.create_project(s, owner, ProjectIn(title="P"))
        await projects_svc.upsert_shots(s, owner, p.slug, [ShotIn(part=1, what="a lighthouse")])
        (first,) = await g.budget_batch(s, owner, p.slug, ["1.1"], FakeGenerator())
        await projects_svc.update_project(
            s,
            owner,
            p.slug,
            ProjectPatch(frame_style_preset=FrameStylePreset.CUSTOM, frame_style="oil on canvas"),
        )
        (second,) = await g.budget_batch(s, owner, p.slug, ["1.1"], FakeGenerator())
    assert first.params["prompt"] == f"a lighthouse\n\n{CINEMATIC}"
    assert second.params["prompt"] == "a lighthouse\n\noil on canvas"
    assert second.params["style_preset"] == "custom"
