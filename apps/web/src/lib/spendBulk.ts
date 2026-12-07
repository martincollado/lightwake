// SPDX-License-Identifier: AGPL-3.0-or-later
// E18 · «Aprobar y generar todo». Pure logic of the spend page's grouped actions: which rows can
// go in a set, what one confirmation approves, runs and discards, the totals by kind, and the
// calls per project. No React and no fetching here, so it is tested on its own.
import type { BudgetedGeneration } from './frames.ts';
import type { SpendRow } from './types.ts';

/** What the set routes return: the ids the call acted on, and every member as it is now. */
export interface SetOut {
  approved?: string[];
  discarded?: string[];
  items: BudgetedGeneration[];
}

export interface SetRunOut {
  ran: { id: string; status: string; asset_id: string | null; error: string | null }[];
  items: BudgetedGeneration[];
}

/** The kinds the app runs itself (a gear sheet has its own runner and never goes in a set). */
export const RUNNABLE_KINDS: readonly string[] = ['image', 'voice', 'music', 'sfx'];

/** How many generations each run call carries: a short request, and progress between calls. */
export const RUN_CHUNK = 3;

/** The API's ceiling on ids per call (mirrors MAX_SET). */
export const MAX_SET = 200;

/**
 * A row can go in a set when it belongs to a project, is of a kind the app runs, and has not run
 * yet: budgeted with an estimate (the API refuses one without), or already approved.
 */
export function isBulkable(row: SpendRow): boolean {
  if (row.project_slug === null || row.external) return false;
  if (!RUNNABLE_KINDS.includes(row.kind)) return false;
  if (row.status === 'approved') return true;
  return row.status === 'budgeted' && row.estimated_cost !== null;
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
}

const round = (n: number) => Math.round(n * 10_000) / 10_000 + 0;

/** What a confirmation over `rows` does. Rows that cannot go in a set are left out. */
export function bulkPlan(rows: readonly SpendRow[]): BulkPlan {
  const set = rows.filter(isBulkable);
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
export function pruneSelection(selected: ReadonlySet<string>, rows: readonly SpendRow[]) {
  const open = new Set(rows.filter(isBulkable).map((r) => r.id));
  return new Set([...selected].filter((id) => open.has(id)));
}
