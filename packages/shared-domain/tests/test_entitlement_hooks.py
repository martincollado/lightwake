# SPDX-License-Identifier: AGPL-3.0-or-later
"""The base asks the extension points before it adds something (ADR-046): projects, storage, the
animatic, the MCP and paid AI. Every hook is exercised with a Community answer (nothing refused)
and with a fake edition that refuses, as the app role under RLS."""

from decimal import Decimal
import uuid

import pytest

from lightwake_domain import exchange
from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.enums import AssetKind, AssetOrigin
from lightwake_domain.errors import EntitlementDeniedError
from lightwake_domain.extensions import get_extensions, reset_extensions
from lightwake_domain.extensions.protocols import (
    ANIMATIC,
    MCP,
)
from lightwake_domain.integrations import Origin
from lightwake_domain.schemas import ProjectIn, ProjectPatch
from lightwake_domain.services import entitlements, media, open_exports, runner_packages
from lightwake_domain.services import generations as g
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.storage import LocalStorage
from lightwake_domain.testing_entitlements import (
    LimitedEntitlements,
    OldEntitlements,
    RecordingMetering,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture(autouse=True)
def _fresh_registry():
    reset_extensions()
    yield
    reset_extensions()


def _project(title: str) -> ProjectIn:
    return ProjectIn(title=title)


# ── Community and old plugins: nothing is refused ───────────────────────────


async def test_community_refuses_nothing(scope, owner, tmp_path):
    async with scope(owner) as s:
        for n in range(8):  # well past any plan size
            await projects_svc.create_project(s, owner, _project(f"P{n}"))
        await media.store_asset(
            s, owner, LocalStorage(tmp_path), PNG, kind=AssetKind.REFERENCE, mime="image/png"
        )
        await entitlements.require_capability(owner.workspace_id, MCP)
        await entitlements.require_capability(owner.workspace_id, ANIMATIC)
        gen = await g.budget(
            s, owner, "image", {}, {"prompt": "x"}, FakeGenerator(provider="gemini")
        )
        await g.approve(s, owner, gen.id, managed={"gemini"})  # instance AI, Community: free


async def test_a_plugin_without_the_new_questions_is_answered_unlimited(scope, owner):
    get_extensions().entitlements = OldEntitlements()
    async with scope(owner) as s:
        await projects_svc.create_project(s, owner, _project("A"))
        await projects_svc.create_project(s, owner, _project("B"))
    await entitlements.require_capability(owner.workspace_id, MCP)


# ── Active projects ─────────────────────────────────────────────────────────


async def test_creating_a_project_over_the_limit_is_refused_with_a_stable_code(scope, owner):
    get_extensions().entitlements = LimitedEntitlements(projects=2)
    async with scope(owner) as s:
        await projects_svc.create_project(s, owner, _project("A"))
        await projects_svc.create_project(s, owner, _project("B"))
        with pytest.raises(EntitlementDeniedError) as exc:
            await projects_svc.create_project(s, owner, _project("C"))
    assert exc.value.code == "project_limit"
    assert exc.value.upgradable is True
    assert exc.value.context == {"limit": 2, "used": 2}


async def test_the_upgradable_flag_is_the_plugins_answer(scope, owner):
    get_extensions().entitlements = LimitedEntitlements(projects=0, upgradable=False)
    async with scope(owner) as s:
        with pytest.raises(EntitlementDeniedError) as exc:
            await projects_svc.create_project(s, owner, _project("A"))
    assert exc.value.upgradable is False


async def test_archived_projects_do_not_count_and_reactivating_takes_a_slot(scope, owner):
    get_extensions().entitlements = LimitedEntitlements(projects=1)
    async with scope(owner) as s:
        a = await projects_svc.create_project(s, owner, _project("A"))
        await projects_svc.update_project(s, owner, a.slug, ProjectPatch(status="archived"))
        b = await projects_svc.create_project(s, owner, _project("B"))  # A is archived: a slot
        with pytest.raises(EntitlementDeniedError) as exc:
            await projects_svc.update_project(s, owner, a.slug, ProjectPatch(status="editing"))
        assert exc.value.code == "project_limit"
        # changing anything else about the archived one, or moving the active one, is not refused
        await projects_svc.update_project(s, owner, a.slug, ProjectPatch(note="still archived"))
        await projects_svc.update_project(s, owner, b.slug, ProjectPatch(status="shooting"))
        await projects_svc.update_project(s, owner, b.slug, ProjectPatch(status="archived"))
        await projects_svc.update_project(s, owner, a.slug, ProjectPatch(status="editing"))


async def test_a_workspace_over_its_limit_keeps_everything(scope, owner):
    """A downgrade leaves 3 active projects under a limit of 1: they stay, only additions stop."""
    async with scope(owner) as s:
        for n in range(3):
            await projects_svc.create_project(s, owner, _project(f"P{n}"))
    get_extensions().entitlements = LimitedEntitlements(projects=1)
    async with scope(owner) as s:
        assert len(await projects_svc.list_projects(s, owner)) == 3
        with pytest.raises(EntitlementDeniedError):
            await projects_svc.create_project(s, owner, _project("New"))


async def test_the_limit_is_per_workspace(scope, owner, stranger):
    get_extensions().entitlements = LimitedEntitlements(projects=1)
    async with scope(owner) as s:
        await projects_svc.create_project(s, owner, _project("Mine"))
    async with scope(stranger) as s:  # the other workspace has its own count (RLS)
        await projects_svc.create_project(s, stranger, _project("Theirs"))


# ── Storage ─────────────────────────────────────────────────────────────────


async def test_an_upload_over_the_storage_limit_is_refused_before_it_is_written(
    scope, owner, tmp_path
):
    store = LocalStorage(tmp_path)
    get_extensions().entitlements = LimitedEntitlements(storage=len(PNG) * 2 + 1)
    async with scope(owner) as s:
        await media.store_asset(s, owner, store, PNG, kind=AssetKind.REFERENCE, mime="image/png")
        await media.store_asset(
            s, owner, store, PNG + b"1", kind=AssetKind.REFERENCE, mime="image/png"
        )
        before = sorted(tmp_path.rglob("*.png"))
        with pytest.raises(EntitlementDeniedError) as exc:
            await media.store_asset(
                s, owner, store, PNG + b"22", kind=AssetKind.REFERENCE, mime="image/png"
            )
        assert sorted(tmp_path.rglob("*.png")) == before  # nothing was written
    assert exc.value.code == "storage_limit" and exc.value.upgradable is True
    assert exc.value.context["limit"] == len(PNG) * 2 + 1
    assert exc.value.context["used"] == len(PNG) * 2 + 1


async def test_platform_files_are_never_refused_for_storage(scope, owner, tmp_path):
    get_extensions().entitlements = LimitedEntitlements(storage=1)
    async with scope(owner) as s:
        mix = await media.store_asset(
            s,
            owner,
            LocalStorage(tmp_path),
            b"ID3" + b"0" * 32,
            kind=AssetKind.MIX,
            mime="audio/mpeg",
        )
    assert mix.kind == AssetKind.MIX


async def test_a_generated_result_is_stored_even_over_the_limit(scope, owner, tmp_path):
    """The provider was already paid when the bytes arrive: refusing would lose the result."""
    get_extensions().entitlements = LimitedEntitlements(storage=1)
    async with scope(owner) as s:
        asset = await media.store_asset(
            s,
            owner,
            LocalStorage(tmp_path),
            PNG,
            kind=AssetKind.FRAME,
            mime="image/png",
            origin=AssetOrigin.GENERATED,
        )
    assert asset.bytes == len(PNG)


# ── Capabilities: the animatic and the MCP ─────────────────────────────────


async def test_the_animatic_exports_are_refused_when_the_plan_lacks_them(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
    get_extensions().entitlements = LimitedEntitlements(denied=frozenset({ANIMATIC}))
    async with scope(owner) as s:
        with pytest.raises(EntitlementDeniedError) as exc:
            await open_exports.export_otio(s, owner, project.slug)
        assert exc.value.code == "feature_unavailable"
        assert exc.value.context == {"feature": ANIMATIC} and exc.value.upgradable is True
        with pytest.raises(EntitlementDeniedError):
            await runner_packages.create_package(s, owner, project.slug)
        # the rest of the project is untouched
        assert (await exchange.export_project(s, owner, project.slug))["shots"]


async def test_one_denied_capability_does_not_deny_another(owner):
    get_extensions().entitlements = LimitedEntitlements(denied=frozenset({MCP}))
    await entitlements.require_capability(owner.workspace_id, ANIMATIC)
    with pytest.raises(EntitlementDeniedError) as exc:
        await entitlements.require_capability(owner.workspace_id, MCP)
    assert exc.value.code == "feature_unavailable"


# ── AI usage ────────────────────────────────────────────────────────────────


async def _budgeted(s, owner, n: int = 1):
    return [
        await g.budget(
            s,
            owner,
            "image",
            {"shot": "1.1"},
            {"prompt": f"p{i}"},
            FakeGenerator(provider="gemini"),
        )
        for i in range(n)
    ]


async def test_approving_charges_the_estimate_with_the_origin_and_an_idempotency_key(scope, owner):
    meter = get_extensions().metering = RecordingMetering()
    async with scope(owner) as s:
        instance, own = await _budgeted(s, owner, 2)
        await g.approve(s, owner, instance.id, managed={"gemini"})
        await g.approve(s, owner, own.id, managed=())
    first, second = meter.charges
    assert first.origin is Origin.INSTANCE and second.origin is Origin.WORKSPACE
    assert first.workspace_id == owner.workspace_id
    assert first.reference == f"generation:{instance.id}"
    assert (first.estimated_cost, first.cost_unit) == (Decimal("0.05"), "USD")
    assert (first.provider, first.kind) == ("gemini", "image")
    assert first.reference != second.reference


async def test_a_refused_charge_approves_nothing(scope, owner):
    get_extensions().metering = RecordingMetering(refuse="credits_cap_reached", upgradable=True)
    async with scope(owner) as s:
        [gen] = await _budgeted(s, owner)
        with pytest.raises(EntitlementDeniedError) as exc:
            await g.approve(s, owner, gen.id, managed={"gemini"})
        await s.refresh(gen)
        assert gen.status == "budgeted" and gen.approved_at is None
    assert exc.value.code == "credits_cap_reached" and exc.value.upgradable is True


async def test_the_default_refusal_code_is_credits_insufficient(scope, owner):
    get_extensions().metering = RecordingMetering(refuse="")
    async with scope(owner) as s:
        [gen] = await _budgeted(s, owner)
        with pytest.raises(EntitlementDeniedError) as exc:
            await g.approve(s, owner, gen.id, managed={"gemini"})
    assert exc.value.code == "credits_insufficient"


async def test_the_workspaces_own_key_is_never_stopped(scope, owner):
    """Even a metering that says no: an own-key generation costs nothing and is not blocked."""
    meter = get_extensions().metering = RecordingMetering(refuse="credits_insufficient")
    async with scope(owner) as s:
        [gen] = await _budgeted(s, owner)
        approved = await g.approve(s, owner, gen.id, managed=())  # the instance serves nobody
    assert approved.status == "approved"
    assert [c.origin for c in meter.charges] == [Origin.WORKSPACE]


async def test_a_batch_is_charged_all_or_none_and_can_be_approved_later(scope, owner, example_v0):
    meter = get_extensions().metering = RecordingMetering(refuse_call=3)
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        doc = await exchange.export_project(s, owner, project.slug)
        codes = [sh["code"] for sh in doc["shots"]][:3]
        batch = await g.budget_batch(
            s, owner, project.slug, codes, FakeGenerator(provider="gemini")
        )
        batch_id = uuid.UUID(str(batch[0].target["batch_id"]))
        with pytest.raises(EntitlementDeniedError):
            await g.approve_batch(s, owner, batch_id, project.slug, managed={"gemini"})
        for gen in batch:
            await s.refresh(gen)
        assert {gen.status for gen in batch} == {"budgeted"}
        assert len(meter.charges) == 3
        assert meter.refunds == [c.reference for c in meter.charges[:2]]  # the two already taken
        assert meter.active == set()
        # credits arrive: the same batch is approved, and every image is charged AGAIN
        meter.refuse_call = None
        approved = await g.approve_batch(s, owner, batch_id, project.slug, managed={"gemini"})
    assert len(approved) == 3
    assert [r.charged for r in meter.results[3:]] == [7, 7, 7]
    assert meter.active == {c.reference for c in meter.charges[3:]}


async def test_a_refund_that_raises_does_not_hide_the_refusal_nor_the_failure(scope, owner):
    class BrokenRefund(RecordingMetering):
        async def refund(self, workspace_id, reference):
            raise RuntimeError("billing store is down")

    get_extensions().metering = BrokenRefund()
    bad = FakeGenerator(provider="gemini", fail=True)
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, bad)
        await g.approve(s, owner, gen.id, managed={"gemini"})
        done, _ = await g.run(s, owner, gen.id, bad)
        assert done.status == "failed"  # recorded, not left running
        # discarding an approved one lets the error out instead: the caller can retry the discard
        other = await g.budget(s, owner, "image", {}, {"prompt": "y"}, bad)
        await g.approve(s, owner, other.id, managed={"gemini"})
        with pytest.raises(RuntimeError):
            await g.discard(s, owner, other.id)


async def test_a_batch_discard_whose_refund_breaks_takes_the_charges_back_again(
    scope, owner, example_v0
):
    """All or none: the second refund raises, so the first is charged again and nothing moves."""

    class SecondRefundBreaks(RecordingMetering):
        async def refund(self, workspace_id, reference):
            if self.refunds:
                raise RuntimeError("billing store is down")
            await super().refund(workspace_id, reference)

    meter = get_extensions().metering = SecondRefundBreaks()
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        doc = await exchange.export_project(s, owner, project.slug)
        codes = [sh["code"] for sh in doc["shots"]][:2]
        batch = await g.budget_batch(
            s, owner, project.slug, codes, FakeGenerator(provider="gemini")
        )
        batch_id = uuid.UUID(str(batch[0].target["batch_id"]))
        await g.approve_batch(s, owner, batch_id, project.slug, managed={"gemini"})
        charged = set(meter.active)
        with pytest.raises(RuntimeError):
            await g.discard_batch(s, owner, batch_id, project.slug, managed={"gemini"})
        for gen in batch:
            await s.refresh(gen)
        assert {gen.status for gen in batch} == {"approved"}
    assert len(meter.refunds) == 1
    assert len(charged) == 2 and meter.active == charged  # the one given back was taken again


async def test_discarding_what_was_approved_gives_the_charge_back(scope, owner):
    meter = get_extensions().metering = RecordingMetering()
    async with scope(owner) as s:
        waiting, approved = await _budgeted(s, owner, 2)
        await g.approve(s, owner, approved.id, managed={"gemini"})
        await g.discard(s, owner, waiting.id)  # never charged: nothing to give back
        assert meter.refunds == []
        await g.discard(s, owner, approved.id)
    assert meter.refunds == [f"generation:{approved.id}"]


async def test_a_failed_run_gives_the_charge_back(scope, owner):
    meter = get_extensions().metering = RecordingMetering()
    bad = FakeGenerator(provider="gemini", fail=True)
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, bad)
        await g.approve(s, owner, gen.id, managed={"gemini"})
        done, _ = await g.run(s, owner, gen.id, bad)
    assert done.status == "failed"
    assert meter.refunds == [f"generation:{gen.id}"]


