// SPDX-License-Identifier: AGPL-3.0-or-later
// E18 · The generations list: status tabs with their counts, kind and batch filters, and the
// rows grouped by batch (with progress, what each batch re-does and what is left to retry).
// Pure logic, no React, so it is tested on its own.

import { isActive } from './spendRun.ts';
import type { SpendRow } from './types.ts';

/** The tabs. `all` shows everything; the others are a reading of the row's status. */
export type Tab = 'all' | 'pending' | 'running' | 'done' | 'failed';
export const TABS: readonly Tab[] = ['all', 'pending', 'running', 'done', 'failed'];

/** The kinds a person filters by (anything else, such as a spec-sheet search, is `other`). */
export type KindKey = 'image' | 'voice' | 'music' | 'sfx' | 'other';
export const KINDS: readonly KindKey[] = ['image', 'voice', 'music', 'sfx'];

export const kindOf = (row: Pick<SpendRow, 'kind'>): KindKey =>
  (KINDS as readonly string[]).includes(row.kind) ? (row.kind as KindKey) : 'other';

/**
 * The one place that says which tab a status belongs to. Budgeted and approved wait for a yes or
 * a run; running is in progress; a discarded row only shows under «Todas».
 */
export function tabOf(row: Pick<SpendRow, 'status' | 'run'>): Exclude<Tab, 'all'> | null {
  switch (row.status) {
    case 'budgeted':
      return 'pending';
    case 'approved':
      return isActive(row) ? 'running' : 'pending'; // waiting in the queue is under way
    case 'running':
      return 'running';
    case 'completed':
      return 'done';
    case 'failed':
      return 'failed';
    default:
      return null;
  }
}

export interface Filters {
  tab: Tab;
  /** The kinds switched off (empty = every kind shows). */
  hiddenKinds: ReadonlySet<KindKey>;
  /** A batch id, or null for every batch and loose row. */
  batch: string | null;
}

export const NO_FILTERS: Filters = { tab: 'all', hiddenKinds: new Set(), batch: null };

export const batchIdOf = (row: SpendRow): string | null => {
  const id = row.target.batch_id;
  return typeof id === 'string' && id !== '' ? id : null;
};

/** The rows of the kinds and batch chosen, before the tab (what the tab counts are made of). */
function scoped(rows: readonly SpendRow[], f: Filters): SpendRow[] {
  return rows.filter(
    (r) => !f.hiddenKinds.has(kindOf(r)) && (f.batch === null || batchIdOf(r) === f.batch),
  );
}

/** How many rows each tab would show with the other filters as they are. */
export function tabCounts(rows: readonly SpendRow[], f: Filters): Record<Tab, number> {
  const out: Record<Tab, number> = { all: 0, pending: 0, running: 0, done: 0, failed: 0 };
  for (const r of scoped(rows, f)) {
    out.all += 1;
    const tab = tabOf(r);
    if (tab) out[tab] += 1;
  }
  return out;
}

/** How many rows of each kind the month has (the chips' numbers). */
export function kindCounts(rows: readonly SpendRow[]): Record<KindKey, number> {
  const out: Record<KindKey, number> = { image: 0, voice: 0, music: 0, sfx: 0, other: 0 };
  for (const r of rows) out[kindOf(r)] += 1;
  return out;
}

/**
 * The ids the filters show. `keep` are ids that were on screen before a reload: a row whose
 * status changed stays where it was until the filters change, so nothing moves under the mouse.
 */
export function visibleIds(
  rows: readonly SpendRow[],
  f: Filters,
  keep: ReadonlySet<string> = new Set(),
): Set<string> {
  return new Set(
    scoped(rows, f)
      .filter((r) => f.tab === 'all' || tabOf(r) === f.tab || keep.has(r.id))
      .map((r) => r.id),
  );
}

/** A group of the list: one batch, or the loose rows of one family (images, sound, other). */
export interface Group {
  key: string;
  type: 'batch' | 'loose';
  /** For a batch: its id. For loose rows: the family. */
  batchId: string | null;
  family: 'image' | 'audio' | 'other' | null;
  /** Every row of the group, in the list's order (the batch's own order for a batch). */
  rows: SpendRow[];
  /** The batch's declared size (a discarded or missing member still counts), else the rows. */
  size: number;
  counts: Partial<Record<SpendRow['status'], number>>;
  estimated: number;
  actual: number;
  /** The newest creation time of the group: groups are ordered by it, newest first. */
  createdAt: string;
  /** The earlier batches (or loose failures) this group re-does, newest first. */
  redoes: { batchId: string | null; createdAt: string | null }[];
  /** Failed rows of the group already re-done by a later generation. */
  redone: number;
  /** Failed rows of the group not re-done yet that «Reintentar» can budget again. */
  retryable: SpendRow[];
}

const familyOf = (row: SpendRow): 'image' | 'audio' | 'other' => {
  const kind = kindOf(row);
  if (kind === 'image') return 'image';
  if (kind === 'other') return 'other';
  return 'audio';
};

const indexOf = (row: SpendRow) => {
  const n = row.target.batch_index;
  return typeof n === 'number' ? n : 0;
};

/** The failures some later row re-does (by the failed row's id). */
export function redoneIds(rows: readonly SpendRow[]): Set<string> {
  return new Set(rows.map((r) => r.redo_of?.id).filter((id): id is string => Boolean(id)));
}

