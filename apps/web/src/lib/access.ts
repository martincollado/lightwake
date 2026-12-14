// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure logic of sharing a project (E72), teams and invitations (E73) and the spend rule (E74):
// who has access and why, the effective role, links, and the spend form. No React here so it is
// tested on its own.
import type {
  Invitation,
  Member,
  ProjectAccess,
  ProjectAccessEntry,
  Role,
  SpendPolicy,
  SpendPolicyKind,
  Team,
} from './types.ts';

/** The roles a project can give (the owner is not a project role: it sees everything). */
export const PROJECT_ROLES = ['editor', 'viewer', 'client'] as const satisfies readonly Role[];
export type ProjectRole = (typeof PROJECT_ROLES)[number];

/** What the invite forms send (POST /v1/invitations): the landing team and project only when chosen,
 * and the project role only with a project (the API refuses a role without one). */
export function invitePayload(form: {
  email: string;
  role: Role;
  teamId?: string;
  projectId?: string;
  projectRole?: ProjectRole;
}): { email: string; role: Role; team_id?: string; project_id?: string; project_role?: Role } {
  return {
    email: form.email.trim(),
    role: form.role,
    ...(form.teamId ? { team_id: form.teamId } : {}),
    ...(form.projectId
      ? { project_id: form.projectId, project_role: form.projectRole ?? 'editor' }
      : {}),
  };
}

const RANK: Record<Role, number> = { client: 0, viewer: 1, editor: 2, owner: 3 };

/** The lower of two roles (ADR-038: the project role cannot give more than the workspace role). */
export function minRole(a: Role, b: Role): Role {
  return RANK[a] <= RANK[b] ? a : b;
}

/** The role a person really has in a project: their workspace role capped by the project role. */
export function effectiveRole(spaceRole: Role, projectRole: Role): Role {
  return minRole(spaceRole, projectRole);
}

/** True when the effective role is below the one the project gave (the workspace caps it). */
export function isCapped(projectRole: Role, effective: Role): boolean {
  return RANK[effective] < RANK[projectRole];
}

export interface AccessRow {
  key: string;
  kind: 'owner' | 'person' | 'team' | 'invitation';
  /** The member id (person), team id (team), invitation id (invitation). */
  refId: string;
  name: string;
  email: string | null;
  /** Teams the person is in that give them this project, by name. */
  viaTeams: string[];
  /** Whether the person also has their own entry. */
  direct: boolean;
  /** The entry the role selector edits and the remove button deletes (null when only via team). */
  entryId: string | null;
  /** The role in the project; null for the owner (the space's). */
  role: Role | null;
  effective: Role | null;
  capped: boolean;
  /** Team size, for a team row. */
  count: number | null;
  /** Invitation: when it expires. */
  expiresAt: string | null;
  createdAt: string | null;
}

/**
 * The «Con acceso» list: the owner first, then people (direct or through a team), then teams, then
 * pending invitations for this project. A person with a direct entry edits that entry; one who is
 * only in through a team shows the team's role, read only.
 */
