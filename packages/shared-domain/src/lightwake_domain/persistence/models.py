# SPDX-License-Identifier: AGPL-3.0-or-later
"""ORM models. Spec §2 (Spanish) ↔ code names: docs/glossary.md.

Alembic owns the whole schema, Better Auth tables included (`user`, `session`, `account`,
`verification`); Better Auth only reads and writes them. Same pattern as Aerset.
Workspace isolation is enforced by PostgreSQL row-level security (see `rls.py`).
"""

from datetime import date, datetime
from decimal import Decimal
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import false as sa_false
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lightwake_domain.persistence.base import Base, IdMixin, TimestampMixin, WorkspaceMixin
from lightwake_domain.persistence.cine_models import (  # noqa: F401  (registers the tables)
    CineChunk,
    CineNote,
    CineNoteChunk,
    CineSource,
)
from lightwake_domain.persistence.oauth_models import (  # noqa: F401  (registers the tables)
    McpOAuthClient,
    McpOAuthCode,
    McpOAuthGrant,
    McpOAuthRefreshToken,
)

S = Numeric(9, 3)  # seconds in the edit (ADR-016)


def fk(table: str, *, nullable: bool = False, ondelete: str = "CASCADE") -> Mapped:
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{table}.id", ondelete=ondelete),
        nullable=nullable,
        index=True,
    )


# ── Better Auth (schema owned by Alembic; Better Auth only reads and writes) ─
# Column names are the camelCase Better Auth expects, quoted in PostgreSQL. Same pattern as Aerset.


class AuthUser(Base):
    __tablename__ = "user"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text, unique=True)
    emailVerified: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))  # noqa: N815
    image: Mapped[str | None] = mapped_column(Text)
    createdAt: Mapped[datetime] = mapped_column(  # noqa: N815
        DateTime(timezone=True), server_default=text("now()")
    )
    updatedAt: Mapped[datetime] = mapped_column(  # noqa: N815
        DateTime(timezone=True), server_default=text("now()")
    )
    #: an operator suspended this person (ADR-054): NULL while active. Better Auth never reads it.
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_reason: Mapped[str | None] = mapped_column(Text)


class AuthSession(Base):
    __tablename__ = "session"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    expiresAt: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # noqa: N815
    token: Mapped[str] = mapped_column(Text, unique=True)
    createdAt: Mapped[datetime] = mapped_column(  # noqa: N815
        DateTime(timezone=True), server_default=text("now()")
    )
    updatedAt: Mapped[datetime] = mapped_column(  # noqa: N815
        DateTime(timezone=True), server_default=text("now()")
    )
    ipAddress: Mapped[str | None] = mapped_column(Text)  # noqa: N815
    userAgent: Mapped[str | None] = mapped_column(Text)  # noqa: N815
    userId: Mapped[str] = mapped_column(  # noqa: N815
        Text, ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    #: the workspace chosen for this session (ADR-002 phase B): a hint, re-checked on every request
    active_workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), index=True
    )


class AuthAccount(Base):
    __tablename__ = "account"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    accountId: Mapped[str] = mapped_column(Text)  # noqa: N815
    providerId: Mapped[str] = mapped_column(Text)  # noqa: N815
    userId: Mapped[str] = mapped_column(  # noqa: N815
        Text, ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    accessToken: Mapped[str | None] = mapped_column(Text)  # noqa: N815
    refreshToken: Mapped[str | None] = mapped_column(Text)  # noqa: N815
    idToken: Mapped[str | None] = mapped_column(Text)  # noqa: N815
    accessTokenExpiresAt: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # noqa: N815
    refreshTokenExpiresAt: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # noqa: N815
    scope: Mapped[str | None] = mapped_column(Text)
    password: Mapped[str | None] = mapped_column(Text)
    createdAt: Mapped[datetime] = mapped_column(  # noqa: N815
        DateTime(timezone=True), server_default=text("now()")
    )
    updatedAt: Mapped[datetime] = mapped_column(  # noqa: N815
        DateTime(timezone=True), server_default=text("now()")
    )


class AuthVerification(Base):
    __tablename__ = "verification"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    identifier: Mapped[str] = mapped_column(Text)
    value: Mapped[str] = mapped_column(Text)
    expiresAt: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # noqa: N815
    createdAt: Mapped[datetime] = mapped_column(  # noqa: N815
        DateTime(timezone=True), server_default=text("now()")
    )
    updatedAt: Mapped[datetime] = mapped_column(  # noqa: N815
        DateTime(timezone=True), server_default=text("now()")
    )


# ── Workspace and access (ADR-002, ADR-005) ─────────────────────────────────


class Workspace(IdMixin, TimestampMixin, Base):
    __tablename__ = "workspaces"
    name: Mapped[str] = mapped_column(String(200))
    default_language: Mapped[str] = mapped_column(String(8), default="es")
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)
    #: an operator suspended this workspace (ADR-054): NULL while active; the data stays
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_reason: Mapped[str | None] = mapped_column(Text)


class Member(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(320))
    name: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(16))
    language: Mapped[str | None] = mapped_column(String(8))
    theme: Mapped[str] = mapped_column(String(8), default="system")
    #: when the person last chose this workspace: where a new session lands (ADR-002 phase B)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Invitation(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "invitations"
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(128), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: optional landing spot (ADR-038): joining also puts the person in this team and/or project
    team_id: Mapped[uuid.UUID | None] = fk("teams", nullable=True, ondelete="SET NULL")
    project_id: Mapped[uuid.UUID | None] = fk("projects", nullable=True, ondelete="SET NULL")
    project_role: Mapped[str | None] = mapped_column(String(16))