/** Whether «Reintentar» can budget this failed row again (an image of a shot, in a project). */
export const canRetry = (row: SpendRow, redone: ReadonlySet<string>) =>
  row.status === 'failed' &&
  !redone.has(row.id) &&
  row.retry != null &&
  row.project_slug !== null &&
  typeof row.target.shot === 'string';

/**
 * Groups the month's rows: one group per batch, and per project the loose rows of each family.
 * Groups are made from every row (a batch's progress is the truth, whatever the filters), so a
 * group's place never depends on a status: groups go newest-created first, and a batch keeps
 * its own order inside.
 */
export function groupRows(rows: readonly SpendRow[]): Group[] {
  const redone = redoneIds(rows);
  const groups = new Map<string, Group>();
  for (const row of rows) {
    const batch = batchIdOf(row);
    const family = familyOf(row);
    const key = batch ? `batch:${batch}` : `loose:${row.project_id ?? '-'}:${family}`;
    let g = groups.get(key);
    if (!g) {
      g = {
        key,
        type: batch ? 'batch' : 'loose',
        batchId: batch,
        family: batch ? null : family,
        rows: [],
        size: 0,
        counts: {},
        estimated: 0,
        actual: 0,
        createdAt: '',
        redoes: [],
        redone: 0,
        retryable: [],
      };
      groups.set(key, g);
    }
    g.rows.push(row);
  }
  for (const g of groups.values()) {
    if (g.type === 'batch') g.rows.sort((a, b) => indexOf(a) - indexOf(b));
    const declared = Number(g.rows[0]?.target.batch_size);
    g.size =
      g.type === 'batch' && Number.isFinite(declared) && declared >= g.rows.length
        ? declared
        : g.rows.length;
    const redoes = new Map<string, { batchId: string | null; createdAt: string | null }>();
    for (const row of g.rows) {
      g.counts[row.status] = (g.counts[row.status] ?? 0) + 1;
      if (row.created_at && row.created_at > g.createdAt) g.createdAt = row.created_at;
      if (row.status !== 'discarded') {
        g.estimated += row.estimated_cost ?? 0;
        g.actual += row.actual_cost ?? 0;
      }
      if (row.status === 'failed' && redone.has(row.id)) g.redone += 1;
      if (canRetry(row, redone)) g.retryable.push(row);
      const prev = row.redo_of;
      if (prev) {
        const k = prev.batch_id ?? `row:${prev.id}`;
        if (!redoes.has(k)) redoes.set(k, { batchId: prev.batch_id, createdAt: prev.created_at });
      }
    }
    g.redoes = [...redoes.values()].sort((a, b) =>
      (b.createdAt ?? '').localeCompare(a.createdAt ?? ''),
    );
  }
  return [...groups.values()].sort(
    (a, b) => b.createdAt.localeCompare(a.createdAt) || a.key.localeCompare(b.key),
  );
}

/** The batch a later group points at, found among the month's groups (for its size and date). */
export function batchById(groups: readonly Group[], id: string | null): Group | null {
  return id ? (groups.find((g) => g.batchId === id) ?? null) : null;
}

/** The later batches that re-do failures of this one, newest first. */
export function redoneBy(groups: readonly Group[], batchId: string | null): Group[] {
  if (!batchId) return [];
  return groups.filter((g) => g.redoes.some((r) => r.batchId === batchId));
}

/** The segments of a group's bar, in a fixed order, each with how many rows it covers. */
export const SEGMENTS = ['completed', 'failed', 'running', 'approved', 'budgeted'] as const;
export function segments(g: Group): { status: (typeof SEGMENTS)[number]; n: number }[] {
  return SEGMENTS.map((status) => ({ status, n: g.counts[status] ?? 0 })).filter((s) => s.n > 0);
}

/** What «Reintentar» budgets: per project, the shots and how they were made (provider, ratio,
 * references), one batch call each. Rows made differently go in separate calls. */
export interface RetryPlan {
  project: string;
  provider: string;
  aspect_ratio: string;
  reference_asset_ids: string[];
  shots: string[];
  cost: number;
}

export function retryPlans(rows: readonly SpendRow[]): RetryPlan[] {
  const plans = new Map<string, RetryPlan>();
  for (const row of rows) {
    if (!row.retry || !row.project_slug || typeof row.target.shot !== 'string') continue;
    const refs = [...row.retry.reference_asset_ids].sort();
    const key = [row.project_slug, row.provider, row.retry.aspect_ratio, refs.join(',')].join('|');
    let plan = plans.get(key);
    if (!plan) {
      plan = {
        project: row.project_slug,
        provider: row.provider,
        aspect_ratio: row.retry.aspect_ratio,
        reference_asset_ids: refs,
        shots: [],
        cost: 0,
      };
      plans.set(key, plan);
    }
    if (!plan.shots.includes(row.target.shot)) {
      plan.shots.push(row.target.shot);
      plan.cost += row.estimated_cost ?? 0;
    }
  }
  return [...plans.values()];
}

/** The estimated cost of retrying these rows (what the button says before anything happens). */
export const retryCost = (rows: readonly SpendRow[]) =>
  retryPlans(rows).reduce((total, p) => total + p.cost, 0);
