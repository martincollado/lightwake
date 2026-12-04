# Extension points (ADR-046)

The base (Community, AGPL) asks seven small interfaces (plus one hook for API routes, below) instead of branching on the edition. `ee/`
(`lightwake_ee`) and the private `lightwake-cloud` replace them at startup. The code lives in
`lightwake_domain.extensions`; read the docstrings of `protocols.py` for the exact contract.

| Point | Question it answers | Community |
| --- | --- | --- |
| `Edition` | Which edition runs, static limits (`max_workspaces`, `editor_seats`, `features`) | `community`, 1 workspace, 5 editor seats, no `ee` features |
| `Entitlements` | `editor_seat_limit`, `allows`, `account_deletion_blockers`, `active_project_limit`, `space_key_monthly_limit`, `storage_limit_bytes`, `capability` | Seats and `allows` answer from `Edition`; nothing holds back an account deletion; projects, storage and capabilities are unlimited / allowed |
| `UsageMetering` | `charge(AIUsage)`, `refund(workspace_id, reference)` for paid AI; optional `gateway_key`, `settle` | Charges nothing |
| `AuthProviders` | `methods()`: allowed sign-in method ids | Google, GitHub, OIDC, magic link (no SAML, no SCIM) |
| `AuditSink` | `emit(AuditRecord)` for every audited action | structlog logger `lightwake.audit` |
| `SupportDesk` | `available()`, `open_ticket`, `my_tickets`, `thread`, `reply`: support tickets between a person and the instance's operator | No desk: the studio shows its `CONTACT_EMAIL` (if set) and the writes answer 409 `support_unavailable` |
| `WorkspaceProvisioning` | `create_workspace(session, actor, name)` | Only an owner creates one; the instance never holds more than the edition's limit or `MAX_WORKSPACES`, whichever is lower (by default: the first workspace only, then `WorkspaceLimitError`) |

## Rules for implementations

- Always reached through `get_extensions()`; never import `lightwake_ee` or Cloud from the base.
- Answers are values, not exceptions: `None` limit means unlimited, `False` means "no". The
  base raises the domain error (`SeatLimitError`, `WorkspaceLimitError`, both HTTP 409 with a stable
  `code`).
- Cheap to call on every request; cache anything slow (licence, billing plan).
- `AuditSink.emit` is synchronous, runs before the transaction commits and must not touch the
  session. A raising sink is logged and ignored. The `audit_log` rows are still written by the base;
  a sink is an addition (Community: structlog; `ee/`: whatever it needs).

## Limits, capabilities and AI usage

Same pattern as seats: the implementation answers a **value**, the base measures usage as the app
role under RLS, compares and refuses additions only (never removing or blocking what a workspace
already has). The check lives in one module, `lightwake_domain.services.entitlements`, called from
the services; routes and MCP tools never decide.

```python
@dataclass(frozen=True)
class Limit:        value: int | None = None;  upgradable: bool = False   # None = unlimited
@dataclass(frozen=True)
class Capability:   allowed: bool = True;      upgradable: bool = False

class Entitlements(Protocol):                       # the first two are the original contract
    async def editor_seat_limit(self, workspace_id) -> int | None
    async def allows(self, workspace_id, feature: str) -> bool
    async def active_project_limit(self, workspace_id) -> Limit
    async def space_key_monthly_limit(self, workspace_id) -> Limit   # projects a month through space keys
    async def storage_limit_bytes(self, workspace_id) -> Limit
    async def capability(self, workspace_id, capability: str) -> Capability   # MCP, ANIMATIC
```

`allows` stays opt-in (`ee`/plan features, `False` for anything unknown); `capability` is the
opposite (unknown means `PERMITTED`), which is why the MCP and the animatic do not use `allows`. A
plugin installed before these three methods existed is answered unlimited / allowed, in
`services.entitlements` only, so extending the contract breaks nobody.

| Moment | Service | Asks | Refused with (HTTP 402) |
| --- | --- | --- | --- |
| Create a project (also import and from a template) | `projects.create_project` | `active_project_limit` vs non-archived projects, under the workspace row lock | `project_limit` |
| Reactivate an archived project | `projects.update_project` (status leaves `archived`) | same | `project_limit` |
| Create a project through a space key | `space_keys.create_project_from_brief` | `space_key_monthly_limit` vs the keys' ledger of the month (the key's own quota applies first) | `quota_exceeded` (HTTP 429) |
| Accept an upload | `media.store_asset`, before the bytes are written | `storage_limit_bytes` vs `sum(assets.bytes)` + the new file | `storage_limit` |
| Use the MCP server | the MCP's `McpEntitlement` middleware on every tool call (listing tools and OAuth consent stay open) | `capability(MCP)` | `feature_unavailable` |
| Export the animatic | `open_exports.export_otio`, `runner_packages.create_package` | `capability(ANIMATIC)` | `feature_unavailable` |

