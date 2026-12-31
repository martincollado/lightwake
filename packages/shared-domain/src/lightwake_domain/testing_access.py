# SPDX-License-Identifier: AGPL-3.0-or-later
"""Test support for the access walks (ADR-038): a project with one real row of every kind that has
an id of its own, so that a 404 for a non-member is the access check and not an id nobody has.
Never imported by production code."""

from datetime import UTC, datetime
from decimal import Decimal
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.auth import system_actor
from lightwake_domain.db import workspace_scope
from lightwake_domain.persistence.models import (
    Asset,
    ChecklistItem,
    Comment,
    CommentThread,
    Document,
    Export,
    Frame,
    Generation,
    Location,
    Member,
    MusicPiece,
    MusicSegment,
    Notification,
    Permit,
    Person,
    Proposal,
    Reference,
    Shot,
    ShotTake,
    SoundCue,
    VoiceBlock,
    VoiceTake,
)
from lightwake_domain.schemas import EdgeIn, GearItemIn, GearKitIn, NodeIn, ShotGearIn
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import generations, runner_packages, snapshots, takes
from lightwake_domain.services import share as share_svc
from lightwake_domain.services import teams as teams_svc
from lightwake_domain.services.common import get_project

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
WAV = b"RIFF" + b"\x00" * 40
PDF = b"%PDF-1.7\n% fake\n"


