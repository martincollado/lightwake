# SPDX-License-Identifier: AGPL-3.0-or-later
"""`enrich_gear` (ADR-031 §6 bis) through the real job loop: the claim is committed before the paid
call, a duplicate or retried job never pays twice, and without AI configuration nothing runs."""

from sqlalchemy import select

from lightwake_domain.ai.specs_researchers import FakeSpecsResearcher
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.persistence.models import GearModel, Generation, Job
from lightwake_domain.schemas import GearEnrichIn
from lightwake_domain.services import gear_models, jobs, provider_keys
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.runner import AIConfig, process_one

SECRETS = "test-secrets-key"
OFFICIAL = "https://www.dji.com/global/testcopter-x1/specs"
SHEET = {
    "brand": "DJI",
    "model": "Testcopter X1",
    "category": "drone",
    "fields": {
        "weight_g": {"value": 249, "source_url": OFFICIAL, "confidence": "high"},
        "sensor": {"value": "1/1.3-inch", "source_url": OFFICIAL, "confidence": "high"},
    },
}


async def _approved(scope, owner, researcher):
    """A key, a budgeted generation and its approval (which queues the job)."""
    async with scope(owner) as s:
        await provider_keys.set_key(
            s,
            owner,
            "anthropic",
            "sk-test-key-0123456789",
            secrets_key=SECRETS,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
    async with scope(owner) as s:
        out = await gear_models.request_enrichment(
            s,
            owner,
            GearEnrichIn(query="Testcopter X1", category="drone"),
            make_researcher=lambda provider, key: researcher,
            network_enabled=True,
        )
        gen_id = out["generation"].id
    async with scope(owner) as s:
        await gear_models.approve_enrichment(s, owner, gen_id, managed=())
    return gen_id


async def _drain(owner_factory, app_factory, storage, make_http, ai):
    async with make_http(lambda r: None) as http:
        while await process_one(owner_factory, app_factory, storage, http, HANDLERS, ai=ai):
            pass


async def test_the_job_runs_the_researcher_once_and_stores_a_proposed_sheet(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    r = FakeSpecsResearcher(SHEET)
    gen_id = await _approved(scope, owner, r)
    keys = []

    def make(provider, key):
        keys.append((provider, key))
        return r

    ai = AIConfig(network_enabled=True, secrets_key=SECRETS, researcher=make)
    await _drain(owner_factory, app_factory, storage, make_http, ai)
    assert r.calls == 1 and keys == [("anthropic", "sk-test-key-0123456789")]
    async with scope(owner) as s:
        gen = await s.get(Generation, gen_id)
        assert gen.status == "completed" and gen.actual_cost is not None
        [model] = (await s.execute(select(GearModel))).scalars()
        assert model.status == "proposed" and model.generation_id == gen_id
        assert model.fields["weight_g"]["official"] is True and model.sources
        job = (await s.execute(select(Job))).scalar_one()
        assert job.status == "done" and job.result["fields"] == 2

    # a duplicate job for the same generation (or a requeued one) is harmless
    async with scope(owner) as s:
        await jobs.enqueue(s, owner, "enrich_gear", {"generation_id": str(gen_id)})
    await _drain(owner_factory, app_factory, storage, make_http, ai)
    assert r.calls == 1
    async with scope(owner) as s:
        assert len(list((await s.execute(select(GearModel))).scalars())) == 1
        done = [j.result for j in (await s.execute(select(Job))).scalars()]
    assert {"skipped": "completed"} in done


async def test_a_provider_failure_ends_the_job_without_a_retry_that_would_pay_again(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    r = FakeSpecsResearcher(SHEET, fail=True)
    gen_id = await _approved(scope, owner, r)
    ai = AIConfig(network_enabled=True, secrets_key=SECRETS, researcher=lambda p, k: r)
    await _drain(owner_factory, app_factory, storage, make_http, ai)
    assert r.calls == 1
    async with scope(owner) as s:
        assert (await s.get(Generation, gen_id)).status == "failed"
        job = (await s.execute(select(Job))).scalar_one()
        assert job.status == "done" and "failed" in job.result
        assert list((await s.execute(select(GearModel))).scalars()) == []


async def test_without_ai_configuration_nothing_runs_and_nothing_is_spent(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    r = FakeSpecsResearcher(SHEET)
    gen_id = await _approved(scope, owner, r)
    async with make_http(lambda req: None) as http:
        await process_one(owner_factory, app_factory, storage, http, HANDLERS)  # ai=None
    assert r.calls == 0
    async with scope(owner) as s:
        assert (await s.get(Generation, gen_id)).status == "approved"
        job = (await s.execute(select(Job))).scalar_one()
        assert job.status == "pending" and "AI configuration" in job.error


async def test_network_off_in_the_worker_fails_the_generation_without_calling(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    r = FakeSpecsResearcher(SHEET)
    gen_id = await _approved(scope, owner, r)
    ai = AIConfig(network_enabled=False, secrets_key=SECRETS, researcher=lambda p, k: r)
    await _drain(owner_factory, app_factory, storage, make_http, ai)
    assert r.calls == 0
    async with scope(owner) as s:
        gen = await s.get(Generation, gen_id)
        assert gen.status == "failed" and "disabled" in gen.error