class Team(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A group of members inside the single workspace (ADR-038). A team has no role of its own:
    the role is given per project (`ProjectMember.team_id`)."""

    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("workspace_id", "name"),)
    name: Mapped[str] = mapped_column(String(120))


class TeamMember(IdMixin, WorkspaceMixin, Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "member_id"),)
    team_id: Mapped[uuid.UUID] = fk("teams")
    member_id: Mapped[uuid.UUID] = fk("members")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ProjectMember(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """Who sees a project and with which role (ADR-038): one person OR one team. The workspace
    owner sees every project without a row. Effective role = min(workspace role, this role)."""

    __tablename__ = "project_members"
    __table_args__ = (
        CheckConstraint("(member_id IS NOT NULL) <> (team_id IS NOT NULL)", name="member_xor_team"),
        CheckConstraint("role IN ('editor', 'viewer', 'client')", name="role"),
        Index(
            "uq_project_members_member",
            "project_id",
            "member_id",
            unique=True,
            postgresql_where=text("member_id IS NOT NULL"),
        ),
        Index(
            "uq_project_members_team",
            "project_id",
            "team_id",
            unique=True,
            postgresql_where=text("team_id IS NOT NULL"),
        ),
    )
    project_id: Mapped[uuid.UUID] = fk("projects")
    member_id: Mapped[uuid.UUID | None] = fk("members", nullable=True)
    team_id: Mapped[uuid.UUID | None] = fk("teams", nullable=True)
    role: Mapped[str] = mapped_column(String(16))


class ProviderKey(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """Provider API keys per workspace, encrypted with the instance SECRETS_KEY (ADR-024)."""

    __tablename__ = "provider_keys"
    __table_args__ = (UniqueConstraint("workspace_id", "provider"),)
    provider: Mapped[str] = mapped_column(String(40))
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    last4: Mapped[str] = mapped_column(String(4))
    # The BYOK liability notice accepted when this key was stored (lightwake_domain.byok): which
    # version, when and by whom. NULL on keys stored before the notice existed.
    terms_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    terms_accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    terms_accepted_by: Mapped[str | None] = mapped_column(
        Text, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )


class WorkspaceIntegration(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """The per-workspace switch and the non-secret settings of one integration (ADR-047).

    The secret itself stays in `provider_keys`, so switching off keeps the key stored and idle.
    No row means "never touched": the registry's default decides (see `services.integrations`).
    """

    __tablename__ = "workspace_integrations"
    __table_args__ = (UniqueConstraint("workspace_id", "integration_id"),)
    integration_id: Mapped[str] = mapped_column(String(40))
    # NULL: the owner made no choice yet (a stored key then counts as on, see the registry default)
    enabled: Mapped[bool | None] = mapped_column(Boolean)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    # The last connection test of the stored credential (or of the instance's identity): its result
    # code, the provider's HTTP status and when. NULL: never tested since the key was stored.
    last_test_result: Mapped[str | None] = mapped_column(String(40))
    last_test_status: Mapped[int | None] = mapped_column(Integer)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScimToken(IdMixin, WorkspaceMixin, Base):
    """A per-workspace bearer token an identity provider uses to call SCIM (Enterprise, ADR-046).
    Same shape as `McpToken`: only a public prefix, a salt and `sha256(salt + token)` are stored; the
    clear token is shown once. The table lives in the base so every suite and migration sees one
    schema; the code that uses it is in `ee/`."""

    __tablename__ = "scim_tokens"
    name: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(16), unique=True)
    salt: Mapped[str] = mapped_column(String(32))
    token_hash: Mapped[str] = mapped_column(String(64))
    #: workspace role of people the IdP creates without saying one (never `owner`)
    default_role: Mapped[str] = mapped_column(String(16), default="viewer", server_default="viewer")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScimUser(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """The identity provider's view of one person (SCIM `User`). Its `id` is what the IdP stores, so
    it must outlive membership: deprovisioning removes the member but keeps this row with
    `active = false`, and reactivating adds the person back under the same id. The person is found
    by `user_name` (their email) among members and open invitations, never by a foreign key."""

    __tablename__ = "scim_users"
    __table_args__ = (UniqueConstraint("workspace_id", "user_name"),)
    user_name: Mapped[str] = mapped_column(String(320))  # lower-cased email
    external_id: Mapped[str | None] = mapped_column(String(255), index=True)
    display_name: Mapped[str | None] = mapped_column(String(200))
    given_name: Mapped[str | None] = mapped_column(String(100))
    family_name: Mapped[str | None] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    role: Mapped[str] = mapped_column(String(16), default="viewer", server_default="viewer")


class DroneBriefing(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """The last answer of Aerset's drone briefing for a point and a day (ADR-047), per workspace.

    Per workspace, never instance-level like `weather_cache`: each answer was paid for by ONE
    studio's Aerset allowance with its own key, so another workspace must not read it. It holds
    only the view Lightwake shows (`drone_briefing.view`), keyed by the coordinates rounded to
    four decimals and the date: no project, location name or person. A stored answer is shown as
    current for `drone_briefing.FRESH_HOURS`; nothing refreshes it in the background, because a
    background refresh would spend the allowance with nobody looking.
    """

    __tablename__ = "drone_briefings"
    __table_args__ = (UniqueConstraint("workspace_id", "lat_e4", "lon_e4", "on_date"),)
    lat_e4: Mapped[int] = mapped_column(Integer)
    lon_e4: Mapped[int] = mapped_column(Integer)
    on_date: Mapped[date] = mapped_column(Date)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSONB)


class McpToken(IdMixin, WorkspaceMixin, Base):
    """A per-user API token for the MCP server. Only a salted hash is kept; the clear token is
    shown once at creation. `prefix` is the public selector (also what the UI lists)."""

    __tablename__ = "mcp_tokens"
    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(16), unique=True)
    salt: Mapped[str] = mapped_column(String(32))
    token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SpaceKey(IdMixin, WorkspaceMixin, Base):
    """A key a workspace owner hands to ANOTHER product (Aerset, F5b) so it can create projects
    from a brief. Same storage as `McpToken` (public prefix, salt, `sha256(salt + token)`; the
    clear key is shown once) but a table and a prefix of its own (`lws_`): a space key is never a
    login, never reaches the MCP, the runner or any other route. It acts as `user_id` (the owner
    who made it), as an editor, for the `scopes` listed, up to `monthly_quota` projects a month."""

    __tablename__ = "space_keys"
    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(16), unique=True)
    salt: Mapped[str] = mapped_column(String(32))
    token_hash: Mapped[str] = mapped_column(String(64))
    scopes: Mapped[list[str]] = mapped_column(JSONB, default=list)
    monthly_quota: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SpaceKeyProject(IdMixin, WorkspaceMixin, Base):
    """One project a space key created. It is the quota's ledger (the rows of the month are what
    was used, and stay when the project is deleted) and the idempotency record: the same
    `external_ref` through the same key answers with the same project instead of a second one."""

    __tablename__ = "space_key_projects"
    __table_args__ = (UniqueConstraint("key_id", "external_ref"),)
    key_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("space_keys.id", ondelete="CASCADE"), index=True
    )
    external_ref: Mapped[str] = mapped_column(String(120))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class AuditEntry(IdMixin, WorkspaceMixin, Base):
    __tablename__ = "audit_log"
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str | None] = mapped_column(String(120))
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)


class AuditEvent(Base):
    """The platform audit trail (contract shared with the other products). Append-only for the app
    role: it may INSERT and nothing else (see `rls.INSERT_ONLY_TABLES`). Read and deleted only by
    the owner role (the retention sweep, the account deletion, the operator's API).

    Not a workspace table: `workspace_id` is nullable (a sign-in or a 500 has no workspace) and has
    NO foreign key, because the events of a deleted workspace outlive it until retention takes them.
    Every column is set by the writer in `lightwake_domain.audit_events`, never by a default, so the
    insert needs no RETURNING (the app role cannot SELECT)."""

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(
            "category IN ('user', 'admin', 'system', 'security', 'error')", name="category"
        ),
        CheckConstraint("outcome IN ('success', 'failure', 'denied')", name="outcome"),
        CheckConstraint(
            "actor_type IN ('user', 'operator', 'service', 'worker', 'webhook', 'api_key', "
            "'mcp', 'anonymous')",
            name="actor_type",
        ),
        Index("ix_audit_events_at", text("at DESC")),
        Index("ix_audit_events_workspace_at", "workspace_id", text("at DESC")),
        Index("ix_audit_events_actor_at", "actor_id", text("at DESC")),
        Index("ix_audit_events_category_at", "category", text("at DESC")),
        Index(
            "ix_audit_events_request_id",
            "request_id",
            postgresql_where=text("request_id IS NOT NULL"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    product: Mapped[str] = mapped_column(Text)
    env: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text, server_default=text("'success'"))
    actor_type: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[str | None] = mapped_column(Text)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    target_type: Mapped[str | None] = mapped_column(Text)
    target_id: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(Text)
    #: `metadata` is reserved by SQLAlchemy's declarative base, hence the attribute name
    details: Mapped[dict] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb"), nullable=False
    )


# ── Project ─────────────────────────────────────────────────────────────────


class Project(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("workspace_id", "slug"),
        CheckConstraint(
            "frame_style_preset IN "
            "('cinematic', 'wireframe', 'comic', 'charcoal', 'watercolor', 'custom')",
            name="frame_style_preset",
        ),
    )
    title: Mapped[str] = mapped_column(String(300))
    subtitle: Mapped[str | None] = mapped_column(String(300))
    slug: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(8), default="video")
    privacy: Mapped[str] = mapped_column(String(8), default="private")
    target_duration_s: Mapped[Decimal | None] = mapped_column(S)
    content_end_s: Mapped[Decimal | None] = mapped_column(S)
    fps: Mapped[int] = mapped_column(Integer, default=25)
    resolution: Mapped[str] = mapped_column(String(20), default="3840x2160")
    frame_style: Mapped[str] = mapped_column(Text, default="")
    # How the frames look (E101): a preset key, or 'custom' to use `frame_style` as written.
    frame_style_preset: Mapped[str] = mapped_column(
        String(16), default="cinematic", server_default=text("'cinematic'")
    )
    angle: Mapped[str | None] = mapped_column(Text)
    contrasts: Mapped[list] = mapped_column(JSONB, default=list)
    language: Mapped[str] = mapped_column(String(8), default="es")
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Madrid")
    shoot_from: Mapped[date | None] = mapped_column(Date)
    shoot_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="idea")
    #: the status it had when it was archived, put back when it is recovered
    archived_from: Mapped[str | None] = mapped_column(String(16))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_stage: Mapped[str] = mapped_column(String(16), default="vision")
    note: Mapped[str | None] = mapped_column(Text)
    local_path: Mapped[str | None] = mapped_column(Text)
    resolve_project: Mapped[str | None] = mapped_column(String(300))
    guide_theme: Mapped[dict] = mapped_column(JSONB, default=dict)
    # The project's cover (portada): an image the project already uses. `use_alter` because
    # assets.project_id points back at projects, so the two tables reference each other.
    cover_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "assets.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_projects_cover_asset_id_assets",
        ),
        nullable=True,
        index=True,
    )
    # The narrator every voice block inherits unless the block or a cue has its own. `use_alter`
    # as above: narrators.sample_asset_id points at assets, which point back at projects.
    default_narrator_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "narrators.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_projects_default_narrator_id_narrators",
        ),
        nullable=True,
        index=True,
    )

    parts: Mapped[list[Part]] = relationship(
        back_populates="project", order_by="Part.order", cascade="all, delete-orphan"
    )


class Document(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "documents"
    project_id: Mapped[uuid.UUID] = fk("projects")
    kind: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(300))
    body_md: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[dict | None] = mapped_column(JSONB)
    order: Mapped[int] = mapped_column(Integer, default=0)


class Part(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "parts"
    __table_args__ = (
        UniqueConstraint("project_id", "order", deferrable=True, initially="DEFERRED"),
    )
    project_id: Mapped[uuid.UUID] = fk("projects")
    order: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    subtitle: Mapped[str | None] = mapped_column(String(300))
    start_s: Mapped[Decimal | None] = mapped_column(S)
    external_key: Mapped[str | None] = mapped_column(String(120))

    project: Mapped[Project] = relationship(back_populates="parts")
    shots: Mapped[list[Shot]] = relationship(
        back_populates="part", order_by="Shot.order", cascade="all, delete-orphan"
    )


class Shot(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "shots"
    __table_args__ = (
        UniqueConstraint("part_id", "order", deferrable=True, initially="DEFERRED"),
        CheckConstraint("start_s IS NULL OR end_s > start_s", name="times"),
        CheckConstraint(
            "orientation IS NULL OR orientation IN ('landscape', 'portrait', 'square')",
            name="orientation",
        ),
        CheckConstraint(
            "takes_target IS NULL OR takes_target BETWEEN 1 AND 99", name="takes_target"
        ),
        CheckConstraint(
            "delivery_target IS NULL OR delivery_target IN "
            "('web', 'print', 'instagram_feed', 'instagram_story', 'other')",
            name="delivery_target",
        ),
        Index("ix_shots_project_external", "project_id", "external_key"),
    )
    project_id: Mapped[uuid.UUID] = fk("projects")
    part_id: Mapped[uuid.UUID] = fk("parts")
    order: Mapped[int] = mapped_column(Integer)
    external_key: Mapped[str | None] = mapped_column(String(120))
    start_s: Mapped[Decimal | None] = mapped_column(S)
    end_s: Mapped[Decimal | None] = mapped_column(S)
    group: Mapped[str | None] = mapped_column(String(120))
    what: Mapped[str] = mapped_column(Text, default="")
    text: Mapped[str | None] = mapped_column(Text)
    spoken: Mapped[bool] = mapped_column(Boolean, default=False)
    voice_block_id: Mapped[uuid.UUID | None] = fk(
        "voice_blocks", nullable=True, ondelete="SET NULL"
    )
    site: Mapped[str] = mapped_column(Text, default="")
    camera: Mapped[str] = mapped_column(Text, default="")
    height: Mapped[str] = mapped_column(Text, default="")
    light: Mapped[str] = mapped_column(Text, default="")
    sound: Mapped[str] = mapped_column(Text, default="")
    when: Mapped[str] = mapped_column(Text, default="")
    window: Mapped[dict | None] = mapped_column(JSONB)
    reality_status: Mapped[str] = mapped_column(String(12), default="to_check")
    reality_note: Mapped[str | None] = mapped_column(Text)
    reality_checked_on: Mapped[date | None] = mapped_column(Date)
    why: Mapped[str | None] = mapped_column(Text)
    frame_prompt: Mapped[str] = mapped_column(Text, default="")
    shoot_status: Mapped[str] = mapped_column(String(12), default="pending")
    essential: Mapped[bool] = mapped_column(Boolean, default=False)
    shot_size: Mapped[str | None] = mapped_column(String(16))
    movement: Mapped[str | None] = mapped_column(String(16))
    rig: Mapped[str | None] = mapped_column(String(16))
    orientation: Mapped[str | None] = mapped_column(String(12))
    takes_target: Mapped[int | None] = mapped_column(Integer)
    delivery_target: Mapped[str | None] = mapped_column(String(16))
    delivery: Mapped[str | None] = mapped_column(String(200))
    # An example shot that came with a project template (ADR-043): off the guide and the dossier,
    # and false for good as soon as a person edits it.
    is_example: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())

    part: Mapped[Part] = relationship(back_populates="shots")


class Place(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A member's own reusable place («Mis sitios»). A project location made from it is a COPY that
    points back with `Location.place_id`: editing one never changes the other. Private to
    `owner_member_id`: RLS isolates the workspace and the service enforces the owner."""

    __tablename__ = "places"
    __table_args__ = (
        CheckConstraint("setting IN ('interior', 'exterior')", name="setting"),
        Index(
            "uq_places_owner_name",
            "workspace_id",
            "owner_member_id",
            text("lower(name)"),
            unique=True,
        ),
    )
    owner_member_id: Mapped[uuid.UUID] = fk("members")
    name: Mapped[str] = mapped_column(String(300))
    setting: Mapped[str] = mapped_column(
        String(8), default="interior", server_default=text("'interior'")
    )
    map_query: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    lon: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Madrid")
    access: Mapped[str | None] = mapped_column(Text)
    tide_station: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    #: reserved for a later sharing feature: nothing sets or reads it yet
    shared: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


class Location(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "locations"
    __table_args__ = (CheckConstraint("setting IN ('interior', 'exterior')", name="setting"),)
    project_id: Mapped[uuid.UUID] = fk("projects")
    #: the owner's place this one was copied from, if any
    place_id: Mapped[uuid.UUID | None] = fk("places", nullable=True, ondelete="SET NULL")
    #: 'interior' | 'exterior'; NULL = not said
    setting: Mapped[str | None] = mapped_column(String(8))
    name: Mapped[str] = mapped_column(String(300))
    map_query: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    lon: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Madrid")
    public: Mapped[bool] = mapped_column(Boolean, default=True)
    access: Mapped[str | None] = mapped_column(Text)
    tide_station: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    external_key: Mapped[str | None] = mapped_column(String(120))


class ShotLocation(WorkspaceMixin, Base):
    __tablename__ = "shot_locations"
    shot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shots.id", ondelete="CASCADE"), primary_key=True
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("locations.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(12), default="primary")
    order: Mapped[int] = mapped_column(Integer, default=0)


class Permit(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "permits"
    project_id: Mapped[uuid.UUID] = fk("projects")
    entity: Mapped[str] = mapped_column(String(300))
    scope: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(16), default="place")
    contact: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="not_requested")
    requested_on: Mapped[date | None] = mapped_column(Date)  # when it was asked for
    on_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)


class ShotPermit(WorkspaceMixin, Base):
    __tablename__ = "shot_permits"
    shot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shots.id", ondelete="CASCADE"), primary_key=True
    )
    permit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("permits.id", ondelete="CASCADE"), primary_key=True
    )