async def seed_rows(
    owner_url: str, factory, storage, ws, slug: str, pid, canary: str
) -> dict[str, str]:
    """One real row of every id-addressable kind in the project `slug` (id `pid`), made as the
    owner role and through the services. `canary` goes into the texts that must never leak."""
    actor = system_actor(ws)
    engine = create_async_engine(owner_url)
    ids: dict[str, str] = {}
    async with AsyncSession(engine) as s, s.begin():
        shot = (
            (await s.execute(select(Shot).where(Shot.project_id == pid).order_by(Shot.created_at)))
            .scalars()
            .first()
        )
        loc = (
            (await s.execute(select(Location).where(Location.project_id == pid))).scalars().first()
        )
        block = (
            (await s.execute(select(VoiceBlock).where(VoiceBlock.project_id == pid)))
            .scalars()
            .first()
        )

        assert shot and loc and block, "the example project has a shot, a place and a voice block"

        async def asset(kind, mime, data, suffix, name):
            key, sha = await storage.put(ws, data, suffix)
            row = Asset(
                workspace_id=ws,
                project_id=pid,
                kind=kind,
                storage="object",
                key=key,
                sha256=sha,
                mime=mime,
                origin="generated",
                original_name=name,
            )
            s.add(row)
            await s.flush()
            return row

        pdf = await asset("file", "application/pdf", PDF, ".pdf", f"{canary}.pdf")
        frame_asset = await asset("frame", "image/png", PNG + canary.encode(), ".png", "frame.png")
        photo = await asset(
            "scouting_photo", "image/png", PNG + b"1" + canary.encode(), ".png", "p.png"
        )
        voice = await asset("voice", "audio/wav", WAV + canary.encode(), ".wav", "voice.wav")
        library = Asset(
            workspace_id=ws,
            project_id=None,  # the reference library belongs to the workspace
            kind="reference",
            storage="object",
            key=(await storage.put(ws, PNG + b"ref" + canary.encode(), ".png"))[0],
            mime="image/png",
            origin="uploaded",
        )
        external = Asset(  # a hotlinked image (ADR-026) that belongs to the project
            workspace_id=ws,
            project_id=pid,
            kind="reference",
            storage="external",
            key="https://images.unsplash.com/photo-walk",
            mime="image/jpeg",
            origin="uploaded",
        )
        s.add_all([library, external])
        await s.flush()
        reference = Reference(workspace_id=ws, asset_id=library.id, title="ref", tags=[])
        s.add(reference)
        s.add(
            Frame(workspace_id=ws, shot_id=shot.id, version=1, asset_id=frame_asset.id, active=True)
        )
        export = Export(
            workspace_id=ws, project_id=pid, kind="dossier_pdf", asset_id=pdf.id, status="done"
        )
        vtake = VoiceTake(
            workspace_id=ws,
            block_id=block.id,
            voice="V",
            asset_id=voice.id,
            duration_s=Decimal(3),
            active=False,
        )
        scue = SoundCue(
            workspace_id=ws,
            project_id=pid,
            kind="ambience",
            name="amb",
            start_s=Decimal(0),
            end_s=Decimal(5),
        )
        piece = MusicPiece(workspace_id=ws, project_id=pid, name="Tema", active=True)
        s.add_all([export, vtake, scue, piece])
        await s.flush()
        seg = MusicSegment(
            workspace_id=ws,
            piece_id=piece.id,
            source_start_s=Decimal(0),
            source_end_s=Decimal(4),
            start_s=Decimal(0),
        )
        take = ShotTake(
            workspace_id=ws,
            project_id=pid,
            shot_id=shot.id,
            source_ref="/rushes/a.mov",
            clip_name="a.mov",
            in_s=Decimal(0),
            out_s=Decimal(4),
            best=True,
            montage_pos=0,
        )
        proposal = Proposal(
            workspace_id=ws,
            project_id=pid,
            request="x",
            summary="s",
            changes=[{"op": "add_note", "data": {"text": "x"}, "why": "y"}],
            origin="canvas",
        )
        gen = Generation(
            workspace_id=ws,
            project_id=pid,
            provider="gemini",
            kind="image",
            target={"shot": "1.1"},
            params={"prompt": canary},
            estimated_cost=Decimal("0.05"),
            status="budgeted",
        )
        s.add(
            Generation(  # what a deleted project spent: no project, and only the owner sees it
                workspace_id=ws,
                project_id=None,
                deleted_project_title=f"{canary} deleted",
                provider="gemini",
                kind="image",
                target={"shot": "1.1"},
                params={},
                actual_cost=Decimal("0.05"),
                status="completed",
                approved_at=datetime.now(UTC),
            )
        )
        note = Document(workspace_id=ws, project_id=pid, kind="note", title=canary, body_md=canary)
        permit = Permit(workspace_id=ws, project_id=pid, entity=f"{canary} authority")
        person = Person(workspace_id=ws, project_id=pid, name=f"{canary} person")
        line = ChecklistItem(
            workspace_id=ws, project_id=pid, list="before_leaving", text=f"{canary} line"
        )
        s.add_all([seg, take, proposal, gen, note, permit, person, line])
        await s.flush()
        ids.update(
            asset=str(pdf.id),
            frame_asset=str(frame_asset.id),
            scouting_asset=str(photo.id),
            location_id=str(loc.id),
            shot_id=str(shot.id),
            voice_take=str(vtake.id),
            sound_cue=str(scue.id),
            segment=str(seg.id),
            shot_take=str(take.id),
            proposal=str(proposal.id),
            generation=str(gen.id),
            export=str(export.id),
            external_asset=str(external.id),
            reference=str(reference.id),
            document=str(note.id),
            permit=str(permit.id),
            person=str(person.id),
            checklist_line=str(line.id),
        )
    await engine.dispose()

    ids["location_key"] = ids["location_id"]  # a location is addressed by id or slug
    async with workspace_scope(factory, ws) as s:
        project = await get_project(s, actor, slug)
        nodes = await canvas_svc.place_nodes(
            s,
            actor,
            slug,
            [
                NodeIn(kind="note", content={"text": canary}),
                NodeIn(kind="note", content={"text": "b"}),
            ],
        )
        edges = await canvas_svc.add_edges(
            s, actor, slug, [EdgeIn(source=nodes[0].id, target=nodes[1].id)]
        )
        ids.update(node=str(nodes[0].id), edge=str(edges[0].id))
        ids["snapshot"] = str((await snapshots.take(s, actor, slug, "walk")).id)
        batch = await generations.budget_batch(s, actor, slug, ["1.1", "1.2"], FakeGenerator())
        ids["batch"] = batch[0].target["batch_id"]
        project.privacy = "public"  # a private project cannot get a client link
        await s.flush()
        shr, _ = await share_svc.create_share(s, actor, slug)
        ids["share"] = str(shr.id)
        ids["package"] = str((await runner_packages.create_package(s, actor, slug)).id)
        ids["conform"] = str((await takes.create_conform_package(s, actor, slug)).id)
        item = await gear_svc.create_item(s, actor, GearItemIn(category="camera", name="Camera A"))
        await gear_svc.set_shot_gear(s, actor, slug, "1.1", ShotGearIn(item_ids=[item.id]))
        kit = await gear_svc.create_kit(
            s, actor, GearKitIn(name=f"Kit {pid.hex[:6]}", item_ids=[item.id])
        )
        ids.update(gear_item=str(item.id), kit=str(kit["id"]))
        # a thread, a comment and a notification for every member, all about this project
        members = list((await s.execute(select(Member))).scalars())
        author = next((m for m in members if m.role == "owner"), None)
        thread = CommentThread(
            workspace_id=ws,
            project_id=pid,
            anchor_kind="shot",
            target_id=uuid.UUID(ids["shot_id"]),
            status="open",
            created_by=author.id if author else None,
        )
        s.add(thread)
        await s.flush()
        note = Comment(
            workspace_id=ws,
            thread_id=thread.id,
            author=author.id if author else None,
            body=f"{canary} comment",
        )
        s.add(note)
        for m in members:
            s.add(
                Notification(
                    workspace_id=ws,
                    recipient=m.id,
                    kind="mention",
                    project_id=pid,
                    payload={"excerpt": f"{canary} mention", "thread_id": str(thread.id)},
                )
            )
        await s.flush()
        ids.update(comment_thread=str(thread.id), comment=str(note.id))
        team = await teams_svc.create_team(s, actor, f"Crew {canary}")
        entry = await teams_svc.add_project_member(
            s, actor, slug, "viewer", team_id=uuid.UUID(team["id"])
        )
        ids["member_entry"] = entry["id"]
    return ids
