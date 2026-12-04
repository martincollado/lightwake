// SPDX-License-Identifier: AGPL-3.0-or-later
// People in a project (DESIGN.md §6f): colours, one entry per person and what each is doing.
import type { LivePeer } from './live.ts';

/** Wire colour index 0..7 -> the CSS variable of the design token (`--presence-1` … `--presence-8`). */
export const presenceVar = (index: number): string =>
  `var(--presence-${((((Math.trunc(index) || 0) % 8) + 8) % 8) + 1})`;

export const isAgent = (p: Pick<LivePeer, 'kind'>): boolean => p.kind === 'agent';

/**
 * One entry per PERSON (two tabs of one person are one), in order of arrival. An agent is never a
 * person: its `user` is the one it acts for, and must not hide that person (or be hidden by them).
 */
export function people(peers: readonly LivePeer[]): LivePeer[] {
  const seen = new Set<string>();
  return peers.filter((p) => !isAgent(p) && !seen.has(p.user) && Boolean(seen.add(p.user)));
}

/** The agents of the room, once each (an agent is one peer, never merged by user). */
export function agentsOf(peers: readonly LivePeer[]): LivePeer[] {
  const seen = new Set<string>();
  return peers.filter((p) => isAgent(p) && !seen.has(p.peer) && Boolean(seen.add(p.peer)));
}

/**
 * Who «Ahora en el proyecto» lists, in order: you, then the agents, then the other people. Your own
 * agent is not you: it stays in the list. The header count is this list's length.
 */
export function roster(me: LivePeer | null, peers: readonly LivePeer[]): LivePeer[] {
  const others = people(peers).filter((p) => p.user !== me?.user);
  return [...(me ? [me] : []), ...agentsOf(peers), ...others];
}

/** What follow is keyed by: a person's user, or an agent's peer id (its user is someone else). */
export const followKey = (p: Pick<LivePeer, 'kind' | 'peer' | 'user'>): string =>
  isAgent(p) ? p.peer : p.user;

/** An agent with no beacon for this long (or one that says `idle`) is waiting. */
export const AGENT_IDLE_MS = 30_000;

/** Waiting: it said so, it never said anything, or it has been quiet for 30 s. */
export function agentIdle(p: Pick<LivePeer, 'state' | 'activityAt'>, now: number): boolean {
  const a = p.state.activity;
  return !a || a.status === 'idle' || p.activityAt === null || now - p.activityAt >= AGENT_IDLE_MS;
}

export interface AgentLineCopy {
  working: string;
  workingOn: string; // {n}
  workingOnOne: string;
  idle: string;
}

/** The line under an agent's name: «Trabajando · 3 elementos» or «En espera». */
export function agentLine(
  p: Pick<LivePeer, 'state' | 'activityAt'>,
  now: number,
  copy: AgentLineCopy,
): string {
  if (agentIdle(p, now)) return copy.idle;
  const n = new Set(p.state.activity?.targets ?? []).size;
  if (n === 0) return copy.working;
  return n === 1 ? copy.workingOnOne : copy.workingOn.replace('{n}', String(n));
}

/** «Lucía» out of «Lucía Ferrer»: how an agent says whom it acts for. */
export const behalfFirstName = (p: Pick<LivePeer, 'onBehalfOf'>): string | null =>
  p.onBehalfOf?.name ? firstName(p.onBehalfOf.name) : null;

/** «comprobando permisos de 3 planos» out of «Comprobando permisos de 3 planos». */
export const lowerFirst = (s: string): string => (s ? s.charAt(0).toLowerCase() + s.slice(1) : s);

export { initialsOf as initials } from './access.ts';

export const firstName = (name: string): string => name.trim().split(/\s+/)[0] || name;

export type Activity =
  | { kind: 'editingSheet'; code: string }
  | { kind: 'moving'; what: string | null }
  | { kind: 'canvas'; part: number | null }
  | { kind: 'page'; page: string }
  | { kind: 'none' };