Not refused on purpose: a generated result (the provider was already paid), derived files, and the
platform's own files (the runner's reference mix, guides, Resolve packages). Storage is not serialised, so concurrent uploads may
overshoot by one file. Known gaps: `register_asset` of an object already in the bucket and downloads by URL (a worker
job) are not gated yet.

The error is `EntitlementDeniedError` (`code`, `upgradable`, context `limit`/`used`). The API answers
`application/problem+json` with `status: 402`, `code`, the usual string `context` and a **boolean**
top-level `upgradable`; the MCP answers a tool error `"<code>: <message> (a higher plan lifts this)"`
or `"(no plan lifts this)"`. The web only needs the code; the notice screens are designed apart.

### Account deletion

`account_deletion_blockers(session, user_id, owned_workspace_ids) -> Sequence[DeletionBlocker]` is
asked before an account is deleted ([account-deletion.md](account-deletion.md)), on the preview and
again inside the deletion. `owned_workspace_ids` is **every** workspace the person owns, not only
the ones that would be deleted: a co-owned one they would only leave is in it too, because the
person leaving may be who pays for it. `session` is the owner-role one (no workspace scope: filter by id), read
only. A `DeletionBlocker(code, workspace_id)` refuses the deletion (HTTP 409
`account_deletion_blocked`); Cloud uses `subscription_active` for a workspace they own whose
subscription would keep billing.

**This one fails closed.** A plugin without the method gets `billing_unchecked` and nobody on that
instance can delete their account until it answers: deleting is irreversible, and a subscription
left behind would keep charging. **An inherited method does not count either**: the class that is
registered must define it, so a billing edition built on `CommunityEntitlements` or
`LicenseEntitlements` cannot take over their "nothing is billed" by accident. An installed edition
that replaces `entitlements` must add it before taking a base release that has account deletion.

### UsageMetering (paid AI)

A sixth point rather than more `Entitlements` methods: those are cheap, cacheable questions with no
side effects, while charging writes, must be idempotent and has a way back.

```python
@dataclass(frozen=True)
class AIUsage:  workspace_id; reference: str; estimated_cost: Decimal; cost_unit: str
                origin: Origin; provider: str; kind: str
                settled: bool = False; model: str | None; input_tokens: int | None
                output_tokens: int | None; actor: str | None   # the last five: see "Settled usage"
@dataclass(frozen=True)
class Charge:   allowed: bool = True; charged: int = 0; code: str | None = None; upgradable: bool = False

class UsageMetering(Protocol):
    async def charge(self, usage: AIUsage) -> Charge
    async def refund(self, workspace_id, reference: str) -> None
```

- Called by `generations.approve` and `approve_batch` (the explicit yes), after the budget, the
  owner's policy and the monthly cap passed. The batch is all or none: if the Nth charge is refused,
  the ones this call already took are refunded and nothing is approved.
- `reference` is `generation:<id>`: the idempotency key, so a retried approval charges once.
- `origin` is `Origin.INSTANCE` when the instance serves the provider (`managed_providers`, known only
  to the API layer, hence the required `managed=` argument of `approve`, `approve_batch`,
  `approvals.approve_or_request`, `approvals.approve_request` and `gear_models.approve_enrichment`),
  else `Origin.WORKSPACE` (own key). **An own key is never charged or stopped**: the base ignores a
  refusal for `WORKSPACE`.
- A refusal is a value (`allowed=False`, `code` = `credits_insufficient` by default, or
  `credits_cap_reached`) that the base raises as `EntitlementDeniedError`. An exception from the
  metering is not swallowed: the approval fails, so a broken metering cannot hand out free AI.
- `refund` is called when an approved generation is discarded (alone or in a batch) and when a run
  fails (nothing was delivered). It must be idempotent and a no-op for a reference never charged,
  because the base does not remember which generations were charged.
