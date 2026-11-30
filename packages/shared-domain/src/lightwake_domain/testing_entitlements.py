# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fake editions for the suites that exercise the entitlement hooks (ADR-046): what Cloud would
answer, without Cloud. Test-only; nothing in the application imports this."""

from lightwake_domain.extensions.protocols import AIUsage, Capability, Charge, Limit


class LimitedEntitlements:
    """An edition with every limit set, as Cloud would answer from a plan."""

    def __init__(
        self,
        projects: int | None = None,
        storage: int | None = None,
        denied: frozenset[str] = frozenset(),
        upgradable: bool = True,
    ) -> None:
        self.projects, self.storage, self.denied, self.upgradable = (
            projects,
            storage,
            denied,
            upgradable,
        )

    async def editor_seat_limit(self, workspace_id):
        return None

    async def allows(self, workspace_id, feature):
        return False

    async def active_project_limit(self, workspace_id):
        return Limit(self.projects, self.upgradable)

    async def storage_limit_bytes(self, workspace_id):
        return Limit(self.storage, self.upgradable)

    async def capability(self, workspace_id, capability):
        return Capability(capability not in self.denied, self.upgradable)


class OldEntitlements:
    """An installed edition from before these questions existed: it only knows the first two."""

    async def editor_seat_limit(self, workspace_id):
        return None

    async def allows(self, workspace_id, feature):
        return False


class RecordingMetering:
    """Records every call and models the contract: a reference charged twice is charged once, and a
    refunded one can be charged again. `refuse` makes every charge say no; `refuse_call=n` refuses
    only the n-th call (1-based). A refusal is a value, never an exception."""

    def __init__(
        self,
        refuse: str | None = None,
        upgradable: bool = False,
        refuse_call: int | None = None,
    ) -> None:
        self.refuse, self.upgradable, self.refuse_call = refuse, upgradable, refuse_call
        self.charges: list[AIUsage] = []
        self.results: list[Charge] = []
        self.refunds: list[str] = []
        self.active: set[str] = set()  # references charged and not given back

    async def charge(self, usage: AIUsage) -> Charge:
        self.charges.append(usage)
        if self.refuse is not None or self.refuse_call == len(self.charges):
            result = Charge(False, 0, self.refuse or "credits_insufficient", self.upgradable)
        elif usage.reference in self.active:
            result = Charge(True, 0)  # the same generation again: already charged
        else:
            self.active.add(usage.reference)
            result = Charge(True, 7)
        self.results.append(result)
        return result

    async def refund(self, workspace_id, reference):
        self.refunds.append(reference)
        self.active.discard(reference)