class Person(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "persons"
    project_id: Mapped[uuid.UUID | None] = fk("projects", nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(16), default="character")
    planned: Mapped[bool] = mapped_column(Boolean, default=True)
    contact: Mapped[str | None] = mapped_column(Text)
    image_release: Mapped[str] = mapped_column(String(16), default="not_requested")
    notes: Mapped[str | None] = mapped_column(Text)


class ShotPerson(WorkspaceMixin, Base):
    __tablename__ = "shot_persons"
    shot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shots.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), primary_key=True
    )


# ── Media ───────────────────────────────────────────────────────────────────


class Asset(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "assets"
    project_id: Mapped[uuid.UUID | None] = fk("projects", nullable=True)
    kind: Mapped[str] = mapped_column(String(20))
    storage: Mapped[str] = mapped_column(String(12), default="object")
    key: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64))
    mime: Mapped[str] = mapped_column(String(120), default="application/octet-stream")
    bytes: Mapped[int | None] = mapped_column(Integer)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_s: Mapped[Decimal | None] = mapped_column(S)
    lufs: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    exif: Mapped[dict | None] = mapped_column(JSONB)
    origin: Mapped[str] = mapped_column(String(12), default="uploaded")
    generation_id: Mapped[uuid.UUID | None] = fk("generations", nullable=True, ondelete="SET NULL")
    license: Mapped[str | None] = mapped_column(Text)
    original_name: Mapped[str | None] = mapped_column(String(300))