- Not metered: `register_external` (Claude's own connectors; already spent).
- **Settled usage (assistant turns).** An assistant turn costs an unknown amount until the model has
  answered, so it cannot be approved beforehand. Once the turn is stored (answered, stopped, or
  failed after paid rounds), the base calls `charge` ONCE with the real cost (all tool rounds
  summed, at the workspace's or the model's price per million tokens), `kind="assistant"`,
  `settled=True`, the token counts, the model and `actor` (`<via>:<user id>`), and
  `reference="generation:<id>"` of the `generations` row the spend panel sums, so the two can never
  disagree and a repeated report is idempotent. The spend is already incurred: the metering should
  record it (it may take a balance below zero) and refuse the next paid action instead. The base
  never loses the answer to it: a refusal is logged (`ai_usage_refused`) and a metering that raises
  is logged (`ai_metering_failed`) and ignored. Turns with no cost (no price, no tokens) are not
  reported. The brief organizer (`assistant/brief.py`) reports the same way.
- **A refunded reference may be charged again.** A refused batch refunds the images it already
  charged, and the same `generation:<id>` references are charged when it is approved later; a
  refund must not leave an "already charged" marker that makes that charge free.
- A `refund` that raises never hides the outcome that triggered it: a failed run is still recorded
  as failed and a refused batch still raises its own refusal (both log `ai_refund_failed`).
  Discarding an approved generation lets the error out instead, so the discard can be retried.
- Known gap: the charge is a separate effect from the approval transaction. It runs as the last
  gate of the budget, cap and policy checks, but a later failure before the commit (the live event,
  the gear job being queued) rolls the approval back and leaves the charge until the retry, which is
  idempotent per reference. Nothing refunds it by itself.

#### Optional companions: a gateway key per workspace and the real cost

Three methods a metering may add (an older one without them still satisfies the protocol, and the
base then behaves as Community: the instance's single gateway key, nothing settled). Read with
`getattr` by `services.entitlements`.

```python
async def gateway_key(self, workspace_id: uuid.UUID) -> str | None
async def settle(self, workspace_id: uuid.UUID, reference: str, actual_cost: Decimal,
                 cost_unit: str, request_id: str | None) -> None
async def revoke_gateway_key(self, workspace_id: uuid.UUID) -> bool
```

- **`gateway_key`**: the LiteLLM virtual key the instance-served AI of this workspace must use, so
  the gateway caps and measures each workspace apart (Cloud mints one per workspace). Asked once per
  unit of AI work (a generation run, an assistant turn, a brief), so cache it. `None` keeps the
  instance key. An exception is logged (`ai_gateway_key_failed`) and the instance key is used: the
  work is still charged by `charge`, only the gateway's per-workspace cap and figures are lost.
- The key travels in a context variable (`ai.gateway_scope.use_gateway`), not through the
  factories: the native routes (`VertexConfig.bind`) and the OpenAI client of the assistant
  (`agents.gateway_http_client`) read it per request. Inside a scope the base also sends the opaque
  user id (`x-litellm-end-user-id` or `user`) and the workspace id in metadata as `lw_workspace`
  (LiteLLM refuses a body field named `workspace_id`).
- **`settle`**: called after a generation run completes, with the real cost. Through the gateway it
  is its `x-litellm-response-cost` (its price list x what was generated; 0 for a cache hit) and
  `request_id` its `x-litellm-call-id`; otherwise the provider's own figure. Best effort: an
  exception is logged (`ai_settle_failed`) and the estimate stays charged. Must be idempotent and a
  no-op for a reference never charged or refunded. A failed run is refunded, never settled.
- **`revoke_gateway_key`**: called for each workspace an account deletion removed, AFTER the
  deletion committed (`services.entitlements.revoke_gateway_keys`). Idempotent: `True` when nothing
  is left (revoked, or the workspace never had a key), `False` when the gateway refused and an
  edition-side prune must retry. Best effort: `False` is logged as `ai_gateway_revoke_pending`, an
  exception as `ai_gateway_revoke_failed`; neither fails the deletion.
- **On any instance with `AI_BACKEND=litellm`, with or without the companions**, the gateway's
  cost is the actual cost: of image and Lyria generations (what the spend panel shows), and of an
  assistant turn or brief whose responses were all priced, which then no longer uses
  `assistant_price_per_mtok` (the workspace's price per million tokens stays the estimate and the
  fallback). The native calls also carry the tag `lightwake`, so a gateway policy attached by that
  tag now applies to them too.
- Assistant turns and briefs need no `settle`: they are reported once as settled usage, and with a
  gateway that priced every response of the turn, the cost reported is the gateway's total
  instead of the price table's. A streamed response carries no cost header, so a turn with one
  falls back to the price table.

## Support tickets and the operator's notices

`SupportDesk` lets a person write to whoever runs the instance from the studio. The base owns the
screens, the `/v1/support` routes and the validation (`lightwake_domain.services.support`: kinds
`problem`, `idea`, `question`; subject up to 120 characters, body up to 4,000; the opening path only
when it is a path of the studio). The desk owns the storage and who answers, so a Community instance
needs no tables for it.

- **A ticket belongs to a person, not to a workspace.** The base always calls the desk with the
  session's `user_id`, and a desk must only return that person's tickets: a teammate, the
  workspace owner included, never reads what someone else wrote to support. The workspace, the
  role, the edition, the language and the path are a `SupportContext` frozen when the ticket is
  opened.
- Any member may ask, a client included. Status changes and staff replies are not in the protocol:
  they are the operator's (Cloud: its console, through the operator API).
- `thread()` and `reply()` answer `None` for a ticket that is not the person's, and the API says
  404 without saying whether it exists.

The operator answers through the bell with two kinds of notification that no member can create:
`announcement` (a notice) and `support_reply`. `lightwake_domain.services.notifications.broadcast`
writes them with the OWNER session (no workspace scope), one row per membership the audience
matches (everybody, one workspace, one person, or one person in one workspace), in one statement,
idempotent per `reference` (stored as `payload.ref`). A notice carries its title and body in every
interface language (`es`, `en`), a severity (`info`, `warn`, `critical`) and an optional studio
path. Both kinds always arrive in the app and are not offered as a preference. A person in several
workspaces gets one row per bell.

## Editor seats

A seat is an owner or an editor (workspace role); viewers and clients are free and unlimited.
`workspaces.require_editor_seat` is the single check. It runs when:

- inviting an owner/editor (open owner/editor invitations of people who are not members yet count,
  so seats cannot be over-promised; inviting someone already in takes no seat),
- changing a viewer/client to owner/editor (`set_role`),
- a person joins as owner/editor by invitation or allowed domain (`resolve_member`; the very first
  owner of an empty instance is exempt). With no free seat the person is refused as "not a member"
  (403, the invitation stays open) until the owner frees a seat; `error.context` has `limit`, `used`.

It only refuses additions: people already in are never removed or blocked, even over the limit
(for example after a licence expires). The error has code `seat_limit` and context `limit`, `used`.

## API routes from a plugin

`Extensions.api_routers` is a list of `build(ctx) -> fastapi.APIRouter` callables, empty in Community.
The API (`lightwake_api.extensions.mount_extension_routers`) calls each one once at startup with an
`ApiContext` and includes the router, so a plugin adds endpoints without the base importing it and
without the plugin importing `lightwake_api`. The context carries the API's own pieces: `current_actor`
and `db` (FastAPI dependencies: the signed-in actor and an app-role session bound to their workspace,
RLS applied), `owner_factory(request)` and `app_factory(request)` (session factories, for lookups that
happen before a workspace is known, such as a bearer token), and `public_origin(request)`.

Rules: mounting is decided at startup, a licence or plan is not, so **every request checks its own
entitlement** (`get_extensions().entitlements.allows(workspace_id, feature)`) and answers 404 or
402 when it is off; a router that fails to build stops the app from starting.

## Registering from `ee/` or Cloud

Provide `register(extensions: Extensions) -> None` and assign the points you replace:

```python
# lightwake_ee/__init__.py
from lightwake_domain.extensions import Extensions


def register(ext: Extensions) -> None:
    if not license_is_valid():  # no licence: stay Community
        return
    ext.edition = EnterpriseEdition(...)
    ext.entitlements = LicenseEntitlements(...)  # replace together with the edition
    ext.audit = TableAuditSink()
```

Loaded from either place at the first `get_extensions()` call:

1. The `lightwake.extensions` entry-point group (`[project.entry-points."lightwake.extensions"]`;
   the entry point is the callable or a module with `register`).
2. The `LIGHTWAKE_EXTENSIONS` environment variable: comma-separated module names, each with a
   module-level `register`.

Loading is lazy (first `get_extensions()`, in practice the first request or audited action). A
plugin that fails to import or register raises there, on purpose: no silent fallback to Community. Community's `Entitlements`
and `WorkspaceProvisioning` read the Community `Edition`, so replacing only `edition` changes
nothing: replace `entitlements` (and `provisioning` for multiple workspaces) as well. Tests can call
`reset_extensions()` to rebuild the registry.

## The Enterprise implementation (`ee/`)

`ee/lightwake_ee` is a separate workspace package (commercial licence, `ee/LICENSE`) registered by the
`lightwake.extensions` entry point; the base never imports it. Its `register` reads a signed licence
(`LIGHTWAKE_LICENSE` or `LIGHTWAKE_LICENSE_FILE`, Ed25519, checked offline) and, only if it is valid,
replaces:

- `edition` and `entitlements`: seats and features come from the licence; Enterprise has
  no workspace limit (`provisioning` is Community's, which follows `edition.max_workspaces`);
- `auth_providers`: Community's methods plus `saml` and `scim` when licensed. SCIM is implemented and
  mounted through `api_routers` (see `ee/README.md`); SAML is still a skeleton that raises
  `NotImplementedFeatureError`;
- `audit`: structlog plus an optional JSONL file and signed webhook, with the `audit_export` feature.

With no valid licence `register` changes nothing: the instance is Community, a warning says why and
data is never blocked. Details, licence format and the issuing script are in `ee/README.md`.

## Several workspaces per instance (ADR-002 phase B)

The base ships the capability; the edition turns it on by replacing `provisioning` (Community keeps
one workspace, a second `POST /v1/workspaces` answers 409 `workspace_limit`). A replacement must
count workspaces across the whole instance, so it is called with an owner-role session, and it
must return a workspace that `workspaces.create_workspace` then gives to its creator as owner in
the same transaction (an empty workspace would be claimable by the next sign-in).

### Breaking change: `create_workspace` receives the actor

`WorkspaceProvisioning.create_workspace(session, name)` became
`create_workspace(session, actor, name)`, so an edition can decide per person (Cloud: how many
workspaces one account holds; Community: only owners). To adapt an external implementation:

1. Add the `actor: Actor | None` parameter between `session` and `name` (`from lightwake_domain.auth
   import Actor`). Callers pass it positionally.
2. `actor` carries `user_id` and `role` (the person's role in the workspace they act in, read from
   the membership row in the same transaction, not from a cached actor). `None` happens only for the
   instance bootstrap (the first sign-in on an instance with no workspace, nobody is a member yet):
   allow it for the first workspace, as Community does.
3. Raise `ForbiddenError` when the person may not create workspaces and `WorkspaceLimitError` when
   they (or the instance) may not hold another. Community's rule is `role == OWNER`; an
   implementation that does not check the role lets any member, even a viewer, who reaches the
   route create spaces (the service already requires an owner of the current workspace, but do not
   rely on it alone).
4. Subclasses or wrappers of `SingleWorkspaceProvisioning` (as `ee/` does: it passes its own
   `Edition`) need no change beyond the signature if they override the method.

### Answering ahead of time: `can_create_workspace`

`GET /v1/me` tells the web whether to offer «Crear espacio» (`can_create_workspace`). The base asks
the instance cap `limit` first (Community, `MAX_WORKSPACES`: reached means no), then the
provisioning's optional `async can_create_workspace(session, actor) -> bool` when it has one, else
assumes yes.
An edition whose rule is per person (Cloud: how many workspaces the account's plan lets one owner
hold) should implement it with the same count `create_workspace` uses, or the switcher offers a
creation that the `POST` then refuses with 409. It is optional: implementations without it keep
working.

Community also reads the optional `MAX_WORKSPACES` (a whole number of 1 or more, read when the registry
is built, on first use; a bad value makes that first call fail, loudly). It can only lower the edition's limit, so on
Community (limit 1) it changes nothing, and on an edition without a limit it caps the instance.

When the last owner's account is deleted, the database cascade removes their memberships and the
workspace keeps its data with nobody in it. Such an empty workspace never gets an owner by itself:
no invitation opens it (the owners who wrote them are gone), and only the instance's default
workspace can be claimed again (the first sign-in, bound by `OWNER_EMAIL`: with it unset, anyone who
signs in first becomes the owner, as on any empty instance; claiming it deletes the invitations
left in it). Any other empty workspace stays closed and its data is kept
until the operator recovers or drops it. Members who remain in a workspace without an owner
cannot be promoted by anyone in the product: that is also an operator task.

Which workspace a request acts in:

| Caller | Workspace |
| --- | --- |
| Web session (API, live socket, MCP session token) | `session.active_workspace_id` if the person still belongs to it, else the last one they used (`members.last_used_at`), else the first they joined. It is a hint, re-checked on every request |
| Personal `rdj_` token, MCP OAuth grant, capture token | The workspace it was created or consented in, for life; never follows the session. Leaving that workspace ends it |
| `MCP_API_KEY` | The default workspace (the first one created) |
| Sign-in without membership | The workspace of a live invitation, else the default workspace (first owner, allowed domains) |

API: `GET /v1/workspaces`, `POST /v1/workspaces` (owner of the current workspace),
`POST /v1/workspaces/active`. A switch is seen at once by the replica that served it and, through
the access event it emits for the workspace the person leaves, by the other API replicas (with the
live hub on; without it, within the 15 seconds of the actor cache). The MCP's session-token path
has its own 15-second cache. There is no
selector in the web yet: it needs a design in Pen first.
