# SPDX-License-Identifier: AGPL-3.0-or-later
"""The project cover (portada): who may set it, what it may point at, and that it survives
snapshots and the dossier. Real PostgreSQL, app role."""

from dataclasses import replace

import pytest
from sqlalchemy import delete, select

from lightwake_domain import exchange
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, ValidationError
from lightwake_domain.persistence.models import Asset, AuditEntry, Frame, Reference, Shot
from lightwake_domain.schemas import PartIn, ProjectIn, ShotIn, cover_of
from lightwake_domain.services import dossier as dossier_svc
from lightwake_domain.services import projects as svc
from lightwake_domain.services import snapshots
from lightwake_domain.services.common import get_project


def _asset(ws, key, *, kind="frame", mime="image/png", project_id=None):
    return Asset(workspace_id=ws, kind=kind, key=key, mime=mime, project_id=project_id)


async def _project(s, owner, title="Portada"):
    p = await svc.create_project(s, owner, ProjectIn(title=title))
    await svc.upsert_parts(s, owner, p.slug, [PartIn(order=1, name="Uno")])
    await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="1.1", what="uno")])
    return p


async def _frame(s, owner, slug, *, version=1, active=True, kind="frame", mime="image/png"):
    shot = (await s.execute(select(Shot))).scalars().first()
    asset = _asset(owner.workspace_id, f"{slug}/{version}.png", kind=kind, mime=mime)
    s.add(asset)
    await s.flush()
    s.add(
        Frame(
            workspace_id=owner.workspace_id,
            shot_id=shot.id,
            version=version,
            asset_id=asset.id,
            active=active,
        )
    )
    await s.flush()
    return asset


async def test_an_editor_sets_and_clears_the_cover_with_an_audit_entry(scope, owner):
    editor = replace(owner, role=Role.EDITOR)
    async with scope(owner) as s:
        p = await _project(s, owner)
        old, active = await _frame(s, owner, p.slug, version=1, active=False), None
        active = await _frame(s, owner, p.slug, version=2)
    async with scope(editor) as s:
        p = await get_project(s, editor, "portada")
        assert p.cover_asset_id is None
        # an inactive version of a frame counts as used by the project
        await svc.set_project_cover(s, editor, p, old.id)
        assert p.cover_asset_id == old.id
        await svc.set_project_cover(s, editor, p, active.id)
    async with scope(editor) as s:
        p = await get_project(s, editor, "portada")
        assert p.cover_asset_id == active.id
        cover = cover_of(p.cover_asset_id)
        assert cover is not None
        assert cover.w640 == f"/v1/assets/{active.id}?w=640"
        assert cover.w320.endswith("?w=320")
        await svc.set_project_cover(s, editor, p, None)
        assert p.cover_asset_id is None
        actions = [a.action for a in (await s.execute(select(AuditEntry))).scalars()]
        assert actions.count("project.cover_set") == 2
        assert "project.cover_cleared" in actions


async def test_a_viewer_cannot_set_the_cover(scope, owner):
    viewer = replace(owner, role=Role.VIEWER)
    async with scope(owner) as s:
        p = await _project(s, owner)
        frame = await _frame(s, owner, p.slug)
    async with scope(viewer) as s:
        p = await get_project(s, viewer, "portada")
        with pytest.raises(ForbiddenError):
            await svc.set_project_cover(s, viewer, p, frame.id)
        with pytest.raises(ForbiddenError):
            await svc.set_project_cover(s, viewer, p, None)


async def test_an_asset_of_another_project_is_rejected(scope, owner):
    async with scope(owner) as s:
        a = await _project(s, owner, "Uno")
        b = await svc.create_project(s, owner, ProjectIn(title="Dos"))
        await svc.upsert_parts(s, owner, b.slug, [PartIn(order=1, name="P")])
        await svc.upsert_shots(s, owner, b.slug, [ShotIn(code="1.1", what="otro")])
        # the frame helper picks the first shot: build the frame of B by hand
        shot_b = (await s.execute(select(Shot).where(Shot.project_id == b.id))).scalar_one()
        asset = _asset(owner.workspace_id, "b.png")
        s.add(asset)
        await s.flush()
        s.add(
            Frame(
                workspace_id=owner.workspace_id,
                shot_id=shot_b.id,
                version=1,
                asset_id=asset.id,
                active=True,
            )
        )
        await s.flush()
        with pytest.raises(ValidationError):
            await svc.set_project_cover(s, owner, a, asset.id)
        await svc.set_project_cover(s, owner, b, asset.id)  # its own project is fine


async def test_unrelated_missing_and_non_image_assets_are_rejected(scope, owner, stranger):
    async with scope(stranger) as s:
        foreign = _asset(stranger.workspace_id, "x.png")
        s.add(foreign)
        await s.flush()
        foreign_id = foreign.id
    async with scope(owner) as s:
        p = await _project(s, owner)
        loose = _asset(owner.workspace_id, "loose.png")  # an image no frame or reference uses
        audio = await _frame(s, owner, p.slug, mime="audio/wav")
        s.add(loose)
        await s.flush()
        import uuid

        for bad in (loose.id, audio.id, foreign_id, uuid.uuid4()):
            with pytest.raises(ValidationError):
                await svc.set_project_cover(s, owner, p, bad)
        assert p.cover_asset_id is None


