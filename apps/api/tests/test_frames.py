# SPDX-License-Identifier: AGPL-3.0-or-later
"""E9 frame versions over the API: origin, prompts, activation and the budget-only generation.

Run against its own database:
    TEST_OWNER_DATABASE_URL=postgresql+asyncpg://lightwake:lightwake@localhost:5440/lightwake_test_frames
    TEST_DATABASE_URL=postgresql+asyncpg://lightwake_app:lightwake_app@localhost:5440/lightwake_test_frames
"""

PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 16


async def upload(client, slug: str, salt: int = 0) -> str:
    up = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("f.png", PNG + bytes([salt]), "image/png")},
        data={"kind": "frame"},
    )
    assert up.status_code == 201, up.text
    return up.json()["id"]


async def test_versions_carry_origin_prompts_and_one_active(client):
    slug = (
        await client.post("/v1/projects", json={"title": "Versiones", "frame_style": "Film still"})
    ).json()["slug"]
    await client.put(
        f"/v1/projects/{slug}/shots", json=[{"code": "1.1", "what": "A", "frame_prompt": "A train"}]
    )
    first = await client.post(
        f"/v1/projects/{slug}/shots/1.1/frames", json={"asset_id": await upload(client, slug)}
    )
    assert first.status_code == 201
    assert first.json()["origin"] == "uploaded"
    assert first.json()["active"] is True
    assert first.json()["shot_prompt"] == "A train"
    assert first.json()["style_prompt"] == "Film still"
    assert first.json()["created_at"]

    second = await client.post(
        f"/v1/projects/{slug}/shots/1.1/frames", json={"asset_id": await upload(client, slug, 1)}
    )
    assert second.json()["version"] == 2
    assert second.json()["active"] is False  # a later version never steals the active mark

    listed = (await client.get(f"/v1/projects/{slug}/shots/1.1/frames")).json()
    assert [f["active"] for f in listed] == [True, False]

    activated = await client.post(f"/v1/projects/{slug}/shots/1.1/frames/2/activate")
    assert activated.json()["active"] is True
    listed = (await client.get(f"/v1/projects/{slug}/shots/1.1/frames")).json()
    assert [f["active"] for f in listed] == [False, True]


async def test_generation_for_a_shot_is_only_budgeted(client):
    slug = (await client.post("/v1/projects", json={"title": "Presupuesto"})).json()["slug"]
    await client.put(f"/v1/projects/{slug}/shots", json=[{"code": "1.1", "what": "A"}])
    r = await client.post(
        f"/v1/projects/{slug}/generations",
        json={
            "kind": "image",
            "provider": "gemini",
            "target": {"shot": "1.1"},
            "params": {"prompt": "A train"},
        },
    )
    assert r.status_code == 201
    assert r.json()["status"] == "budgeted"
    assert r.json()["estimated_cost"] is not None
    # nothing ran, so no frame exists yet
    assert (await client.get(f"/v1/projects/{slug}/shots/1.1/frames")).json() == []
    run = await client.post(f"/v1/projects/{slug}/generations/{r.json()['id']}/run")
    assert run.status_code == 409  # not approved (and the network is off in tests)


async def test_an_image_with_renditions_is_served_as_avif_or_webp(client):
    """ADR-028: the same URL answers a rendition the client accepts; the original on request."""
    import uuid

    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from lightwake_domain.persistence.models import Asset, AssetDerivative

    from . import conftest

    slug = (await client.post("/v1/projects", json={"title": "Renditions"})).json()["slug"]
    original = await upload(client, slug, 7)
    webp = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("r.webp", b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"2" * 16, "image/webp")},
        data={"kind": "frame"},
    )
    rendition = webp.json()["id"]
    engine = create_async_engine(conftest.OWNER)
    async with AsyncSession(engine) as s, s.begin():
        ws = (await s.get(Asset, uuid.UUID(original))).workspace_id
        await s.execute(
            update(Asset)
            .where(Asset.id == uuid.UUID(rendition))
            .values(origin="derived", width=640, height=360)
        )
        s.add(
            AssetDerivative(
                workspace_id=ws,
                original_asset_id=uuid.UUID(original),
                profile="img.webp.w640",
                profile_version=1,
                asset_id=uuid.UUID(rendition),
                metrics={"ssimulacra2": 81.0, "q": 80},
            )
        )
    await engine.dispose()

    modern = await client.get(f"/v1/assets/{original}?w=600", headers={"accept": "image/webp,*/*"})
    assert modern.status_code == 200 and modern.headers["content-type"] == "image/webp"
    assert "Accept" in modern.headers["vary"]
    old = await client.get(f"/v1/assets/{original}", headers={"accept": "image/png,*/*"})
    assert old.headers["content-type"] == "image/png"
    forced = await client.get(
        f"/v1/assets/{original}?original=true", headers={"accept": "image/webp"}
    )
    assert forced.headers["content-type"] == "image/png"
    listed = (await client.get(f"/v1/assets/{original}/derivatives")).json()
    assert [(d["profile"], d["width"], d["metrics"]["q"]) for d in listed] == [
        ("img.webp.w640", 640, 80)
    ]