/**
 * What a person is doing, from the presence they send: dragging a node beats typing in a sheet,
 * which beats just being on a screen.
 */
export function activityOf(peer: Pick<LivePeer, 'state'>): Activity {
  const s = peer.state;
  if (s.moving) return { kind: 'moving', what: s.moving.label ?? null };
  if (s.editing?.kind === 'shot') return { kind: 'editingSheet', code: s.editing.id };
  if (s.page === 'canvas') return { kind: 'canvas', part: s.part ?? null };
  if (s.page) return { kind: 'page', page: s.page };
  return { kind: 'none' };
}

export interface ActivityCopy {
  canvas: string;
  canvasPart: string; // {part}
  editingSheet: string; // {code}
  moving: string; // {what}
  movingNode: string;
}

/** The line under a name in «Ahora en el proyecto». `pageLabel` names a screen (`nav.*`). */
export function describeActivity(
  activity: Activity,
  copy: ActivityCopy,
  pageLabel: (page: string) => string | undefined,
): string {
  switch (activity.kind) {
    case 'editingSheet':
      return copy.editingSheet.replace('{code}', activity.code);
    case 'moving':
      return activity.what ? copy.moving.replace('{what}', activity.what) : copy.movingNode;
    case 'canvas':
      return activity.part !== null
        ? copy.canvasPart.replace('{part}', String(activity.part))
        : copy.canvas;
    case 'page':
      return pageLabel(activity.page) ?? '';
    case 'none':
      return '';
  }
}

/** Who is typing in which field of a sheet: field -> the people (not you) in it. */
export function editorsByField(
  peers: readonly LivePeer[],
  sheet: { kind: string; id: string },
): Map<string, LivePeer[]> {
  const out = new Map<string, LivePeer[]>();
  for (const p of peers) {
    const e = p.state.editing;
    if (!e || e.kind !== sheet.kind || e.id !== sheet.id || !e.field) continue;
    out.set(e.field, [...(out.get(e.field) ?? []), p]);
  }
  return out;
}

/** Who else is on this sheet (typing in any of its fields or just editing it). */
export function onSheet(
  peers: readonly LivePeer[],
  sheet: { kind: string; id: string },
): LivePeer[] {
  return people(
    peers.filter((p) => p.state.editing?.kind === sheet.kind && p.state.editing.id === sheet.id),
  );
}

export interface ChangeSummary {
  /** Distinct rows of the shots table that changed, when the events name them. */
  shots: number;
  /** Who made them (display names, in order of first change). */
  names: string[];
}

/** The numbers of the «Hay cambios · 2 planos · Iker y Nora» pill. */
export function summarizeChanges(
  events: readonly {
    kind: string;
    ids: string[] | null;
    by: string | null;
    /** The agent that made it (ADR-052): named by itself, even when it acts as this same person. */
    agent?: string | null;
  }[],
  nameOf: (user: string) => string | undefined,
): ChangeSummary {
  const shots = new Set<string>();
  const names: string[] = [];
  for (const e of events) {
    if (e.kind === 'shots' && e.ids) for (const id of e.ids) shots.add(id);
    const name = e.agent || (e.by ? nameOf(e.by) : undefined);
    if (name && !names.includes(name)) names.push(name);
  }
  return { shots: shots.size, names };
}

/** The avatars of the stack: you first, then the others by arrival, at most `max`, and how many are left for «+n». */
export function stackOf<T extends { user: string }>(
  me: T | null,
  others: readonly T[],
  max = 4,
): { shown: T[]; rest: number } {
  const everyone = [...(me ? [me] : []), ...others.filter((p) => p.user !== me?.user)];
  const shown = everyone.slice(0, max);
  return { shown, rest: everyone.length - shown.length };
}

/** The avatars of the stack out of an ordered roster: at most `max` and how many are left for «+n». */
export function stackRoster<T>(everyone: readonly T[], max = 4): { shown: T[]; rest: number } {
  const shown = everyone.slice(0, max);
  return { shown, rest: everyone.length - shown.length };
}