class AssetDerivative(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A rendition of an original asset (ADR-028): which profile and version made it, and what the
    quality search measured. The original is never touched; this row points at a separate asset."""

    __tablename__ = "asset_derivatives"
    __table_args__ = (UniqueConstraint("original_asset_id", "profile", "profile_version"),)
    original_asset_id: Mapped[uuid.UUID] = fk("assets")
    profile: Mapped[str] = mapped_column(String(40))
    profile_version: Mapped[int] = mapped_column(Integer)
    asset_id: Mapped[uuid.UUID] = fk("assets")
    metrics: Mapped[dict | None] = mapped_column(JSONB)


class ShotTake(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """One video take (a rush) as the local runner reports it, with its still and the editor's call.

    `source_ref` is whatever the runner calls the clip (a path or a clip id). It identifies the take
    for re-uploads and for the conform, and stays out of every read the web or the MCP get: they see
    `clip_name`. `montage_pos` is the order in the montage (null = not in it): it feeds the Resolve
    conform, so it is data and not canvas layout. A take outlives its shot (SET NULL) and never loses its
    rating; a format-2 snapshot restore re-links it to the shot that comes back with the same id.
    """

    __tablename__ = "shot_takes"
    __table_args__ = (
        UniqueConstraint("project_id", "source_ref", "in_s", "out_s"),
        CheckConstraint("in_s >= 0 AND out_s > in_s", name="range"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="rating"),
        CheckConstraint("montage_pos IS NULL OR montage_pos >= 0", name="montage_pos"),
        Index("ix_shot_takes_project_montage", "project_id", "montage_pos"),
    )
    project_id: Mapped[uuid.UUID] = fk("projects")
    shot_id: Mapped[uuid.UUID | None] = fk("shots", nullable=True, ondelete="SET NULL")
    source_ref: Mapped[str] = mapped_column(Text)
    clip_name: Mapped[str] = mapped_column(String(300), default="")
    in_s: Mapped[Decimal] = mapped_column(S)
    out_s: Mapped[Decimal] = mapped_column(S)
    rating: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=text("0"))
    best: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    note: Mapped[str | None] = mapped_column(Text)
    metaphor: Mapped[str | None] = mapped_column(Text)
    thumbnail_asset_id: Mapped[uuid.UUID | None] = fk("assets", nullable=True, ondelete="SET NULL")
    montage_pos: Mapped[int | None] = mapped_column(Integer)


class Reference(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """Workspace-level reference library (spec §0, the method). Never published."""

    __tablename__ = "references"
    asset_id: Mapped[uuid.UUID] = fk("assets")
    title: Mapped[str] = mapped_column(String(300), default="")
    source: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    note: Mapped[str | None] = mapped_column(Text)


class Frame(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "frames"
    __table_args__ = (
        UniqueConstraint("shot_id", "version"),
        Index("uq_frames_active", "shot_id", unique=True, postgresql_where=text("active")),
    )
    shot_id: Mapped[uuid.UUID] = fk("shots")
    version: Mapped[int] = mapped_column(Integer)
    asset_id: Mapped[uuid.UUID] = fk("assets")
    shot_prompt: Mapped[str] = mapped_column(Text, default="")
    style_prompt: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    generation_id: Mapped[uuid.UUID | None] = fk("generations", nullable=True, ondelete="SET NULL")
    note: Mapped[str | None] = mapped_column(Text)


class Generation(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "generations"
    # SET NULL, never CASCADE: what a project spent outlives it (the month's total and the caps).
    project_id: Mapped[uuid.UUID | None] = fk("projects", nullable=True, ondelete="SET NULL")
    #: the title of the deleted project this was for; with it the row is the owner's, not the
    #: workspace's (a generation that never had a project, such as a gear sheet, leaves it null)
    deleted_project_title: Mapped[str | None] = mapped_column(String(300))
    provider: Mapped[str] = mapped_column(String(60))
    model: Mapped[str | None] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(12))
    target: Mapped[dict] = mapped_column(JSONB, default=dict)
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    external_ids: Mapped[dict] = mapped_column(JSONB, default=dict)
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    actual_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    cost_unit: Mapped[str] = mapped_column(String(16), default="USD")
    status: Mapped[str] = mapped_column(String(12), default="budgeted")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    #: the OpenTelemetry trace id (32 hex) of the call in Lens; null when tracing was off
    trace_id: Mapped[str | None] = mapped_column(String(32))


# ── Sound (video only) ──────────────────────────────────────────────────────


class Narrator(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A person or AI voice a workspace narrates with, reusable across projects.

    An AI narrator carries the provider voice id (`ai_voice_id`). Archived, never deleted by the
    app; the name is unique per workspace (case-insensitive) among the live ones."""

    __tablename__ = "narrators"
    __table_args__ = (
        CheckConstraint("kind IN ('human', 'ai')", name="kind"),
        CheckConstraint("kind <> 'ai' OR ai_voice_id IS NOT NULL", name="ai_needs_voice"),
        Index(
            "uq_narrators_live_name",
            "workspace_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(8), default="human", server_default=text("'human'"))
    ai_voice_id: Mapped[str | None] = mapped_column(String(120))
    ai_model: Mapped[str | None] = mapped_column(String(80))
    notes: Mapped[str | None] = mapped_column(Text)
    sample_asset_id: Mapped[uuid.UUID | None] = fk("assets", nullable=True, ondelete="SET NULL")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VoiceBlock(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "voice_blocks"
    __table_args__ = (
        UniqueConstraint("project_id", "order", deferrable=True, initially="DEFERRED"),
    )
    project_id: Mapped[uuid.UUID] = fk("projects")
    order: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")
    author: Mapped[str | None] = mapped_column(String(200))
    narrator_id: Mapped[uuid.UUID | None] = fk("narrators", nullable=True, ondelete="SET NULL")
    note: Mapped[str | None] = mapped_column(Text)
    lead_s: Mapped[Decimal | None] = mapped_column(S)
    duck_db: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    alternative_of_id: Mapped[uuid.UUID | None] = fk(
        "voice_blocks", nullable=True, ondelete="SET NULL"
    )
    external_key: Mapped[str | None] = mapped_column(String(120))


class VoiceCue(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A take of the Spanish dubbing convention (ADR-029): a contiguous cut of a block's text.

    Times are relative to the start of the block's hole (the min start of its shots). Null times
    are estimated, never stored. The visible code ("V7.2") is computed from block and order."""

    __tablename__ = "voice_cues"
    __table_args__ = (UniqueConstraint("block_id", "order", deferrable=True, initially="DEFERRED"),)
    block_id: Mapped[uuid.UUID] = fk("voice_blocks")
    order: Mapped[int] = mapped_column(Integer)
    text_start: Mapped[int] = mapped_column(Integer)
    text_end: Mapped[int] = mapped_column(Integer)
    tc_in_s: Mapped[Decimal | None] = mapped_column(S)
    tc_out_s: Mapped[Decimal | None] = mapped_column(S)
    speaker: Mapped[str | None] = mapped_column(String(200))
    narrator_id: Mapped[uuid.UUID | None] = fk("narrators", nullable=True, ondelete="SET NULL")
    direction: Mapped[str | None] = mapped_column(Text)
    marks: Mapped[list | None] = mapped_column(JSONB)
    retake_request: Mapped[str | None] = mapped_column(Text)


class VoiceTake(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "voice_takes"
    __table_args__ = (
        CheckConstraint(
            "(punch_of_take_id IS NULL AND punch_in_s IS NULL AND punch_out_s IS NULL) OR "
            "(punch_of_take_id IS NOT NULL AND punch_in_s IS NOT NULL AND punch_out_s IS NOT NULL)",
            name="punch_triple",
        ),
        CheckConstraint("punch_of_take_id IS NULL OR NOT active", name="punch_not_active"),
        Index(
            "uq_voice_takes_active_cue",
            "cue_id",
            unique=True,
            postgresql_where=text("active AND cue_id IS NOT NULL"),
        ),
        Index(
            "uq_voice_takes_active_block",
            "block_id",
            unique=True,
            postgresql_where=text("active AND cue_id IS NULL"),
        ),
        Index(
            "uq_voice_takes_block_number",
            "block_id",
            "take_number",
            unique=True,
            postgresql_where=text("cue_id IS NULL AND take_number IS NOT NULL"),
        ),
        Index(
            "uq_voice_takes_cue_number",
            "cue_id",
            "take_number",
            unique=True,
            postgresql_where=text("cue_id IS NOT NULL AND take_number IS NOT NULL"),
        ),
    )
    block_id: Mapped[uuid.UUID] = fk("voice_blocks")
    voice: Mapped[str] = mapped_column(String(200))
    asset_id: Mapped[uuid.UUID | None] = fk("assets", nullable=True, ondelete="SET NULL")
    duration_s: Mapped[Decimal] = mapped_column(S)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    generation_id: Mapped[uuid.UUID | None] = fk("generations", nullable=True, ondelete="SET NULL")
    cue_id: Mapped[uuid.UUID | None] = fk("voice_cues", nullable=True, ondelete="SET NULL")
    take_number: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(12), default="uploaded", server_default="uploaded")
    placement: Mapped[str] = mapped_column(String(8), default="measured", server_default="measured")
    slot_offset_s: Mapped[Decimal | None] = mapped_column(S)
    speech_start_s: Mapped[Decimal | None] = mapped_column(S)
    speech_end_s: Mapped[Decimal | None] = mapped_column(S)
    capture: Mapped[dict | None] = mapped_column(JSONB)
    measurements: Mapped[dict | None] = mapped_column(JSONB)
    note: Mapped[str | None] = mapped_column(Text)
    director_note: Mapped[str | None] = mapped_column(Text)
    direction_given: Mapped[str | None] = mapped_column(Text)
    punch_of_take_id: Mapped[uuid.UUID | None] = fk(
        "voice_takes", nullable=True, ondelete="CASCADE"
    )
    punch_in_s: Mapped[Decimal | None] = mapped_column(S)
    punch_out_s: Mapped[Decimal | None] = mapped_column(S)


class SoundCue(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "sound_cues"
    project_id: Mapped[uuid.UUID] = fk("projects")
    kind: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(200))
    asset_id: Mapped[uuid.UUID | None] = fk("assets", nullable=True, ondelete="SET NULL")
    start_s: Mapped[Decimal] = mapped_column(S)
    end_s: Mapped[Decimal] = mapped_column(S)
    target_lufs: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal(-36))
    max_gain_db: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(12))
    fade_in_s: Mapped[Decimal] = mapped_column(S, default=Decimal(1))
    fade_out_s: Mapped[Decimal] = mapped_column(S, default=Decimal(1))
    anchor_shot_id: Mapped[uuid.UUID | None] = fk("shots", nullable=True, ondelete="SET NULL")
    record_real: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(Text)


class MusicPiece(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "music_pieces"
    project_id: Mapped[uuid.UUID] = fk("projects")
    name: Mapped[str] = mapped_column(String(200))
    asset_id: Mapped[uuid.UUID | None] = fk("assets", nullable=True, ondelete="SET NULL")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class MusicSegment(IdMixin, WorkspaceMixin, Base):
    __tablename__ = "music_segments"
    piece_id: Mapped[uuid.UUID] = fk("music_pieces")
    source_start_s: Mapped[Decimal] = mapped_column(S)
    source_end_s: Mapped[Decimal] = mapped_column(S)
    start_s: Mapped[Decimal] = mapped_column(S)
    gain_db: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(0))
    fade_in_s: Mapped[Decimal] = mapped_column(S, default=Decimal(0))
    fade_out_s: Mapped[Decimal] = mapped_column(S, default=Decimal(0))
    note: Mapped[str | None] = mapped_column(Text)


class MixSettings(WorkspaceMixin, Base):
    __tablename__ = "mix_settings"
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    duck_db: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(-11))
    ramp_before_s: Mapped[Decimal] = mapped_column(S, default=Decimal("2.5"))
    ramp_after_s: Mapped[Decimal] = mapped_column(S, default=Decimal(3))
    out_ramp_in_s: Mapped[Decimal] = mapped_column(S, default=Decimal(2))
    out_ramp_out_s: Mapped[Decimal] = mapped_column(S, default=Decimal("2.5"))
    limiter: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("0.89"))
    voice_lufs: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    mix_lufs: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal(-16))
    true_peak_db: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("-1.5"))


class MixSpan(IdMixin, WorkspaceMixin, Base):
    __tablename__ = "mix_spans"
    project_id: Mapped[uuid.UUID] = fk("projects")
    kind: Mapped[str] = mapped_column(String(16))
    start_s: Mapped[Decimal] = mapped_column(S)
    end_s: Mapped[Decimal] = mapped_column(S)
    name: Mapped[str | None] = mapped_column(String(200))


class Marker(IdMixin, WorkspaceMixin, Base):
    __tablename__ = "markers"
    project_id: Mapped[uuid.UUID] = fk("projects")
    time_s: Mapped[Decimal] = mapped_column(S)
    kind: Mapped[str] = mapped_column(String(8))
    color: Mapped[str] = mapped_column(String(16), default="Blue")
    name: Mapped[str] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)
    highlighted: Mapped[bool] = mapped_column(Boolean, default=False)
    long_text: Mapped[str | None] = mapped_column(Text)


class StockUse(IdMixin, WorkspaceMixin, Base):
    __tablename__ = "stock_uses"
    shot_id: Mapped[uuid.UUID] = fk("shots")
    asset_id: Mapped[uuid.UUID] = fk("assets")
    source_start_s: Mapped[Decimal] = mapped_column(S, default=Decimal(0))
    start_s: Mapped[Decimal] = mapped_column(S)
    end_s: Mapped[Decimal] = mapped_column(S)
    lut_asset_id: Mapped[uuid.UUID | None] = fk("assets", nullable=True, ondelete="SET NULL")
    guide_frame_asset_id: Mapped[uuid.UUID | None] = fk(
        "assets", nullable=True, ondelete="SET NULL"
    )


class ChecklistItem(IdMixin, WorkspaceMixin, Base):
    __tablename__ = "checklist_items"
    project_id: Mapped[uuid.UUID | None] = fk("projects", nullable=True)
    list: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    order: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


# ── Canvas and AI proposals (ADR-008, ADR-019) ──────────────────────────────


class Canvas(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "canvases"
    project_id: Mapped[uuid.UUID] = fk("projects")
    name: Mapped[str] = mapped_column(String(200))
    viewport: Mapped[dict] = mapped_column(JSONB, default=dict)


class CanvasNode(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A domain node points at exactly one row through a typed FK (cascades on delete)."""

    __tablename__ = "canvas_nodes"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(shot_id, part_id, location_id, voice_block_id, document_id, permit_id)"
            " <= 1",
            name="one_ref",
        ),
    )
    canvas_id: Mapped[uuid.UUID] = fk("canvases")
    kind: Mapped[str] = mapped_column(String(16))
    shot_id: Mapped[uuid.UUID | None] = fk("shots", nullable=True)
    part_id: Mapped[uuid.UUID | None] = fk("parts", nullable=True)
    location_id: Mapped[uuid.UUID | None] = fk("locations", nullable=True)
    voice_block_id: Mapped[uuid.UUID | None] = fk("voice_blocks", nullable=True)
    document_id: Mapped[uuid.UUID | None] = fk("documents", nullable=True)
    permit_id: Mapped[uuid.UUID | None] = fk("permits", nullable=True)
    x: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    y: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    width: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    height: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    parent_id: Mapped[uuid.UUID | None] = fk("canvas_nodes", nullable=True)
    content: Mapped[dict | None] = mapped_column(JSONB)
    style: Mapped[dict | None] = mapped_column(JSONB)
    origin: Mapped[str] = mapped_column(String(8), default="manual")
    proposal_id: Mapped[uuid.UUID | None] = fk("proposals", nullable=True)
    # free tags for «Ordenar por etiquetas»; order matters: the first one decides the column
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default=text("'{}'::text[]")
    )


class CanvasEdge(IdMixin, WorkspaceMixin, Base):
    __tablename__ = "canvas_edges"
    canvas_id: Mapped[uuid.UUID] = fk("canvases")
    source_id: Mapped[uuid.UUID] = fk("canvas_nodes")
    target_id: Mapped[uuid.UUID] = fk("canvas_nodes")
    kind: Mapped[str] = mapped_column(String(12), default="free")
    label: Mapped[str | None] = mapped_column(String(200))
    proposal_id: Mapped[uuid.UUID | None] = fk("proposals", nullable=True)


class Proposal(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "proposals"
    project_id: Mapped[uuid.UUID] = fk("projects")
    canvas_id: Mapped[uuid.UUID | None] = fk("canvases", nullable=True, ondelete="SET NULL")
    request: Mapped[str] = mapped_column(Text)
    context: Mapped[dict] = mapped_column(JSONB, default=dict)
    changes: Mapped[list] = mapped_column(JSONB, default=list)
    summary: Mapped[str] = mapped_column(Text, default="")
    criteria: Mapped[list] = mapped_column(JSONB, default=list)
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    status: Mapped[str] = mapped_column(String(12), default="pending")
    snapshot_id: Mapped[uuid.UUID | None] = fk("snapshots", nullable=True, ondelete="SET NULL")
    origin: Mapped[str] = mapped_column(String(12), default="canvas")
    created_by: Mapped[str | None] = mapped_column(String(64))


class DirectorCriterion(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "director_criteria"
    __table_args__ = (UniqueConstraint("workspace_id", "key"),)
    key: Mapped[str] = mapped_column(String(60))
    rule: Mapped[dict | None] = mapped_column(JSONB)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # name and explanation are i18n keys (criteria.<key>.name/.explanation);
    # custom criteria store their own text
    custom_name: Mapped[str | None] = mapped_column(String(200))
    custom_explanation: Mapped[str | None] = mapped_column(Text)


# ── Versions, exports and the job queue ─────────────────────────────────────


class Snapshot(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "snapshots"
    project_id: Mapped[uuid.UUID] = fk("projects")
    label: Mapped[str] = mapped_column(String(300))
    data: Mapped[dict] = mapped_column(JSONB)
    created_by: Mapped[str] = mapped_column(String(16), default="web")


class Export(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "exports"
    project_id: Mapped[uuid.UUID] = fk("projects")
    kind: Mapped[str] = mapped_column(String(20))
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    asset_id: Mapped[uuid.UUID | None] = fk("assets", nullable=True, ondelete="SET NULL")
    status: Mapped[str] = mapped_column(String(12), default="pending")
    error: Mapped[str | None] = mapped_column(Text)


class Job(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index(
            "ix_jobs_pending",
            "priority",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
        # the run of a paid generation is looked up by the generation it runs (E2E-08)
        Index(
            "ix_jobs_run_generation",
            text("(payload ->> 'generation_id')"),
            postgresql_where=text("kind = 'run_generation'"),
        ),
        # the stale-job requeue (`jobs.requeue_stale`) finds the running ones by age (0066)
        Index(
            "ix_jobs_running_updated",
            "updated_at",
            postgresql_where=text("status = 'running'"),
        ),
    )
    kind: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    priority: Mapped[int] = mapped_column(Integer, default=100)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSONB)


# ── The assistant (ADR-025): conversations and the daily counter ────────────


class AssistantThread(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """One conversation per project, specialist and user. `user_id` is the actor id as text
    (no FK: the dev bypass and MCP actors are not rows of `user`)."""

    __tablename__ = "assistant_threads"
    project_id: Mapped[uuid.UUID | None] = fk("projects", nullable=True)
    specialist: Mapped[str] = mapped_column(String(24))
    user_id: Mapped[str] = mapped_column(Text)
    #: the user's own name for the chat; none means "derived from the first question"
    title: Mapped[str | None] = mapped_column(String(80))


class AssistantMessage(IdMixin, WorkspaceMixin, Base):
    """A turn. A held answer (verdict filter) keeps no text: `content` is empty and `held` set."""

    __tablename__ = "assistant_messages"
    __table_args__ = (
        CheckConstraint(
            "feedback_score IS NULL OR feedback_score IN (0, 1)", name="feedback_score"
        ),
        CheckConstraint(
            "feedback_lens_status IS NULL OR feedback_lens_status IN ('sent', 'failed', 'skipped')",
            name="feedback_lens_status",
        ),
    )
    thread_id: Mapped[uuid.UUID] = fk("assistant_threads")
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[str] = mapped_column(Text, default="")
    cards: Mapped[list] = mapped_column(JSONB, default=list)
    #: tools the model used in the turn (reads and proposals), bounded outputs
    tool_calls: Mapped[list] = mapped_column(JSONB, default=list)
    #: the `@` chips of a user turn as the server resolved them (`{kind, ref, label}`); null for
    #: answers and for messages made before they were stored
    mentions: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="ok")
    held: Mapped[bool] = mapped_column(Boolean, default=False)
    #: replaced by a retry or an edit: kept (it carries cost) but never shown or sent as history
    superseded: Mapped[bool] = mapped_column(Boolean, default=False)
    tokens: Mapped[int | None] = mapped_column(Integer)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    model: Mapped[str | None] = mapped_column(String(120))
    prompt_sha256: Mapped[str | None] = mapped_column(String(64))
    #: the OpenTelemetry trace id (32 hex) of the turn in Lens; null when tracing was off
    trace_id: Mapped[str | None] = mapped_column(String(32))
    #: the person's thumbs on this answer: 1 up, 0 down; null = none given
    feedback_score: Mapped[int | None] = mapped_column(SmallInteger)
    feedback_comment: Mapped[str | None] = mapped_column(Text)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: did the thumbs reach Lens (forwarded in the background): sent, failed or skipped; null = pending
    feedback_lens_status: Mapped[str | None] = mapped_column(String(12))
    feedback_lens_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AssistantUsage(IdMixin, WorkspaceMixin, Base):
    """Messages and cost per specialist and UTC day: the daily cap is enforced on this row."""

    __tablename__ = "assistant_usage"
    __table_args__ = (UniqueConstraint("workspace_id", "specialist", "day"),)
    specialist: Mapped[str] = mapped_column(String(24))
    day: Mapped[date] = mapped_column(Date)
    messages: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal(0))


class WeatherCache(TimestampMixin, Base):
    """Provider forecasts by grid cell. INSTANCE-LEVEL, UNLOGGED, no `workspace_id`, no RLS.

    It is not workspace data: it holds what a public weather API answered for a ~1 km grid
    cell (`lat_e2`/`lon_e2` are the coordinates times 100, rounded), with no project, user or
    workspace attached and no personal data, so two workspaces asking about the same place
    share one provider call. UNLOGGED because it is fully recomputable (one HTTP call): losing
    it after a crash costs a refetch, and skipping the WAL keeps the writes cheap. Only the
    provider's own values are stored; summaries and findings depend on per-workspace thresholds
    and are computed on read.
    """

    __tablename__ = "weather_cache"
    __table_args__ = ({"prefixes": ["UNLOGGED"]},)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    lat_e2: Mapped[int] = mapped_column(Integer, primary_key=True)
    lon_e2: Mapped[int] = mapped_column(Integer, primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    model: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSONB)


class TideCache(TimestampMixin, Base):
    """Tide-table predictions by port and UTC day. INSTANCE-LEVEL, UNLOGGED, no `workspace_id`,
    no RLS.

    Not workspace data: it holds what the IHM public tide service answered for one port and one
    day (`station` is the IHM port id, `day` the UTC date), with no project, user or workspace
    attached and nothing personal. UNLOGGED because it is fully recomputable (one HTTP call per
    row): a crash that truncates it costs a refetch. The port list is one more row, with
    `station = '*'` and `day = PORTS_DAY`, so there is a single cache table.
    """

    __tablename__ = "tide_cache"
    __table_args__ = ({"prefixes": ["UNLOGGED"]},)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    station: Mapped[str] = mapped_column(String(32), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSONB)


class StoragePurge(Base):
    """The files of a deleted workspace that are still in object storage. INSTANCE-LEVEL: the
    workspace row is gone, so there is no `workspace_id` to scope by (and a `jobs` row would have
    gone with it by cascade). FORCE row level security with NO policy: only the owner role reads or
    writes it. The worker removes every object under `<purged_workspace_id>/` and then the row."""

    __tablename__ = "storage_purges"
    purged_workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GenerationPacing(Base):
    """When the next paid call to one provider bucket may start (E2E-08). INSTANCE-LEVEL: a
    provider served by the instance (Vertex) has one quota for every workspace, so its bucket is
    `<provider>/<model>`; a workspace's own key is `ws:<workspace id>/<provider>/<model>`. FORCE row
    level security with NO policy: only the worker's owner role reads or writes it."""

    __tablename__ = "generation_pacing"
    bucket: Mapped[str] = mapped_column(String(240), primary_key=True)
    next_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


__all__ = [name for name in dir() if name[:1].isupper()]


# ── Client delivery (spec §9.4): read-only share links and what the client marks ─────────────


class ClientShare(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A signed, expiring, read-only link to the shots of one project for a client.

    Like `mcp_tokens`, only the public selector (`prefix`), a per-link salt and
    `sha256(salt + token)` are stored: a database leak does not give usable links. The clear token
    is shown once, by `create`. A link never exists for a private project.
    """

    __tablename__ = "client_shares"
    project_id: Mapped[uuid.UUID] = fk("projects")
    label: Mapped[str] = mapped_column(String(120), default="")
    prefix: Mapped[str] = mapped_column(String(16), unique=True)
    salt: Mapped[str] = mapped_column(String(32))
    token_hash: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_viewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClientShareFeedback(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """What the client marked on one shot through one link: a favourite flag and one short comment.
    One row per (link, shot), so the table is bounded by shots x links."""

    __tablename__ = "client_share_feedback"
    __table_args__ = (UniqueConstraint("share_id", "shot_id"),)
    share_id: Mapped[uuid.UUID] = fk("client_shares")
    shot_id: Mapped[uuid.UUID] = fk("shots")
    favorite: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    comment: Mapped[str | None] = mapped_column(String(500))


# ── Gear catalogue (ADR-031) ────────────────────────────────────────────────
# Workspace-wide, not per project: the same camera serves every project. A shot points at the
# pieces it is shot with (`shot_gear`); kits are reusable bags that expand into pieces when they
# are assigned (the kit is not stored on the shot, so editing a kit never rewrites past shots).


class GearItem(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """One physical piece. `specs` is the technical sheet (keys per category, see gear.py);
    the columns are what rules key on: class and weight for the drone regime, cycles for
    batteries, firmware and service dates for the maintenance notices."""

    __tablename__ = "gear_items"
    __table_args__ = (
        CheckConstraint("charge_cycles IS NULL OR charge_cycles >= 0", name="cycles"),
        CheckConstraint("weight_g IS NULL OR weight_g > 0", name="weight"),
        Index(
            "uq_gear_items_external_key",
            "workspace_id",
            "external_key",
            unique=True,
            postgresql_where=text("external_key IS NOT NULL"),
        ),
    )
    category: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200))
    brand: Mapped[str | None] = mapped_column(String(100))
    model: Mapped[str | None] = mapped_column(String(200))
    catalog_key: Mapped[str | None] = mapped_column(String(80))
    serial_number: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="ready", server_default="ready")
    purchased_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    specs: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    photo_asset_id: Mapped[uuid.UUID | None] = fk("assets", nullable=True, ondelete="SET NULL")
    drone_class: Mapped[str | None] = mapped_column(String(8))
    weight_g: Mapped[int | None] = mapped_column(Integer)
    aircraft_registration: Mapped[str | None] = mapped_column(String(60))
    charge_cycles: Mapped[int | None] = mapped_column(Integer)
    cycle_limit: Mapped[int | None] = mapped_column(Integer)
    firmware_version: Mapped[str | None] = mapped_column(String(40))
    firmware_checked_on: Mapped[date | None] = mapped_column(Date)
    next_service_on: Mapped[date | None] = mapped_column(Date)
    external_key: Mapped[str | None] = mapped_column(String(120))


class GearKit(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    __tablename__ = "gear_kits"
    __table_args__ = (UniqueConstraint("workspace_id", "name"),)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)


class GearKitItem(WorkspaceMixin, Base):
    __tablename__ = "gear_kit_items"
    kit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("gear_kits.id", ondelete="CASCADE"), primary_key=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("gear_items.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    order: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))


class ShotGear(WorkspaceMixin, Base):
    __tablename__ = "shot_gear"
    shot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shots.id", ondelete="CASCADE"), primary_key=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("gear_items.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    order: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    note: Mapped[str | None] = mapped_column(String(200))


class GearMaintenance(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """One entry of a piece's log. A firmware entry moves the piece's firmware; a service entry
    with `next_due_on` moves its next service date (the service does it, not a trigger)."""

    __tablename__ = "gear_maintenance"
    item_id: Mapped[uuid.UUID] = fk("gear_items")
    kind: Mapped[str] = mapped_column(String(16))
    done_on: Mapped[date] = mapped_column(Date)
    firmware_version: Mapped[str | None] = mapped_column(String(40))
    next_due_on: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)


class GearDocument(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """Operator registration, pilot certificates and insurance. `item_id` set = it covers one
    piece (an insurance for one drone); null = it covers the whole workspace's operation."""

    __tablename__ = "gear_documents"
    kind: Mapped[str] = mapped_column(String(24))
    holder: Mapped[str | None] = mapped_column(String(200))
    number: Mapped[str | None] = mapped_column(String(120))
    issuer: Mapped[str | None] = mapped_column(String(200))
    valid_until: Mapped[date | None] = mapped_column(Date)
    item_id: Mapped[uuid.UUID | None] = fk("gear_items", nullable=True, ondelete="SET NULL")
    notes: Mapped[str | None] = mapped_column(Text)


class GearModel(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A gear model's spec sheet of this instance (ADR-031 §6 bis). `proposed` is what the AI search
    (or Claude over MCP) found, field by field with its source; only `accepted` ones reach the
    catalogue. `fields` = {name: {value, source_url, official, confidence}}; `specs`, `weight_g` and
    `drone_class` are what accepting the sheet materialised from it."""

    __tablename__ = "gear_models"
    __table_args__ = (
        Index(
            "uq_gear_models_accepted",
            "workspace_id",
            text("lower(brand)"),
            text("lower(model)"),
            unique=True,
            postgresql_where=text("status = 'accepted'"),
        ),
    )
    brand: Mapped[str] = mapped_column(String(100), default="", server_default="")
    model: Mapped[str] = mapped_column(String(200), default="", server_default="")
    category: Mapped[str] = mapped_column(
        String(16), default="accessory", server_default="accessory"
    )
    status: Mapped[str] = mapped_column(String(12), default="proposed", server_default="proposed")
    specs: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    weight_g: Mapped[int | None] = mapped_column(Integer)
    drone_class: Mapped[str | None] = mapped_column(String(8))
    fields: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    sources: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    query: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(12), default="ai_search", server_default="ai_search")
    mode: Mapped[str] = mapped_column(String(10), default="specs", server_default="specs")
    searched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[str | None] = mapped_column(String(64))
    generation_id: Mapped[uuid.UUID | None] = fk("generations", nullable=True, ondelete="SET NULL")


# ── Comments, notifications and their preferences (ADR-038 v2) ──────────────


class CommentThread(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A conversation hanging from a row of the domain (a shot, a place...) or from an empty spot
    of the canvas. `target_id` is NOT a foreign key: deleting the row archives its threads
    instead of taking them along (they are kept, shown as archived, and come back with a restore)."""

    __tablename__ = "comment_threads"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'resolved', 'archived')", name="status"),
        Index("ix_comment_threads_project_target", "project_id", "anchor_kind", "target_id"),
    )
    project_id: Mapped[uuid.UUID] = fk("projects")
    anchor_kind: Mapped[str] = mapped_column(String(16))
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    field: Mapped[str | None] = mapped_column(String(60))
    canvas_x: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    canvas_y: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open")
    #: what the thread was before it was archived (open or resolved), to bring it back as it was
    prev_status: Mapped[str | None] = mapped_column(String(10))
    created_by: Mapped[uuid.UUID | None] = fk("members", nullable=True, ondelete="SET NULL")
    resolved_by: Mapped[uuid.UUID | None] = fk("members", nullable=True, ondelete="SET NULL")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: display names of people who are not members here (only set by an import of an exported
    #: project); a linked member always wins over them
    created_by_name: Mapped[str | None] = mapped_column(String(200))
    resolved_by_name: Mapped[str | None] = mapped_column(String(200))


class Comment(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """One message of a thread. The body holds mentions as `@[Name](member-uuid)`; `mentions` is
    the list of members that were really mentioned (those who see the project)."""

    __tablename__ = "comments"
    thread_id: Mapped[uuid.UUID] = fk("comment_threads")
    author: Mapped[uuid.UUID | None] = fk("members", nullable=True, ondelete="SET NULL")
    body: Mapped[str] = mapped_column(Text)
    mentions: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), default=list, server_default=text("'{}'::uuid[]")
    )
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: display name of an author who is not a member here (set by an import of an exported project)
    author_name: Mapped[str | None] = mapped_column(String(200))


class Notification(IdMixin, WorkspaceMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index(
            "ix_notifications_unread",
            "recipient",
            "created_at",
            postgresql_where=text("read_at IS NULL"),
        ),
        Index("ix_notifications_recipient_created", "recipient", "created_at"),
    )
    recipient: Mapped[uuid.UUID] = fk("members")
    kind: Mapped[str] = mapped_column(String(24))
    project_id: Mapped[uuid.UUID | None] = fk("projects", nullable=True)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class NotificationPref(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """Per person and per kind: in the app and by email. The email delivery itself is not built
    yet (no mail provider): the choice is stored so it works the day one is configured."""

    __tablename__ = "notification_prefs"
    __table_args__ = (UniqueConstraint("member_id", "kind"),)
    member_id: Mapped[uuid.UUID] = fk("members")
    kind: Mapped[str] = mapped_column(String(24))
    in_app: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    email: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))


class ProjectBrief(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """What the client (or the author, for a self-initiated piece) asked for, in fields: one row
    per project. The assistant reads it to propose parts and shots; nothing in it is reality data.
    Empty text means "to be written", never a made-up value."""

    __tablename__ = "project_briefs"
    __table_args__ = (
        UniqueConstraint("project_id"),
        CheckConstraint(
            "budget_amount IS NULL OR budget_amount >= 0", name="budget_amount_not_negative"
        ),
    )
    project_id: Mapped[uuid.UUID] = fk("projects")
    #: null when there is no client (then `self_initiated` is usually true)
    client: Mapped[str | None] = mapped_column(String(300))
    self_initiated: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    product: Mapped[str] = mapped_column(Text, default="", server_default="")
    piece_type: Mapped[str] = mapped_column(Text, default="", server_default="")
    due_date: Mapped[date | None] = mapped_column(Date)
    launch_date: Mapped[date | None] = mapped_column(Date)
    budget_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    budget_currency: Mapped[str | None] = mapped_column(String(3))
    objective: Mapped[str] = mapped_column(Text, default="", server_default="")
    key_points: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    audience: Mapped[str] = mapped_column(Text, default="", server_default="")
    tone: Mapped[str] = mapped_column(Text, default="", server_default="")
    #: ids of rows of `references` (workspace library); a deleted reference is dropped on read
    reference_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), default=list, server_default=text("'{}'::uuid[]")
    )
    #: {"max_duration_s": number|null, "formats": [str], "mandatory": [str]}
    constraints: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    #: [{"name": str, "format": str, "duration_s": number|null, "orientation": str|null}]
    deliverables: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    raw_text: Mapped[str | None] = mapped_column(Text)
    raw_text_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[uuid.UUID | None] = fk("members", nullable=True, ondelete="SET NULL")


class CaptureReceipt(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """What a create returned for an idempotency key, so a client that queued it offline and
    retries gets the same answer instead of a second thing. One row per (person, scope, key): the
    unique constraint is what makes two concurrent retries safe. `request_hash` is the hash of the
    whole payload (image included; for the app's creates also the kind of create and the project):
    the same key with another payload is a 409. Rows older than 30 days are pruned by the next
    claim (`services.idempotency`).

    The answer is kept in one of two ways: a capture (ADR-044) stores `reference_id` and `outcome`
    (a deleted reference leaves `reference_id` null, the retry is told it is gone); the app's
    creates (ADR-049 §9) store `status_code` and `response`, replayed verbatim."""

    __tablename__ = "capture_receipts"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id", "idempotency_key"),)
    user_id: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    reference_id: Mapped[uuid.UUID | None] = fk("references", nullable=True, ondelete="SET NULL")
    outcome: Mapped[str | None] = mapped_column(String(12))
    destination: Mapped[dict | None] = mapped_column(JSONB)
    status_code: Mapped[int | None] = mapped_column(SmallInteger)
    response: Mapped[dict | None] = mapped_column(JSONB)
