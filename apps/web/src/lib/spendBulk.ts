// SPDX-License-Identifier: AGPL-3.0-or-later
// E18 · «Aprobar y generar todo». Pure logic of the spend page's grouped actions: which rows can
// go in a set, what one confirmation approves, runs and discards, the totals by kind, and the
// calls per project. No React and no fetching here, so it is tested on its own.
import type { BudgetedGeneration } from './frames.ts';
import { isActive, RUNNABLE_KINDS } from './spendRun.ts';
import type { SpendRow } from './types.ts';

export { RUNNABLE_KINDS };

/** What the set routes return: the ids the call acted on, and every member as it is now. */
export interface SetOut {
  approved?: string[];
  discarded?: string[];
  items: BudgetedGeneration[];
}

/** The most ids one approve, run, retry or discard call takes (the API refuses more: `MAX_SET`). */
export const SET_MAX = 200;

/** What can run right now: provider names (`generation_providers` of `GET /v1/settings`) and
 * `provider:kind` for a kind the instance serves (`ai_backend.instance_kinds`, ADR-053); null
 * while unknown, which leaves nobody out. */
export type Ready = ReadonlySet<string> | null;

/** The `Ready` set from `GET /v1/settings`, or null when it does not say. */
export function readyFrom(settings: {
  generation_providers?: string[];
  ai_backend?: { instance_kinds?: Record<string, string[]> };
}): Ready {
  if (!settings.generation_providers) return null;
  const ready = new Set(settings.generation_providers);
  for (const [provider, kinds] of Object.entries(settings.ai_backend?.instance_kinds ?? {})) {
    for (const kind of kinds) ready.add(`${provider}:${kind}`);
  }
  return ready;
}

/** Waiting to run (or to be approved and run) and of a kind the app runs. */
function open(row: SpendRow): boolean {
  if (row.project_slug === null || row.external) return false;
  if (!RUNNABLE_KINDS.includes(row.kind)) return false;
  // queued or generating already: the worker has it, asking again would change nothing
  if (row.status === 'approved') return !isActive(row);
  return row.status === 'budgeted' && row.estimated_cost !== null;
}

/** An open row whose provider cannot run now (no key, or switched off, and the instance does
 * not serve its kind). */
export function lacksProvider(row: SpendRow, ready: Ready): boolean {
  if (ready === null || !open(row)) return false;
  return !ready.has(row.provider) && !ready.has(`${row.provider}:${row.kind}`);
}

/**
 * A row can go in a set when it belongs to a project, is of a kind the app runs, and has not run
 * yet: budgeted with an estimate (the API refuses one without), or already approved. Its cost is
 * in USD (the confirmation adds and shows dollars), and its provider can run now.
 */
export function isBulkable(row: SpendRow, ready: Ready = null): boolean {
  return open(row) && row.cost_unit === 'USD' && !lacksProvider(row, ready);
}

/**
 * The row's own button is «Aprobar y generar»: the same one yes and the same queue as the bar.
 * A plain «Aprobar» is left only where the queue cannot run the row now: its provider has no key
 * (approve now, add the key later), a kind or row the queue does not run, or a member who may
 * only ask for approval (`canSpend === false`). With the AI network off the same button says
 * «Aprobar» and only approves, as the bar does.
 */
export function approvesAndRuns(
  row: SpendRow,
  ready: Ready,
  canSpend: boolean | null | undefined,
): boolean {
  return row.status === 'budgeted' && canSpend !== false && isBulkable(row, ready);
}

export interface KindLine {
  kind: string;
  count: number;
  cost: number;
}

export interface BulkPlan {
  /** Every row of the set, in screen order. */
  rows: SpendRow[];
  /** Waiting for the yes: what one confirmation approves. */
  toApprove: SpendRow[];
  /** Already approved (a stopped run, or approved with the network off): only generated. */
  alreadyApproved: SpendRow[];
  /** What the approval adds to the month (only the budgeted ones). */
  approveCost: number;
  /** What generating all of it costs (approved + budgeted). */
  totalCost: number;
  /** One line per kind, for the confirmation list. */
  byKind: KindLine[];
  /** The cost units involved; more than one means the totals are not one sum. */
  units: string[];
  /** Open rows left out because their provider cannot run now, per provider. */
  blocked: { provider: string; count: number }[];
}

const round = (n: number) => Math.round(n * 10_000) / 10_000 + 0;

