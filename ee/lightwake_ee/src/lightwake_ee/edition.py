# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""Enterprise implementations of `Edition` and `Entitlements`, driven by a verified licence."""

from collections.abc import Sequence
from dataclasses import dataclass
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.extensions.community import UnlimitedEntitlements
from lightwake_domain.extensions.protocols import DeletionBlocker
from lightwake_ee.license import License


@dataclass(frozen=True)
class EnterpriseEdition:
    """`Edition` with the licence's seats and features. Enterprise holds several workspaces
    (ADR-046), so there is no workspace limit."""

    licence: License
    name: str = "enterprise"

    @property
    def max_workspaces(self) -> int | None:
        return None

    @property
    def editor_seats(self) -> int | None:
        return self.licence.editor_seats

    @property
    def features(self) -> frozenset[str]:
        return self.licence.features


class LicenseEntitlements(UnlimitedEntitlements):
    """Seats and features come from the licence, the same for every workspace of the instance. Projects,
    storage and capabilities are not limited by a licence today (inherited)."""

    def __init__(self, licence: License) -> None:
        self._licence = licence

    async def editor_seat_limit(self, workspace_id: uuid.UUID) -> int | None:
        return self._licence.editor_seats

    async def allows(self, workspace_id: uuid.UUID, feature: str) -> bool:
        return feature in self._licence.features

    async def account_deletion_blockers(
        self, session: AsyncSession, user_id: str, owned_workspace_ids: Sequence[uuid.UUID]
    ) -> Sequence[DeletionBlocker]:
        # a licence is the instance's: nobody pays per account. Not inherited by a subclass
        return ()
