// SPDX-License-Identifier: AGPL-3.0-or-later
// E24 · Frame batches. Pure logic of the batch dialog and of the spend page's grouping: what the
// two explicit buttons mean at each point, what is left to approve, how a batch is summed up.
// No React and no fetching here, so it is tested on its own.
import type { BudgetedGeneration } from './frames.ts';
import type { QueuedOut } from './spendRun.ts';
import type { SpendRow } from './types.ts';

/** What the batch routes return: the members in order plus the sums the dialog shows. */
export interface BatchOut {
  batch_id: string;
  count: number;
  provider: string;
  model: string | null;
  unit: string;
  per_image: number | null;
  estimated_total: number;
  references: string[];
  counts: Partial<Record<SpendRow['status'], number>>;
  items: BudgetedGeneration[];
}

/** What `…/batch/{id}/run` answers (202): queued, nothing generated yet; poll the batch. */
export interface BatchQueuedOut extends QueuedOut {
  batch: BatchOut;
}

/** What the image model accepts next to the prompt (mirrors the API). */
export const MAX_STYLE_REFERENCES = 3;

/** Adds or removes a reference, never beyond the limit. */
export function toggleReference(
  selected: readonly string[],
  id: string,
  max = MAX_STYLE_REFERENCES,
): string[] {
  if (selected.includes(id)) return selected.filter((s) => s !== id);
  return selected.length >= max ? [...selected] : [...selected, id];
}

const sum = (items: readonly BudgetedGeneration[]) =>
  items.reduce((total, item) => total + (item.estimated_cost ?? 0), 0);

export interface BatchStep {
  /** Images that still wait for the yes. */
  budgeted: BudgetedGeneration[];
  /** Approved but not generated yet (the network was off, or a run stopped). */
  approved: BudgetedGeneration[];
  completed: number;
  /** The «try with 1» test is offered only while nothing has been approved or generated. */
  trialAvailable: boolean;
  /** Cost of approving the first image alone. */
  trialCost: number | null;
  /** Cost of the yes the main button gives (what is still budgeted). */
  approveCost: number;
  /** How many images the main button generates: all of them, or what is left after a test. */
  generateCount: number;
  /** «Generar las N» (nothing done yet) or «las N restantes» (a test already ran). */
  remainingLabel: boolean;
}

/** What each button does from the batch's current state. */
export function batchStep(batch: BatchOut): BatchStep {
  const budgeted = batch.items.filter((i) => i.status === 'budgeted');
  const approved = batch.items.filter((i) => i.status === 'approved');
  const completed = batch.items.filter((i) => i.status === 'completed').length;
  const first = batch.items[0];
  const trialAvailable =
    first?.status === 'budgeted' && budgeted.length === batch.items.length && batch.count > 1;
  return {
    budgeted,
    approved,
    completed,
    trialAvailable,
    trialCost: trialAvailable ? (first?.estimated_cost ?? null) : null,
    approveCost: sum(budgeted),
    generateCount: budgeted.length + approved.length,
    remainingLabel: completed > 0 || approved.length > 0,
  };
}

/**
 * What a cancel discards: images still budgeted, and approved ones that never went to the queue
 * (approved with the network off). One the queue had (a run a refused key stopped) stays
 * approved, to generate or retry from Gasto.
 */
export const openImageIds = (batch: BatchOut): string[] =>
  batch.items
    .filter((i) => i.status === 'budgeted' || (i.status === 'approved' && !i.run))
    .map((i) => i.id);

/** A batch as one spend-page row: the group header numbers. */
export interface BatchSummary {
  batchId: string;
  size: number;
  rows: SpendRow[];
  estimated: number;
  actual: number;
  counts: Partial<Record<SpendRow['status'], number>>;
}

export type SpendEntry = { kind: 'row'; row: SpendRow } | ({ kind: 'batch' } & BatchSummary);

const batchIdOf = (row: SpendRow): string | null => {
  const id = row.target.batch_id;
  return typeof id === 'string' && id !== '' ? id : null;
};

const indexOf = (row: SpendRow) => {
  const n = row.target.batch_index;
  return typeof n === 'number' ? n : 0;
};

/**
 * Groups the rows of the same batch under one entry, placed where its first row appeared, with
 * its images in shot order. Discarded images are listed but cost nothing in the totals.
 */
export function groupByBatch(rows: readonly SpendRow[]): SpendEntry[] {
  const entries: SpendEntry[] = [];
  const open = new Map<string, Extract<SpendEntry, { kind: 'batch' }>>();
  for (const row of rows) {
    const id = batchIdOf(row);
    if (id === null) {
      entries.push({ kind: 'row', row });
      continue;
    }
    let group = open.get(id);
    if (!group) {
      group = {
        kind: 'batch',
        batchId: id,
        size: 0,
        rows: [],
        estimated: 0,
        actual: 0,
        counts: {},
      };
      open.set(id, group);
      entries.push(group);
    }
    group.rows.push(row);
  }
  for (const group of open.values()) {
    group.rows.sort((a, b) => indexOf(a) - indexOf(b));
    const declared = Number(group.rows[0]?.target.batch_size);
    group.size = Number.isFinite(declared) && declared > 0 ? declared : group.rows.length;
    for (const row of group.rows) {
      group.counts[row.status] = (group.counts[row.status] ?? 0) + 1;
      if (row.status === 'discarded') continue;
      group.estimated += row.estimated_cost ?? 0;
      group.actual += row.actual_cost ?? 0;
    }
  }
  return entries;
}