export function buildAccessRows(
  access: ProjectAccess,
  invitations: Invitation[],
  projectId: string | null,
): AccessRow[] {
  const owner = access.people.find((p) => p.role === 'owner');
  const rows: AccessRow[] = [];
  const empty = {
    viaTeams: [] as string[],
    direct: false,
    entryId: null,
    count: null,
    expiresAt: null,
    createdAt: null,
  };
  if (owner) {
    rows.push({
      ...empty,
      key: `owner:${owner.member_id}`,
      kind: 'owner',
      refId: owner.member_id,
      name: owner.name ?? owner.email,
      email: owner.email,
      role: null,
      effective: 'owner',
      capped: false,
    });
  }
  const directOf = new Map<string, ProjectAccessEntry>();
  const teamsOf = new Map<string, { team: string; role: Role }[]>();
  for (const entry of access.entries) {
    if (entry.kind === 'member' && entry.member_id) directOf.set(entry.member_id, entry);
    if (entry.kind === 'team' && entry.team) {
      for (const m of entry.members ?? []) {
        const list = teamsOf.get(m.id) ?? [];
        list.push({ team: entry.team, role: entry.role });
        teamsOf.set(m.id, list);
      }
    }
  }
  for (const person of access.people) {
    if (person.role === 'owner') continue;
    const direct = directOf.get(person.member_id);
    const via = teamsOf.get(person.member_id) ?? [];
    const best = [direct?.role, ...via.map((v) => v.role)].filter((r): r is Role => !!r);
    const role = direct?.role ?? best[0] ?? person.role;
    rows.push({
      ...empty,
      key: `person:${person.member_id}`,
      kind: 'person',
      refId: person.member_id,
      name: person.name ?? person.email,
      email: person.email,
      viaTeams: via.map((v) => v.team),
      direct: !!direct,
      entryId: direct?.id ?? null,
      role,
      effective: person.role,
      capped: isCapped(
        best.reduce<Role>((a, b) => (RANK[b] > RANK[a] ? b : a), role),
        person.role,
      ),
    });
  }
  for (const entry of access.entries) {
    if (entry.kind !== 'team') continue;
    rows.push({
      ...empty,
      key: `team:${entry.id}`,
      kind: 'team',
      refId: entry.team_id ?? entry.id,
      name: entry.team ?? '',
      email: null,
      entryId: entry.id,
      role: entry.role,
      effective: entry.role,
      capped: false,
      count: entry.members?.length ?? 0,
    });
  }
  for (const inv of invitations) {
    if (!projectId || inv.project_id !== projectId) continue;
    rows.push({
      ...empty,
      key: `invitation:${inv.id}`,
      kind: 'invitation',
      refId: inv.id,
      name: inv.email,
      email: inv.email,
      role: inv.project_role ?? inv.role,
      effective: inv.project_role ?? inv.role,
      capped: false,
      expiresAt: inv.expires_at,
      createdAt: inv.created_at ?? null,
    });
  }
  return rows;
}

/** People and teams that can still be added: not already there (a team may be added once). */
export function addableTeams(teams: Team[], access: ProjectAccess): Team[] {
  const taken = new Set(access.entries.filter((e) => e.kind === 'team').map((e) => e.team_id));
  return teams.filter((t) => !taken.has(t.id));
}

/** The member that owns an email, if the person already has an account in the space. */
export function memberByEmail(members: Member[], email: string): Member | null {
  const wanted = email.trim().toLowerCase();
  return members.find((m) => m.email.toLowerCase() === wanted) ?? null;
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
export const isEmail = (value: string): boolean => EMAIL.test(value.trim());

/** The link a person opens with an invitation: the instance's landing page, token in the path. */
export function invitationLink(origin: string, token: string): string {
  return `${origin.replace(/\/+$/, '')}/invitacion/${encodeURIComponent(token)}`;
}

/** Whole days until `iso` (rounded up), never negative; null when there is no date. */
export function daysLeft(iso: string | null | undefined, now: Date = new Date()): number | null {
  if (!iso) return null;
  const ms = new Date(iso).getTime() - now.getTime();
  if (Number.isNaN(ms)) return null;
  return Math.max(0, Math.ceil(ms / 86_400_000));
}

export type Elapsed = { unit: 'minutes' | 'hours' | 'days'; n: number };

/** How long ago, in the coarsest unit that is at least one (a minute at least). */
export function elapsedSince(
  iso: string | null | undefined,
  now: Date = new Date(),
): Elapsed | null {
  if (!iso) return null;
  const ms = now.getTime() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return null;
  const minutes = Math.max(1, Math.floor(ms / 60_000));
  if (minutes < 60) return { unit: 'minutes', n: minutes };
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return { unit: 'hours', n: hours };
  return { unit: 'days', n: Math.floor(hours / 24) };
}

/** Two letters for an avatar: first and last word of the name, or the start of the email. */
export function initialsOf(name: string | null | undefined, email?: string | null): string {
  const base = (name ?? '').trim() || (email ?? '').split('@')[0] || '?';
  const parts = base.split(/[\s._-]+/).filter(Boolean);
  const first = parts[0]?.[0] ?? '?';
  const last = parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? '') : (parts[0]?.[1] ?? '');
  return `${first}${last}`.toUpperCase();
}