async def test_a_successful_run_keeps_the_charge(scope, owner):
    meter = get_extensions().metering = RecordingMetering()
    good = FakeGenerator(provider="gemini")
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, good)
        await g.approve(s, owner, gen.id, managed={"gemini"})
        done, _ = await g.run(s, owner, gen.id, good)
    assert done.status == "completed" and meter.refunds == []


async def test_a_broken_metering_fails_the_approval_instead_of_giving_free_ai(scope, owner):
    class Down(RecordingMetering):
        async def charge(self, usage):
            raise RuntimeError("billing store is down")

    get_extensions().metering = Down()
    async with scope(owner) as s:
        [gen] = await _budgeted(s, owner)
        with pytest.raises(RuntimeError):
            await g.approve(s, owner, gen.id, managed={"gemini"})
        await s.refresh(gen)
        assert gen.status == "budgeted"


def test_origin_follows_what_the_instance_serves():
    assert entitlements.origin_of("gemini", {"gemini"}) is Origin.INSTANCE
    assert entitlements.origin_of("gemini", set()) is Origin.WORKSPACE
    assert entitlements.origin_of("elevenlabs", {"gemini"}) is Origin.WORKSPACE
    # the instance never serves a provider whose registry entry has no instance origin
    assert entitlements.origin_of("elevenlabs", {"elevenlabs"}) is Origin.WORKSPACE
