# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Ask the canvas» (README §6.3.2, §8): a request in, a proposal out. Never a write.

An `AssistantProvider` turns an `AssistantInput` into a `ProposalIn`; `ask_canvas` hands that to
`services.proposals.propose` with origin "canvas". The assistant never spends money (its tools
have no paid operation) and never states reality it was not told: see `sanitize_changes`.
"""

from dataclasses import dataclass, field
from decimal import Decimal
import re
from typing import Any, Final, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import criteria as criteria_mod
from lightwake_domain import exchange
from lightwake_domain.ai.gateway_scope import use_gateway
from lightwake_domain.auth import Actor
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import Proposal, Workspace
from lightwake_domain.schemas import ChangeIn, ProposalIn
from lightwake_domain.services import entitlements, proposals, spend


@dataclass(frozen=True)
class AssistantInput:
    request: str
    doc: dict[str, Any]  # project export
    language: str = "es"
    criteria: list[dict[str, str]] = field(default_factory=list)
    findings: list[criteria_mod.Finding] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)  # selection, part, ...


class AssistantProvider(Protocol):
    name: str

    async def propose(self, data: AssistantInput) -> ProposalIn: ...


_CHECKED = {"safe", "permit", "changed"}


#: What an update of a place or a permit may never carry: each is a claim about reality that only
#: the user, after checking it, can make. (An upsert would write whatever it is given.)
UPDATE_STRIPPED: Final = {
    "update_location": ("lat", "lon", "tide_station", "access", "public", "timezone", "map_query"),
    "update_permit": ("status", "on_date", "contact"),
}


def sanitize_changes(changes: list[ChangeIn]) -> list[ChangeIn]:
    """Hard rules, whatever the model said: nothing paid, and reality is never invented.

    A reality status other than `to_check` needs a note that names where it comes from;
    without one it is forced back to `to_check`.
    """
    for change in changes:
        change.paid = False
        change.data.pop("estimated_cost", None)
        for stripped in UPDATE_STRIPPED.get(change.op, ()):
            change.data.pop(stripped, None)
        realities: list[dict[str, Any]] = []
        if change.op == "set_reality":
            realities.append(change.data)
        elif change.op == "upsert_shot" and isinstance(change.data.get("reality"), dict):
            realities.append(change.data["reality"])
        for r in realities:
            if r.get("status") in _CHECKED and not (r.get("note") or "").strip():
                r["status"] = "to_check"
        if change.op == "upsert_shot" and "reality" not in change.data:
            change.data["reality"] = {"status": "to_check"}
        if change.op == "create_location":
            change.data.setdefault("notes", None)
    return changes


class FakeAssistant:
    """Deterministic, offline. For tests and development.

    Understands (English and Spanish): "add N shots to part X", "create part NAME",
    "add note: TEXT", "location NAME", "permit from ENTITY", "check reality of 1.1".
    """

    name = "fake"

    async def propose(self, data: AssistantInput) -> ProposalIn:
        req = data.request.strip()
        es = data.language.startswith("es")
        changes: list[ChangeIn] = []
        shots = data.doc.get("shots", [])

        if m := re.search(
            r"(?:add|a[ñn]ade|agrega)\s+(\d+)\s+(?:shots?|planos?)\s+(?:to|a|en|para)\s+"
            r"(?:the\s+)?(?:part|parte)\s+(\d+)",
            req,
            re.I,
        ):
            n, part = min(int(m[1]), 20), int(m[2])
            last = max(
                (int(s["code"].split(".")[1]) for s in shots if s["code"].startswith(f"{part}.")),
                default=0,
            )
            for i in range(1, n + 1):
                changes.append(
                    ChangeIn(
                        op="upsert_shot",
                        data={
                            "part": part,
                            "order": last + i,
                            "what": f"Proposed shot {i}",
                            "reality": {"status": "to_check"},
                        },
                        why="Requested by the user",
                    )
                )
        elif m := re.search(r"(?:create|crea|nueva)\s+(?:part|parte)\s+(.+)", req, re.I):
            order = len(data.doc.get("parts", [])) + 1
            changes.append(ChangeIn(op="create_part", data={"order": order, "name": m[1].strip()}))
        elif m := re.search(r"(?:note|nota)\s*:\s*(.+)", req, re.I):
            changes.append(ChangeIn(op="add_note", data={"text": m[1].strip()}))
        elif m := re.search(r"(?:location|localizaci[oó]n|sitio)\s+(.+)", req, re.I):
            changes.append(ChangeIn(op="create_location", data={"name": m[1].strip()}))
        elif m := re.search(r"(?:permit|permiso)\s+(?:from|de|para)?\s*(.+)", req, re.I):
            changes.append(ChangeIn(op="create_permit", data={"entity": m[1].strip()}))
        elif m := re.search(
            r"(?:check|comprobar)\s+(?:reality|realidad)?\s*(?:of|de)?\s*(\d+\.\d+)", req, re.I
        ):
            changes.append(
                ChangeIn(
                    op="set_reality",
                    data={"code": m[1], "status": "to_check", "note": None},
                    why="Not verified yet",
                )
            )

        if not changes:
            raise ValidationError(
                "no se entiende la petición" if es else "request not understood", request=req
            )
        return ProposalIn(
            request=req,
            summary=(f"{len(changes)} cambio(s) propuestos" if es else f"{len(changes)} change(s)"),
            changes=sanitize_changes(changes),
            criteria=[],
            context={"assistant": {"provider": self.name}},
        )


async def ask_canvas(
    session: AsyncSession,
    actor: Actor,
    project_ref: str,
    request: str,
    context: dict[str, Any] | None,
    provider: AssistantProvider,
) -> Proposal:
    """Gathers the project and the criteria, asks the provider, stores the result as a proposal."""
    actor.write()
    doc = await exchange.export_project(session, actor, project_ref)
    ws = await session.get(Workspace, actor.workspace_id)
    if ws is not None:
        await spend.check_may_spend(session, actor, ws, Decimal(0), assistant=True)
    language = doc["project"].get("language") or "es"
    active = await criteria_mod.active_criteria(session, actor, language)
    findings = criteria_mod.evaluate(doc, criteria_mod.active_keys(active))
    # the workspace's own gateway key, if the edition gives one (no cost is recorded for this call)
    call = await entitlements.gateway_call(actor.workspace_id, str(actor.user_id))
    with use_gateway(call):
        proposal_in = await provider.propose(
            AssistantInput(
                request=request,
                doc=doc,
                language=language,
                criteria=active,
                findings=findings,
                context=context or {},
            )
        )
    proposal_in.changes = sanitize_changes(proposal_in.changes)
    if context:
        proposal_in.context = {**(proposal_in.context or {}), "canvas": context}
    return await proposals.propose(session, actor, project_ref, proposal_in, origin="canvas")