/** A stable colour slot 1..8 from an id (DESIGN.md «Color por persona»). */
export function colorSlot(id: string): number {
  // FNV-1a: ids are UUIDs, whose characters would bunch up under a plain sum.
  let hash = 0x811c9dc5;
  for (const ch of id) hash = Math.imul(hash ^ ch.charCodeAt(0), 0x01000193) >>> 0;
  return (hash % 8) + 1;
}

// ── The spend rule (E74) ────────────────────────────────────────────────────

export const SPEND_POLICIES = [
  'owner_only',
  'per_user_cap',
  'open',
] as const satisfies readonly SpendPolicyKind[];
/** The API's own ceiling for a cap (MAX_CAP in the settings service). */
export const SPEND_CAP_MAX = 100_000;

export interface SpendForm {
  policy: SpendPolicyKind;
  /** Free text: a comma is a decimal separator. Blank means no limit of that kind. */
  dailyUsd: string;
  assistantDaily: string;
}

export type SpendProblem =
  | 'usd_invalid'
  | 'usd_range'
  | 'assistant_invalid'
  | 'assistant_range'
  | 'cap_needed';

export interface SpendValidation {
  ok: boolean;
  problems: SpendProblem[];
  /** The body for `PUT /v1/settings/spend-policy`, only when ok. */
  body: SpendPolicy | null;
}

function parseAmount(text: string): number | null | 'bad' {
  const clean = text.trim().replace(',', '.');
  if (clean === '') return null;
  const value = Number(clean);
  return Number.isFinite(value) ? value : 'bad';
}

/**
 * The same rules the API enforces: a cap is between 0 and the ceiling, the message limit is a whole
 * number, and «tope diario» needs at least one of the two. The limits are only sent with that rule.
 */
export function validateSpendForm(form: SpendForm): SpendValidation {
  const problems: SpendProblem[] = [];
  let usd: number | null = null;
  let messages: number | null = null;
  if (form.policy === 'per_user_cap') {
    const a = parseAmount(form.dailyUsd);
    if (a === 'bad') problems.push('usd_invalid');
    else if (a !== null && (a < 0 || a > SPEND_CAP_MAX)) problems.push('usd_range');
    else usd = a;
    const b = parseAmount(form.assistantDaily);
    if (b === 'bad' || (b !== null && !Number.isInteger(b))) problems.push('assistant_invalid');
    else if (b !== null && (b < 0 || b > SPEND_CAP_MAX)) problems.push('assistant_range');
    else messages = b;
    if (problems.length === 0 && usd === null && messages === null) problems.push('cap_needed');
  }
  if (problems.length > 0) return { ok: false, problems, body: null };
  return {
    ok: true,
    problems,
    body: { policy: form.policy, per_user_daily_usd: usd, assistant_per_user_daily: messages },
  };
}

/** The form a stored rule opens with; an unset rule shows what is in force. */
export function spendFormFrom(
  stored: SpendPolicy | undefined,
  effective: SpendPolicyKind | undefined,
): SpendForm {
  const policy = stored?.policy ?? effective ?? 'open';
  return {
    policy,
    dailyUsd: stored?.per_user_daily_usd != null ? String(stored.per_user_daily_usd) : '',
    assistantDaily:
      stored?.assistant_per_user_daily != null ? String(stored.assistant_per_user_daily) : '',
  };
}

/** Whether the form differs from what is stored (the save button stays quiet until it does). */
export function spendFormChanged(
  form: SpendForm,
  stored: SpendPolicy | undefined,
  effective: SpendPolicyKind | undefined,
): boolean {
  const base = spendFormFrom(stored, effective);
  const caps = form.policy === 'per_user_cap';
  return (
    form.policy !== base.policy ||
    (caps &&
      (form.dailyUsd.trim() !== base.dailyUsd ||
        form.assistantDaily.trim() !== base.assistantDaily))
  );
}