async def test_a_hotlinked_reference_cannot_be_the_cover(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        hot = _asset(owner.workspace_id, "https://images.unsplash.com/x", kind="reference")
        hot.storage = "external"
        s.add(hot)
        await s.flush()
        s.add(Reference(workspace_id=owner.workspace_id, asset_id=hot.id, title="hot"))
        await s.flush()
        with pytest.raises(ValidationError):
            await svc.set_project_cover(s, owner, p, hot.id)


async def test_a_reference_and_a_scouting_photo_of_the_project_are_accepted(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        other = await svc.create_project(s, owner, ProjectIn(title="Otro"))
        ref_asset = _asset(owner.workspace_id, "r.png", kind="reference")
        photo = _asset(
            owner.workspace_id, "p.jpg", kind="scouting_photo", mime="image/jpeg", project_id=p.id
        )
        foreign_photo = _asset(
            owner.workspace_id,
            "q.jpg",
            kind="scouting_photo",
            mime="image/jpeg",
            project_id=other.id,
        )
        s.add_all([ref_asset, photo, foreign_photo])
        await s.flush()
        s.add(Reference(workspace_id=owner.workspace_id, asset_id=ref_asset.id, title="t"))
        await s.flush()
        await svc.set_project_cover(s, owner, p, ref_asset.id)
        await svc.set_project_cover(s, owner, p, photo.id)
        with pytest.raises(ValidationError):  # another project's scouting photo is not ours
            await svc.set_project_cover(s, owner, p, foreign_photo.id)


async def test_the_export_carries_the_cover_and_a_snapshot_restores_it(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        frame = await _frame(s, owner, p.slug)
        await svc.set_project_cover(s, owner, p, frame.id)
        doc = await exchange.export_project(s, owner, p.slug)
        assert doc["project"]["cover_asset_id"] == str(frame.id)
        assert doc["project"]["cover"]["w640"] == f"/v1/assets/{frame.id}?w=640"
        snap = await snapshots.take(s, owner, p.slug, "with cover")
        slug = p.slug
    async with scope(owner) as s:
        p = await get_project(s, owner, slug)
        await svc.set_project_cover(s, owner, p, None)
    async with scope(owner) as s:
        assert (await get_project(s, owner, slug)).cover_asset_id is None
        await snapshots.restore(s, owner, slug, snap.id)
    async with scope(owner) as s:
        assert (await get_project(s, owner, slug)).cover_asset_id == frame.id


async def test_a_restore_clears_a_cover_whose_asset_is_gone_and_old_snapshots_keep_it(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        frame = await _frame(s, owner, p.slug)
        await svc.set_project_cover(s, owner, p, frame.id)
        snap = await snapshots.take(s, owner, p.slug, "with cover")
        slug = p.slug
        # a snapshot from before covers existed has no key: restoring it leaves the cover alone
        old = await snapshots.take(s, owner, slug, "old")
        del old.data["project"]["cover_asset_id"]
        del old.data["project"]["cover"]
        from sqlalchemy.orm.attributes import flag_modified

        flag_modified(old, "data")
        await s.flush()
    async with scope(owner) as s:
        await snapshots.restore(s, owner, slug, old.id)
    async with scope(owner) as s:
        assert (await get_project(s, owner, slug)).cover_asset_id == frame.id
        frame_asset = await s.get(Asset, frame.id)
        p = await get_project(s, owner, slug)
        p.cover_asset_id = None  # let the asset go: ON DELETE SET NULL would do the same
        await s.execute(delete(Asset).where(Asset.id == frame_asset.id))
        await s.flush()
    async with scope(owner) as s:
        await snapshots.restore(s, owner, slug, snap.id)
    async with scope(owner) as s:
        assert (await get_project(s, owner, slug)).cover_asset_id is None


async def test_deleting_the_cover_asset_leaves_the_project_without_a_cover(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        frame = await _frame(s, owner, p.slug)
        await svc.set_project_cover(s, owner, p, frame.id)
        slug = p.slug
    async with scope(owner) as s:
        await s.flush()
        await s.execute(delete(Asset).where(Asset.id == frame.id))
    async with scope(owner) as s:
        assert (await get_project(s, owner, slug)).cover_asset_id is None


async def test_the_dossier_uses_only_a_cover_the_project_owns(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        frame = await _frame(s, owner, p.slug)
        ref_asset = _asset(owner.workspace_id, "r.png", kind="reference")
        s.add(ref_asset)
        await s.flush()
        s.add(Reference(workspace_id=owner.workspace_id, asset_id=ref_asset.id, title="t"))
        await s.flush()
        assert (await dossier_svc.collect(s, owner, p.slug))["cover_asset"] is None
        await svc.set_project_cover(s, owner, p, frame.id)
        assert (await dossier_svc.collect(s, owner, p.slug))["cover_asset"] == str(frame.id)
        await svc.set_project_cover(s, owner, p, ref_asset.id)
        # a library reference is "never published" unless picked for the dossier
        assert (await dossier_svc.collect(s, owner, p.slug))["cover_asset"] is None