/** What a confirmation over `rows` does. Rows that cannot go in a set are left out. */
export function bulkPlan(rows: readonly SpendRow[], ready: Ready = null): BulkPlan {
  const set = rows.filter((r) => isBulkable(r, ready));
  const blocked = new Map<string, number>();
  for (const row of rows) {
    if (lacksProvider(row, ready)) blocked.set(row.provider, (blocked.get(row.provider) ?? 0) + 1);
  }
  const toApprove = set.filter((r) => r.status === 'budgeted');
  const alreadyApproved = set.filter((r) => r.status === 'approved');
  const lines = new Map<string, KindLine>();
  for (const row of set) {
    const line = lines.get(row.kind) ?? { kind: row.kind, count: 0, cost: 0 };
    line.count += 1;
    line.cost = round(line.cost + (row.estimated_cost ?? 0));
    lines.set(row.kind, line);
  }
  const sum = (list: SpendRow[]) => round(list.reduce((t, r) => t + (r.estimated_cost ?? 0), 0));
  return {
    rows: set,
    toApprove,
    alreadyApproved,
    approveCost: sum(toApprove),
    totalCost: sum(set),
    byKind: RUNNABLE_KINDS.flatMap((k) => (lines.has(k) ? [lines.get(k) as KindLine] : [])),
    units: [...new Set(set.map((r) => r.cost_unit))],
    blocked: [...blocked].map(([provider, count]) => ({ provider, count })),
  };
}

/** The ids of `rows` per project slug, in screen order: one call per project. */
export function idsByProject(rows: readonly SpendRow[]): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const row of rows) {
    if (row.project_slug === null) continue;
    const ids = out.get(row.project_slug) ?? [];
    ids.push(row.id);
    out.set(row.project_slug, ids);
  }
  return out;
}

/** Splits `items` into lists of at most `size`. */
export function chunks<T>(items: readonly T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += Math.max(1, size)) out.push(items.slice(i, i + size));
  return out;
}

/** Adds or removes one id from the selection. */
export function toggle(selected: ReadonlySet<string>, id: string): Set<string> {
  const next = new Set(selected);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  return next;
}

/** Keeps only ids still on screen and still bulkable (after a reload some have run). */
export function pruneSelection(
  selected: ReadonlySet<string>,
  rows: readonly SpendRow[],
  ready: Ready = null,
) {
  const open = new Set(rows.filter((r) => isBulkable(r, ready)).map((r) => r.id));
  return new Set([...selected].filter((id) => open.has(id)));
}

/** Brand names as people know them; anything else shows as the API names it. */
const PROVIDER_NAMES: Record<string, string> = {
  gemini: 'Gemini',
  elevenlabs: 'ElevenLabs',
  anthropic: 'Claude',
};

export function providerName(provider: string): string {
  return PROVIDER_NAMES[provider] ?? provider;
}

/** What went wrong, read from the reason the API stored or answered (no new column: the
 * provider error carries its HTTP status in the text). */
export type Failure =
  | { kind: 'noKey' }
  | { kind: 'switchedOff' }
  | { kind: 'rateLimited' }
  | { kind: 'providerDown'; status: number }
  | { kind: 'refused'; status: number }
  | { kind: 'interrupted' }
  | { kind: 'noImage' }
  | { kind: 'unreachable' }
  | { kind: 'other'; text: string };

export function classifyFailure(input: string): Failure {
  // a run the worker stopped because a sibling hit a refusal keeps that refusal after the prefix
  const raw = input.replace(/^stopped: /, '');
  if (/^interrupted\b/i.test(raw)) return { kind: 'interrupted' };
  if (/no key stored/i.test(raw)) return { kind: 'noKey' };
  if (/switched off/i.test(raw)) return { kind: 'switchedOff' };
  const status = Number(/\bHTTP (\d{3})\b/.exec(raw)?.[1] ?? Number.NaN);
  if (status === 429 || /resource exhausted|rate limit/i.test(raw)) return { kind: 'rateLimited' };
  if (status >= 500) return { kind: 'providerDown', status };
  if (status === 401 || status === 403) return { kind: 'refused', status };
  if (/returned no image/i.test(raw)) return { kind: 'noImage' };
  if (/unreachable|timed out|timeout/i.test(raw)) return { kind: 'unreachable' };
  // the exception's class name says nothing to a person
  return { kind: 'other', text: raw.replace(/^[A-Za-z]+Error: /, '') };
}
