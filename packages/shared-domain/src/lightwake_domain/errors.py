# SPDX-License-Identifier: AGPL-3.0-or-later
"""Domain exceptions. Layers (API, MCP) translate them; nothing raises a bare Exception."""


class DomainError(Exception):
    """Base class. `code` is stable and is what the UI translates."""

    code = "domain_error"

    def __init__(self, message: str = "", **context: object) -> None:
        super().__init__(message or self.code)
        self.context = context


class NotFoundError(DomainError):
    code = "not_found"


class ForbiddenError(DomainError):
    code = "forbidden"


class SuspendedError(ForbiddenError):
    """An operator suspended the person or the workspace (ADR-054). Subclasses are what travels:
    the web shows a page for each code, and nothing else maps a suspension to «not a member»."""

    code = "suspended"


class AccountSuspendedError(SuspendedError):
    """The person is suspended: every way in (session, token, grant, key) is refused."""

    code = "account_suspended"


class WorkspaceSuspendedError(SuspendedError):
    """The workspace is suspended: nobody acts in it, whoever they are."""

    code = "workspace_suspended"


class ValidationError(DomainError):
    code = "validation_error"


class NoMusicToCoverError(ValidationError):
    """`cover_with_music` on a project whose active music has no segment with a file."""

    code = "mix_no_music"


class NothingSoundsError(ValidationError):
    """`trim_to_content` on a mix where nothing makes sound: there is no last audible second."""

    code = "mix_nothing_sounds"


class ByokTermsRequiredError(ValidationError):
    """A provider key was sent without accepting the current liability notice (BYOK)."""

    code = "byok_terms_required"


class ConflictError(DomainError):
    code = "conflict"


class TooLargeError(DomainError):
    """An upload over the limit (HTTP 413): the client must not retry the same bytes."""

    code = "too_large"


class VertexManagedError(ConflictError):
    """A provider key was set or removed for a provider the instance serves through Vertex AI."""

    code = "vertex_managed"


class GoneError(DomainError):
    """Something that existed and no longer answers: an expired or revoked share link."""

    code = "gone"


class QuotaExceededError(DomainError):
    """A space key used up its quota for the period (HTTP 429). The context carries `limit`,
    `used` and `resets_at`; retrying before then cannot succeed."""

    code = "quota_exceeded"


class BudgetError(DomainError):
    """A paid action without approval, or over the workspace cap (ADR-013, ADR-024)."""

    code = "budget"


class SeatLimitError(ConflictError):
    """Adding an owner or editor would exceed the edition's editor seats (ADR-046). The context
    carries `limit` and `used`; people already in are never removed or blocked."""

    code = "seat_limit"


class WorkspaceLimitError(ConflictError):
    """The edition does not allow another workspace on this instance (ADR-046, ADR-002)."""

    code = "workspace_limit"


class GenerationNotBudgetedError(ConflictError):
    """The generation is not waiting for approval (ADR-055): it was already approved, discarded or
    run, or it has no estimate."""

    code = "generation_not_budgeted"


class CostMismatchError(ConflictError):
    """The cost the operator saw is not the generation's estimate any more (ADR-055); approving
    would commit a figure nobody agreed to. `context` carries both."""

    code = "cost_mismatch"


class GenerationNotRunnableError(ValidationError):
    """An operator can approve only what the app runs: an image, voice or music generation of a
    project (ADR-055). A gear sheet has its own runner."""

    code = "generation_not_runnable"


class ConfirmationMismatchError(ValidationError):
    """What the person typed to confirm an irreversible action is not what was asked."""

    code = "confirmation_mismatch"


class AccountDeletionBlockedError(ConflictError):
    """Something must be settled before the account can be deleted. `blockers` is real JSON for
    the web: `{code, workspace_id, workspace_name}` each."""

    code = "account_deletion_blocked"

    def __init__(self, message: str, blockers: list[dict[str, str | None]]) -> None:
        super().__init__(message)
        self.blockers = blockers


class ProjectGeneratingError(ConflictError):
    """The project has generations in progress, already paid for: it cannot be deleted yet."""

    code = "project_generating"


class EntitlementDeniedError(DomainError):
    """The edition or plan does not allow this (HTTP 402; ADR-046). `code` is stable and
    chosen by the check: `project_limit`, `storage_limit`, `feature_unavailable`,
    `credits_insufficient`, `credits_cap_reached`. `upgradable` says whether a higher plan lifts the
    refusal, so the UI may offer an upgrade; the context carries `limit` and `used` when they apply.
    Nothing already stored is ever removed or blocked: only additions are refused."""

    code = "entitlement_denied"

    def __init__(
        self,
        message: str = "",
        *,
        code: str | None = None,
        upgradable: bool = False,
        **context: object,
    ) -> None:
        super().__init__(message, **context)
        if code is not None:
            self.code = code
        self.upgradable = upgradable


class SupportUnavailableError(ConflictError):
    """This instance has no support desk (Community without one, ADR-046): the web shows the
    operator's contact address instead of the form."""

    code = "support_unavailable"
