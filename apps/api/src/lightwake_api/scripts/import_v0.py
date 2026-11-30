# SPDX-License-Identifier: AGPL-3.0-or-later
"""`python -m lightwake_api.scripts.import_v0 planos.json`: loads a hand-made v0 file as a new project.

Same path as `POST /v1/projects/import/v0`: the domain `import_v0` service plus the canvas layout.
If a `vinetas/` folder sits next to the file (the bundled example has one), its images go up as the
shots' frames and the project cover, through the same media services the upload endpoints use.
A `rodaje.json` next to the file (the example's shoot day) is applied too: its date is computed from
today, so the day plan of the example always has a day ahead (see `lightwake_domain.example_day`).
The instance owner is resolved with the OWNER database role (the one place that role is needed,
as on sign-in); the import itself runs as that owner inside the workspace scope, as the APP role,
so RLS applies. It never connects as POSTGRES_USER.
"""

import argparse
import asyncio
import json
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_api.settings import Settings, get_settings
from lightwake_domain import exchange
from lightwake_domain.auth import Actor
from lightwake_domain.db import make_engine, make_sessionmaker, owner_scope, workspace_scope
from lightwake_domain.enums import Role
from lightwake_domain.errors import DomainError
from lightwake_domain.persistence.models import Member
from lightwake_domain.services import canvas, media
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services.common import get_project
from lightwake_domain.services.workspaces import instance_workspace
from lightwake_domain.storage import Storage, storage_from_env


class NoOwnerError(DomainError):
    """The instance has no owner yet: somebody has to sign in once to claim it."""


async def _owner_actor(owner_factory: async_sessionmaker[AsyncSession]) -> Actor:
    async with owner_scope(owner_factory) as session:
        ws = await instance_workspace(session)
        stmt = (
            select(Member)
            .where(Member.workspace_id == ws.id, Member.role == Role.OWNER)
            .order_by(Member.created_at, Member.id)
        )
        member = (await session.execute(stmt)).scalars().first()
        if member is None:
            raise NoOwnerError("the instance has no owner yet: sign in once to claim it")
        return Actor(
            workspace_id=ws.id, user_id=member.user_id, role=Role(member.role), via="system"
        )


async def attach_vignettes(
    session: AsyncSession, actor: Actor, storage: Storage, slug: str, folder: Path
) -> int:
    """Adds the folder's images (listed in its `manifest.json`) as frames and sets the cover.

    Per shot the files go oldest first; only the last one is made active. Shots the project does
    not have are skipped. Returns how many frames were added."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    added = 0
    cover_asset = None
    for code, names in manifest["planos"].items():
        for index, name in enumerate(names):
            frame = await media.add_frame_image(
                session,
                actor,
                storage,
                slug,
                code,
                (folder / name).read_bytes(),
                "image/jpeg",
                activate=None if index == 0 else True,
                original_name=name,
            )
            added += 1
            if code == manifest.get("portada") and index == len(names) - 1:
                cover_asset = frame.asset_id
    if cover_asset is not None:
        project = await get_project(session, actor, slug)
        await projects_svc.set_project_cover(session, actor, project, cover_asset)
    return added


async def import_file(
    data: dict[str, Any],
    owner_url: str,
    app_url: str,
    *,
    storage: Storage | None = None,
    vignettes: Path | None = None,
    shoot_day: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Imports one v0 document; returns {id, slug, title}. With `vignettes` (a folder with a
    manifest) and a `storage`, the images are attached to the new project."""
    owner_engine = make_engine(owner_url, pool_size=1)
    app_engine = make_engine(app_url, pool_size=2)
    try:
        actor = await _owner_actor(make_sessionmaker(owner_engine))
        async with workspace_scope(make_sessionmaker(app_engine), actor.workspace_id) as session:
            project = await exchange.import_v0(session, actor, data)
            await canvas.layout_by_parts(session, actor, project.slug)
            if shoot_day is not None:
                await exchange.apply_shoot_day(session, actor, project.slug, shoot_day)
            if vignettes is not None and storage is not None:
                await attach_vignettes(session, actor, storage, project.slug, vignettes)
            return {"id": str(project.id), "slug": project.slug, "title": project.title}
    finally:
        await owner_engine.dispose()
        await app_engine.dispose()


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import a hand-made planos.json (v0) as a new project."
    )
    parser.add_argument("file", type=Path, help="path to the v0 JSON file")
    parser.add_argument(
        "--vignettes",
        type=Path,
        default=None,
        help="folder with images and a manifest.json (default: a `vinetas/` next to the file)",
    )
    parser.add_argument(
        "--shoot-day",
        type=Path,
        default=None,
        help="JSON with the example's shoot day (default: a `rodaje.json` next to the file)",
    )
    args = parser.parse_args(argv)
    settings = settings or get_settings()
    folder = args.vignettes or args.file.parent / "vinetas"
    vignettes = folder if (folder / "manifest.json").is_file() else None
    day_file = args.shoot_day or args.file.parent / "rodaje.json"
    try:
        data = json.loads(args.file.read_text(encoding="utf-8"))
        storage = storage_from_env(
            settings.storage_backend, settings.storage_local_path, settings.gcs
        )
        result = asyncio.run(
            import_file(
                data,
                settings.owner_database_url,
                settings.database_url,
                storage=storage,
                vignettes=vignettes,
                shoot_day=json.loads(day_file.read_text(encoding="utf-8"))
                if day_file.is_file()
                else None,
            )
        )
    except (OSError, ValueError, KeyError, DomainError) as exc:
        print(f"import failed: {exc!r}", file=sys.stderr)
        return 1
    print(f"imported {result['title']!r} as {result['slug']} ({result['id']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
