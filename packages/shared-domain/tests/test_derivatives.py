# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rendition profiles and their bookkeeping (ADR-028). No codec runs here: the worker encodes."""

from sqlalchemy import select

from lightwake_domain import derivatives, exchange
from lightwake_domain.enums import AssetKind
from lightwake_domain.persistence.models import Asset, AssetDerivative, Job
from lightwake_domain.services import derivatives as svc
from lightwake_domain.services import media
from lightwake_domain.storage import LocalStorage

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def test_images_get_web_and_guide_renditions_and_nothing_else_does():
    names = {p.name for p in derivatives.profiles_for("frame", "image/png", "uploaded")}
    assert {"img.avif.w640", "img.webp.w640", "img.avif.guide", "img.avif.w1920"} <= names
    assert derivatives.profiles_for("frame", "image/avif", "derived") == ()  # never twice
    assert derivatives.profiles_for("frame", "audio/wav", "uploaded") == ()  # no frame audio
    assert derivatives.profiles_for("guide", "text/html", "generated") == ()
    assert all(p.version >= 1 for p in derivatives.IMAGE_PROFILES)


def test_widths_never_upscale():
    assert derivatives.widths_for(1376) == (320, 640, 1280)
    assert derivatives.widths_for(4000) == derivatives.IMAGE_WIDTHS
    assert derivatives.widths_for(200) == (320,)  # tiny originals still get a modern format


async def test_storing_media_queues_its_renditions(scope, owner, example_v0, tmp_path):
    storage = LocalStorage(tmp_path)
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        frame = await media.store_asset(
            s, owner, storage, PNG, kind=AssetKind.FRAME, mime="image/png", project=project
        )
        voice = await media.store_asset(
            s, owner, storage, b"RIFF" + b"0" * 40, kind=AssetKind.VOICE, mime="audio/wav",
            project=project,
        )  # fmt: skip
        await media.store_asset(
            s, owner, storage, b"%PDF" + b"0" * 40, kind=AssetKind.FILE, mime="application/pdf",
            project=project,
        )  # fmt: skip
        jobs = (await s.execute(select(Job).where(Job.kind == svc.JOB_KIND))).scalars().all()
        assert sorted(j.payload["asset_id"] for j in jobs) == sorted([str(frame.id), str(voice.id)])


async def test_record_is_idempotent_and_old_versions_are_ignored(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)

        def asset(kind: str, mime: str, origin: str) -> Asset:
            return Asset(
                workspace_id=owner.workspace_id, project_id=project.id, kind=kind, key="k",
                mime=mime, origin=origin,
            )  # fmt: skip

        original, out, out2 = (
            asset("frame", "image/png", "uploaded"),
            asset("frame", "image/avif", "derived"),
            asset("frame", "image/avif", "derived"),
        )
        s.add_all([original, out, out2])
        await s.flush()
        profile = derivatives.PROFILES_BY_NAME["img.avif.w640"]
        first = await svc.record(s, owner, original, profile, out, {"ssim2": 81.2})
        again = await svc.record(s, owner, original, profile, out2, {"ssim2": 82.0})
        assert first.id == again.id and again.asset_id == out2.id
        s.add(
            AssetDerivative(
                workspace_id=owner.workspace_id,
                original_asset_id=original.id,
                profile="img.webp.w640",
                profile_version=0,
                asset_id=out.id,
            )
        )
        await s.flush()
        assert set(await svc.existing(s, original.id)) == {"img.avif.w640"}


async def test_choose_prefers_a_wide_enough_avif_then_webp(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        original = Asset(
            workspace_id=owner.workspace_id, project_id=project.id, kind="frame", key="o",
            mime="image/png", origin="uploaded",
        )  # fmt: skip
        s.add(original)
        await s.flush()
        made = {}
        for name in ("img.avif.w320", "img.avif.w640", "img.webp.w1280", "img.avif.guide"):
            p = derivatives.PROFILES_BY_NAME[name]
            a = Asset(
                workspace_id=owner.workspace_id, project_id=project.id, kind="frame", key=name,
                mime=p.mime, origin="derived",
            )  # fmt: skip
            s.add(a)
            await s.flush()
            await svc.record(s, owner, original, p, a, {})
            made[name] = a.id
        both = "image/avif,image/webp,*/*"
        assert (await svc.choose(s, original.id, both, 300)).id == made["img.avif.w320"]
        assert (await svc.choose(s, original.id, both, 1000)).id == made["img.webp.w1280"]
        assert (await svc.choose(s, original.id, both, None)).id == made["img.avif.w640"]
        assert (await svc.choose(s, original.id, "image/webp", 300)).id == made["img.webp.w1280"]
        assert await svc.choose(s, original.id, "image/png,*/*", 300) is None  # old client


def test_audio_gets_listening_renditions_by_kind():
    voice = derivatives.profiles_for("voice", "audio/wav", "uploaded")
    assert [(p.codec, p.normalize) for p in voice] == [("opus", True), ("aac", True)]
    sfx = derivatives.profiles_for("sfx", "audio/mpeg", "uploaded")
    assert all(not p.normalize for p in sfx)  # effects keep their level for the mix
    assert derivatives.profiles_for("mix", "audio/wav", "generated") == ()
    assert len(derivatives.PROFILES_BY_NAME) == len(derivatives.ALL_PROFILES)  # unique names


def test_lossy_effects_get_no_renditions_but_lossless_ones_do():
    for mime in ("audio/mpeg", "audio/mp4", "audio/aac"):
        assert derivatives.profiles_for("sfx", mime, "uploaded") == ()
    assert [p.codec for p in derivatives.profiles_for("sfx", "audio/wav", "uploaded")] == [
        "opus",
        "aac",
    ]
    # voice and music in MP3 still get a normalised listening copy
    assert derivatives.profiles_for("voice", "audio/mpeg", "uploaded")
    assert derivatives.profiles_for("music", "audio/mpeg", "uploaded")


async def test_a_lossy_effect_is_served_as_uploaded_even_with_old_renditions(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        mp3 = Asset(
            workspace_id=owner.workspace_id, project_id=project.id, kind="sfx", key="fx.mp3",
            mime="audio/mpeg", origin="uploaded",
        )  # fmt: skip
        old = Asset(
            workspace_id=owner.workspace_id, project_id=project.id, kind="sfx", key="fx.ogg",
            mime="audio/ogg", origin="derived",
        )  # fmt: skip
        s.add_all([mp3, old])
        await s.flush()
        await svc.record(s, owner, mp3, derivatives.PROFILES_BY_NAME["aud.sfx.opus"], old, {})
        assert await svc.listening(s, mp3, "opus") is None
