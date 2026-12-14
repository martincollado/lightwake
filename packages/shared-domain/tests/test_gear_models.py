# SPDX-License-Identifier: AGPL-3.0-or-later
"""The AI spec-sheet search and the instance catalogue (ADR-031 §6 bis): lookup before spending,
budget -> approve -> job -> proposed sheet, cap, never double-spend, review of regulatory fields,
reuse, firmware, roles and isolation. The researcher is always a fake: no network."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from lightwake_domain.ai.specs_researchers import FakeSpecsResearcher
from lightwake_domain.auth import Actor
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    BudgetError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from lightwake_domain.persistence.models import GearModel, Generation, Job, Workspace
from lightwake_domain.schemas import (
    GearEnrichIn,
    GearFromCatalogIn,
    GearModelFieldIn,
    GearModelProposalIn,
    GearModelReviewIn,
)
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import gear_models as svc
from lightwake_domain.services import provider_keys

SECRETS = "test-secrets-key"
OFFICIAL = "https://www.dji.com/global/testcopter-x1/specs"
SHOP = "https://shop.example.com/testcopter-x1"


def sheet(**over):
    fields = {
        "weight_g": {"value": 249, "source_url": OFFICIAL, "confidence": "high"},
        "drone_class": {"value": "C0", "source_url": SHOP, "confidence": "medium"},
        "sensor": {"value": "1/1.3-inch", "source_url": OFFICIAL, "confidence": "high"},
        "bogus": {"value": 1},
    }
    fields.update(over)
    return {"brand": "DJI", "model": "Testcopter X1", "category": "drone", "fields": fields}


def fake(**kw):
    return FakeSpecsResearcher(sheet(), **kw)


def factory_of(researcher):
    return lambda provider, key: researcher


@pytest.fixture
def app_sessions(engines):
    return async_sessionmaker(engines[1], expire_on_commit=False)


async def add_key(scope, owner, provider="anthropic"):
    async with scope(owner) as s:
        await provider_keys.set_key(
            s,
            owner,
            provider,
            "sk-test-key-0123456789",
            secrets_key=SECRETS,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )


async def ask(scope, owner, researcher, query="Testcopter X1", **kw):
    async with scope(owner) as s:
        return await svc.request_enrichment(
            s,
            owner,
            GearEnrichIn(query=query, category="drone", **kw),
            make_researcher=factory_of(researcher),
            network_enabled=True,
        )


async def approve_and_run(scope, owner, app_sessions, researcher, gen_id, network=True):
    async with scope(owner) as s:
        await svc.approve_enrichment(s, owner, gen_id, managed=())
    async with scope(owner) as s:
        return await svc.run_enrichment(
            s,
            app_sessions,
            owner,
            gen_id,
            factory_of(researcher),
            secrets_key=SECRETS,
            network_enabled=network,
        )


async def proposed_model(scope, owner, app_sessions, researcher=None):
    researcher = researcher or fake()
    out = await ask(scope, owner, researcher, force=True)
    result = await approve_and_run(scope, owner, app_sessions, researcher, out["generation"].id)
    return result["model_id"]


async def count(scope, owner, model):
    async with scope(owner) as s:
        return (await s.execute(select(func.count()).select_from(model))).scalar_one()


# ── Free first ──────────────────────────────────────────────────────────────


async def test_a_seed_match_spends_and_budgets_nothing(scope, owner):
    r = fake()
    async with scope(owner) as s:
        out = await svc.request_enrichment(
            s,
            owner,
            GearEnrichIn(query="Mini 4 Pro"),
            make_researcher=factory_of(r),
            network_enabled=True,
        )
    assert "dji-mini-4-pro" in [m["key"] for m in out["found"]]
    assert out["found"][0]["origin"] == "seed" and "generation" not in out
    assert await count(scope, owner, Generation) == 0 and r.calls == 0


async def test_force_skips_the_lookup(scope, owner):
    await add_key(scope, owner)
    out = await ask(scope, owner, fake(), query="Mini 4 Pro", force=True)
    assert out["generation"].status == "budgeted"


async def test_unavailable_reports_the_reason_and_budgets_nothing(scope, owner):
    r = fake()
    async with scope(owner) as s:
        a = await svc.availability(s, owner, network_enabled=True)
    assert a == {**a, "available": False, "reason": "no_key", "provider": None, "estimate": None}
    with pytest.raises(ConflictError) as no_key:
        await ask(scope, owner, r)
    assert no_key.value.context["reason"] == "no_key"

    await add_key(scope, owner)
    async with scope(owner) as s:
        off = await svc.availability(s, owner, network_enabled=False)
        ok = await svc.availability(s, owner, network_enabled=True)
    assert off["reason"] == "network_off" and off["provider"] == "anthropic"
    assert ok["available"] and ok["reason"] is None and ok["estimate"] == pytest.approx(0.12)
    with pytest.raises(ConflictError) as net:
        async with scope(owner) as s:
            await svc.request_enrichment(
                s,
                owner,
                GearEnrichIn(query="Testcopter X1"),
                make_researcher=factory_of(r),
                network_enabled=False,
            )
    assert net.value.context["reason"] == "network_off"
    assert await count(scope, owner, Generation) == 0 and r.calls == 0


async def test_provider_is_anthropic_with_its_key_else_gemini(scope, owner):
    await add_key(scope, owner, "gemini")
    async with scope(owner) as s:
        a = await svc.availability(s, owner, network_enabled=True)
    assert a["provider"] == "gemini" and a["estimate"] == pytest.approx(0.0485)
    await add_key(scope, owner, "anthropic")
    async with scope(owner) as s:
        assert (await svc.availability(s, owner, network_enabled=True))["provider"] == "anthropic"


# ── Budget -> approve -> job -> proposed ────────────────────────────────────


async def test_budget_does_not_approve_then_approval_queues_the_job_and_the_run_proposes(
    scope, owner, app_sessions
):
    await add_key(scope, owner)
    r = fake()
    out = await ask(scope, owner, r)
    gen = out["generation"]
    assert gen.kind == "gear_specs" and gen.status == "budgeted"
    assert gen.estimated_cost == Decimal("0.1200") and gen.project_id is None
    assert gen.target["gear_model_query"] == "Testcopter X1" and r.calls == 0
    assert await count(scope, owner, Job) == 0

    async with scope(owner) as s:
        approved = await svc.approve_enrichment(s, owner, gen.id, managed=())
        assert approved.status == "approved"
        job = (await s.execute(select(Job))).scalar_one()
        assert job.kind == "enrich_gear" and job.payload == {"generation_id": str(gen.id)}
    async with scope(owner) as s:
        result = await svc.run_enrichment(
            s,
            app_sessions,
            owner,
            gen.id,
            factory_of(r),
            secrets_key=SECRETS,
            network_enabled=True,
        )
    assert r.calls == 1 and result["fields"] == 3

    async with scope(owner) as s:
        status = await svc.enrichment_status(s, owner, gen.id)
    assert status["generation"]["status"] == "completed"
    assert status["generation"]["actual_cost"] == pytest.approx(0.09)
    m = status["model"]
    assert m["status"] == "proposed" and m["origin"] == "ai_search" and m["brand"] == "DJI"
    assert m["generation_id"] == str(gen.id) and m["searched_at"]
    assert set(m["fields"]) == {"weight_g", "drone_class", "sensor"}  # `bogus` was dropped
    assert m["fields"]["weight_g"] == {
        "value": 249,
        "source_url": OFFICIAL,
        "official": True,
        "confidence": "high",
    }
    assert m["flags"] == {"drone_class": "red"}  # class from a shop, not the maker
    assert {s_["url"] for s_ in m["sources"]} == {OFFICIAL, SHOP}


async def test_a_second_run_is_refused_and_pays_nothing(scope, owner, app_sessions):
    await add_key(scope, owner)
    r = fake()
    out = await ask(scope, owner, r)
    gen_id = out["generation"].id
    await approve_and_run(scope, owner, app_sessions, r, gen_id)
    async with scope(owner) as s:
        again = await svc.run_enrichment(
            s, app_sessions, owner, gen_id, factory_of(r), secrets_key=SECRETS, network_enabled=True
        )
    assert again == {"skipped": "completed"} and r.calls == 1
    assert await count(scope, owner, GearModel) == 1


async def test_an_unapproved_generation_is_never_run(scope, owner, app_sessions):
    await add_key(scope, owner)
    r = fake()
    out = await ask(scope, owner, r)
    async with scope(owner) as s:
        res = await svc.run_enrichment(
            s,
            app_sessions,
            owner,
            out["generation"].id,
            factory_of(r),
            secrets_key=SECRETS,
            network_enabled=True,
        )
    assert res == {"skipped": "budgeted"} and r.calls == 0


async def test_a_provider_failure_is_recorded_and_a_retry_does_not_call_again(
    scope, owner, app_sessions
):
    await add_key(scope, owner)
    r = FakeSpecsResearcher(sheet(), fail=True)
    out = await ask(scope, owner, r)
    res = await approve_and_run(scope, owner, app_sessions, r, out["generation"].id)
    assert "failed" in res and r.calls == 1
    async with scope(owner) as s:
        gen = await s.get(Generation, out["generation"].id)
        assert gen.status == "failed" and "ProviderError" in gen.error and gen.actual_cost is None
        retry = await svc.run_enrichment(
            s,
            app_sessions,
            owner,
            gen.id,
            factory_of(r),
            secrets_key=SECRETS,
            network_enabled=True,
        )
    assert retry == {"skipped": "failed"} and r.calls == 1
    assert await count(scope, owner, GearModel) == 0


async def test_network_off_at_run_time_fails_the_generation_without_calling(
    scope, owner, app_sessions
):
    await add_key(scope, owner)
    r = fake()
    out = await ask(scope, owner, r)
    res = await approve_and_run(scope, owner, app_sessions, r, out["generation"].id, network=False)
    assert "disabled" in res["failed"] and r.calls == 0
    async with scope(owner) as s:
        assert (await s.get(Generation, out["generation"].id)).status == "failed"


async def test_a_missing_key_at_run_time_fails_without_calling(scope, owner, app_sessions):
    await add_key(scope, owner)
    r = fake()
    out = await ask(scope, owner, r)
    async with scope(owner) as s:
        await provider_keys.delete_key(s, owner, "anthropic")
    res = await approve_and_run(scope, owner, app_sessions, r, out["generation"].id)
    assert "failed" in res and r.calls == 0


async def test_an_answer_without_usable_fields_stores_no_sheet_but_records_the_cost(
    scope, owner, app_sessions
):
    await add_key(scope, owner)
    r = FakeSpecsResearcher({"brand": "DJI", "model": "X", "fields": {"bogus": {"value": 1}}})
    out = await ask(scope, owner, r)
    res = await approve_and_run(scope, owner, app_sessions, r, out["generation"].id)
    assert res == {"fields": 0}
    async with scope(owner) as s:
        gen = await s.get(Generation, out["generation"].id)
        assert gen.status == "completed" and gen.error == "no_fields" and gen.actual_cost
    assert await count(scope, owner, GearModel) == 0


# ── The cap ─────────────────────────────────────────────────────────────────


async def test_the_monthly_cap_stops_budgeting_and_approving(scope, owner):
    await add_key(scope, owner)
    out = await ask(scope, owner, fake())  # budgeted while there is no cap
    async with scope(owner) as s:
        ws = await s.get(Workspace, owner.workspace_id)
        ws.settings = {"monthly_cap_usd": 0.05}
    async with scope(owner) as s:
        a = await svc.availability(s, owner, network_enabled=True)
    assert a["available"] is False and a["reason"] == "cap_reached"
    with pytest.raises(ConflictError) as e:
        await ask(scope, owner, fake(), query="Another X2")
    assert e.value.context["reason"] == "cap_reached"
    with pytest.raises(BudgetError):
        async with scope(owner) as s:
            await svc.approve_enrichment(s, owner, out["generation"].id, managed=())
    assert await count(scope, owner, Job) == 0


# ── Review ──────────────────────────────────────────────────────────────────


async def test_review_refuses_red_regulatory_fields_without_the_flag(scope, owner, app_sessions):
    await add_key(scope, owner)
    mid = await proposed_model(scope, owner, app_sessions)
    with pytest.raises(ValidationError) as e:
        async with scope(owner) as s:
            await svc.review(s, owner, mid, GearModelReviewIn())
    assert e.value.context["fields"] == ["drone_class"]
    async with scope(owner) as s:
        assert (await svc.get_model(s, owner, mid)).status == "proposed"

    async with scope(owner) as s:
        m = await svc.review(s, owner, mid, GearModelReviewIn(accept_unofficial_regulatory=True))
    assert m.status == "accepted" and m.accepted_by and m.accepted_at
    assert m.weight_g == 249 and m.drone_class == "C0" and m.specs == {"sensor": "1/1.3-inch"}
    assert m.fields["drone_class"]["accepted_unofficial"] is True
    assert "accepted_unofficial" not in m.fields["weight_g"]


async def test_official_regulatory_fields_need_no_flag_and_edits_make_them_red_again(
    scope, owner, app_sessions
):
    await add_key(scope, owner)
    r = FakeSpecsResearcher(
        sheet(drone_class={"value": "C0", "source_url": OFFICIAL, "confidence": "high"})
    )
    mid = await proposed_model(scope, owner, app_sessions, r)
    with pytest.raises(ValidationError):  # the owner types another weight: no source any more
        async with scope(owner) as s:
            await svc.review(s, owner, mid, GearModelReviewIn(fields={"weight_g": 248}))
    with pytest.raises(ValidationError):  # not a field of a drone
        async with scope(owner) as s:
            await svc.review(s, owner, mid, GearModelReviewIn(fields={"focal_min_mm": 24}))
    with pytest.raises(ValidationError):  # not a number
        async with scope(owner) as s:
            await svc.review(s, owner, mid, GearModelReviewIn(fields={"sensor": 5}))
    async with scope(owner) as s:
        m = await svc.review(
            s, owner, mid, GearModelReviewIn(fields={"weight_g": 249, "sensor": None})
        )  # unchanged value keeps its source; null drops a field
    assert m.status == "accepted" and "sensor" not in m.fields and m.specs == {}
    assert m.fields["weight_g"]["official"] is True


async def test_a_reviewed_sheet_cannot_be_reviewed_twice_and_a_duplicate_is_a_conflict(
    scope, owner, app_sessions
):
    await add_key(scope, owner)
    first = await proposed_model(scope, owner, app_sessions)
    async with scope(owner) as s:
        await svc.review(s, owner, first, GearModelReviewIn(accept_unofficial_regulatory=True))
    with pytest.raises(ConflictError):
        async with scope(owner) as s:
            await svc.review(s, owner, first, GearModelReviewIn(accept_unofficial_regulatory=True))
    second = await proposed_model(scope, owner, app_sessions)
    with pytest.raises(ConflictError):  # same brand + model, case-insensitive
        async with scope(owner) as s:
            await svc.review(
                s,
                owner,
                second,
                GearModelReviewIn(
                    accept_unofficial_regulatory=True, brand="dji", model="TESTCOPTER x1"
                ),
            )
    async with scope(owner) as s:
        rejected = await svc.reject(s, owner, second)
    assert rejected.status == "rejected"
    with pytest.raises(ConflictError):
        async with scope(owner) as s:
            await svc.reject(s, owner, second)


async def test_an_accepted_sheet_is_found_without_spending_and_makes_a_piece(
    scope, owner, app_sessions
):
    await add_key(scope, owner)
    mid = await proposed_model(scope, owner, app_sessions)
    async with scope(owner) as s:
        await svc.review(s, owner, mid, GearModelReviewIn(accept_unofficial_regulatory=True))
    before = await count(scope, owner, Generation)
    r = fake()
    async with scope(owner) as s:
        out = await svc.request_enrichment(
            s,
            owner,
            GearEnrichIn(query="testcopter x1"),
            make_researcher=factory_of(r),
            network_enabled=True,
        )
        merged = await svc.search_catalog(s, owner, "testcopter")
        seed_still = await svc.search_catalog(s, owner, "mini 4 pro")
    assert [m["origin"] for m in out["found"]] == ["instance"] and r.calls == 0
    assert out["found"][0]["model_id"] == mid and out["found"][0]["drone_class"] == "C0"
    assert merged[0]["key"] == f"model:{mid}" and "summary" in merged[0]
    assert any(m["key"] == "dji-mini-4-pro" for m in seed_still)  # the seed row keeps its shape
    assert await count(scope, owner, Generation) == before

    async with scope(owner) as s:
        [item] = await gear_svc.create_from_catalog(
            s, owner, GearFromCatalogIn(catalog_key=f"model:{mid}")
        )
    assert item.name == "DJI Testcopter X1" and item.weight_g == 249 and item.drone_class == "C0"
    assert item.catalog_key == f"model:{mid}"


# ── Firmware ────────────────────────────────────────────────────────────────


async def test_firmware_mode_updates_the_accepted_model_and_raises_the_alert(
    scope, owner, app_sessions
):
    await add_key(scope, owner)
    mid = await proposed_model(scope, owner, app_sessions)
    with pytest.raises(ConflictError):  # only an accepted model can be checked
        await ask(scope, owner, fake(), mode="firmware", model_id=mid)
    async with scope(owner) as s:
        await svc.review(s, owner, mid, GearModelReviewIn(accept_unofficial_regulatory=True))
        [item] = await gear_svc.create_from_catalog(
            s, owner, GearFromCatalogIn(catalog_key=f"model:{mid}")
        )
        await gear_svc.update_item(s, owner, item.id, firmware_patch("v01.00.0100"))

    fw = FakeSpecsResearcher(
        {"fields": {"latest_firmware": {"value": "v01.02.0300", "source_url": OFFICIAL}}}
    )
    out = await ask(scope, owner, fw, query="xx", mode="firmware", model_id=mid)
    assert out["generation"].target["mode"] == "firmware"
    assert fw.queries == []  # budgeted only
    res = await approve_and_run(scope, owner, app_sessions, fw, out["generation"].id)
    assert res["latest_firmware"] == "v01.02.0300"
    assert fw.queries == [("DJI Testcopter X1", "drone", "firmware")]

    async with scope(owner) as s:
        m = await svc.get_model(s, owner, mid)
        latest = m.specs["latest_firmware"]
        alerts = await gear_svc.alerts(s, owner, date(2026, 12, 1))
        assert await count(scope, owner, GearModel) == 1  # firmware adds no sheet
    assert latest["value"] == "v01.02.0300" and latest["source_url"] == OFFICIAL
    assert latest["searched_at"]
    [alert] = [a for a in alerts if a["kind"] == "firmware_outdated"]
    assert alert["severity"] == "warn" and alert["item_id"] == str(item.id)
    assert (
        alert["params"]["current"] == "v01.00.0100" and alert["params"]["latest"] == "v01.02.0300"
    )

    # the same version (case and a leading v do not matter): no alert
    async with scope(owner) as s:
        await gear_svc.update_item(s, owner, item.id, firmware_patch("01.02.0300"))
        alerts = await gear_svc.alerts(s, owner, date(2026, 12, 1))
    assert not [a for a in alerts if a["kind"] == "firmware_outdated"]
    # and the latest firmware is not copied into a piece made from the sheet
    async with scope(owner) as s:
        [again] = await gear_svc.create_from_catalog(
            s, owner, GearFromCatalogIn(catalog_key=f"model:{mid}")
        )
    assert "latest_firmware" not in again.specs


def firmware_patch(version: str):
    from lightwake_domain.schemas import GearItemPatch

    return GearItemPatch(firmware_version=version)


# ── MCP proposals ───────────────────────────────────────────────────────────


def proposal(**over):
    data = {
        "brand": "DJI",
        "model": "Testcopter X1",
        "category": "drone",
        "fields": {
            "weight_g": GearModelFieldIn(value=249, source_url=OFFICIAL, confidence="high"),
            "mtom_g": GearModelFieldIn(value=250, source_url=SHOP),
        },
    }
    data.update(over)
    return GearModelProposalIn(**data)


async def test_propose_from_mcp_is_idempotent_unspent_and_flags_unofficial(scope, owner):
    async with scope(owner) as s:
        a = await svc.propose_from_mcp(s, owner, proposal())
        b = await svc.propose_from_mcp(
            s,
            owner,
            proposal(fields={"weight_g": GearModelFieldIn(value=249, source_url=OFFICIAL)}),
        )
        out = svc.model_out(b)
    assert a.id == b.id and await count(scope, owner, GearModel) == 1
    assert out["origin"] == "mcp" and out["status"] == "proposed" and out["generation_id"] is None
    assert set(out["fields"]) == {"weight_g"} and out["flags"] == {}
    assert await count(scope, owner, Generation) == 0
    async with scope(owner) as s:
        c = await svc.propose_from_mcp(s, owner, proposal())
        assert svc.model_out(c)["flags"] == {"mtom_g": "red"}


async def test_propose_from_mcp_validates(scope, owner):
    with pytest.raises(ValidationError):
        async with scope(owner) as s:
            await svc.propose_from_mcp(
                s, owner, proposal(fields={"focal_min_mm": GearModelFieldIn(value=24)})
            )
    with pytest.raises(ValidationError):
        async with scope(owner) as s:
            await svc.propose_from_mcp(
                s, owner, proposal(fields={"weight_g": GearModelFieldIn(value="heavy")})
            )
    assert await count(scope, owner, GearModel) == 0


# ── Roles and isolation ─────────────────────────────────────────────────────


async def test_viewer_and_client_cannot_write_but_viewer_reads(scope, owner, app_sessions):
    await add_key(scope, owner)
    mid = await proposed_model(scope, owner, app_sessions)
    for role in (Role.VIEWER, Role.CLIENT):
        who = Actor(workspace_id=owner.workspace_id, user_id=f"u-{role}", role=role)
        async with scope(who) as s:
            with pytest.raises(ForbiddenError):
                await svc.request_enrichment(
                    s,
                    who,
                    GearEnrichIn(query="Testcopter X1"),
                    make_researcher=factory_of(fake()),
                    network_enabled=True,
                )
            with pytest.raises(ForbiddenError):
                await svc.review(s, who, mid, GearModelReviewIn())
            with pytest.raises(ForbiddenError):
                await svc.propose_from_mcp(s, who, proposal())
            with pytest.raises(ForbiddenError):
                await svc.approve_enrichment(s, who, mid, managed=())
    viewer = Actor(workspace_id=owner.workspace_id, user_id="v", role=Role.VIEWER)
    async with scope(viewer) as s:
        assert [str(m.id) for m in await svc.list_models(s, viewer)] == [mid]
        assert (await svc.availability(s, viewer, network_enabled=True))["available"]


async def test_another_workspace_sees_and_touches_nothing(scope, owner, stranger, app_sessions):
    await add_key(scope, owner)
    r = fake()
    out = await ask(scope, owner, r)
    gen_id = out["generation"].id
    await approve_and_run(scope, owner, app_sessions, r, gen_id)
    async with scope(owner) as s:
        mid = (await svc.list_models(s, owner))[0].id
    async with scope(stranger) as s:
        assert await svc.list_models(s, stranger) == []
        with pytest.raises(NotFoundError):
            await svc.get_model(s, stranger, mid)
        with pytest.raises(NotFoundError):
            await svc.review(s, stranger, mid, GearModelReviewIn(accept_unofficial_regulatory=True))
        with pytest.raises(NotFoundError):
            await svc.enrichment_status(s, stranger, gen_id)
        with pytest.raises(NotFoundError):
            await svc.approve_enrichment(s, stranger, gen_id, managed=())
        with pytest.raises(NotFoundError):
            await svc.request_enrichment(
                s,
                stranger,
                GearEnrichIn(query="x y", mode="firmware", model_id=mid),
                make_researcher=factory_of(r),
                network_enabled=True,
            )
        assert (await svc.availability(s, stranger, network_enabled=True))["reason"] == "no_key"
    # a stranger's run of someone else's generation does nothing
    async with scope(stranger) as s:
        res = await svc.run_enrichment(
            s,
            app_sessions,
            stranger,
            gen_id,
            factory_of(r),
            secrets_key=SECRETS,
            network_enabled=True,
        )
    assert res == {"skipped": "generation not found"} and r.calls == 1


async def test_other_kinds_of_generation_do_not_pass_through_the_gear_endpoints(scope, owner):
    from lightwake_domain.ai.generators import FakeGenerator
    from lightwake_domain.services import generations

    async with scope(owner) as s:
        gen = await generations.budget(s, owner, "image", {}, {"prompt": "x"}, FakeGenerator())
        with pytest.raises(NotFoundError):
            await svc.approve_enrichment(s, owner, gen.id, managed=())
        with pytest.raises(NotFoundError):
            await svc.enrichment_status(s, owner, gen.id)


async def test_vertex_instance_uses_gemini_only_and_prices_the_chosen_model(scope, owner):
    await add_key(scope, owner, "anthropic")  # a leftover Claude key is ignored on Vertex
    managed = frozenset({"gemini"})
    async with scope(owner) as s:
        a = await svc.availability(
            s,
            owner,
            network_enabled=True,
            managed_providers=managed,
            research_model="gemini-4-neon",
        )
    assert a["available"] and a["provider"] == "gemini"
    # 20k in x 3.30/M + 3k out x 16.50/M (regional) + one grounded prompt 0.035
    assert a["estimate"] == pytest.approx(0.1505)
