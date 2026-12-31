// SPDX-License-Identifier: AGPL-3.0-or-later
// What the text in a block of the brief means as a PATCH, when the block saves itself. A number that
// cannot be read is an error, never an empty field: clearing is only what an emptied box says.
import {
  type Block,
  type Brief,
  type BriefDeliverable,
  type BriefPatch,
  fromLines,
  type Orientation,
  toLines,
} from './brief.ts';

export interface DeliverableDraft {
  key: number;
  name: string;
  format: string;
  duration: string;
  orientation: Orientation | null;
}

export interface BriefDraft {
  text: string;
  dueDate: string;
  launchDate: string;
  amount: string;
  currency: string;
  maxDuration: string;
  formats: string;
  mandatory: string;
  refs: string[];
  rows: DeliverableDraft[];
}

/** The limits of the server (`BriefIn`). */
const MAX_DURATION_S = 86400;
const MAX_AMOUNT = 1e10;

/** null for an emptied box; undefined for text that is not a number the server takes. */
export function readNumber(text: string, max: number): number | null | undefined {
  if (text.trim() === '') return null;
  const n = Number(text.trim().replace(',', '.'));
  return Number.isFinite(n) && n >= 0 && n <= max ? n : undefined;
}

const textOf = (block: Block, brief: Brief): string => {
  switch (block) {
    case 'client':
      return brief.client ?? '';
    case 'product':
    case 'piece_type':
    case 'objective':
    case 'audience':
    case 'tone':
      return brief[block];
    case 'key_points':
      return fromLines(brief.key_points);
    default:
      return '';
  }
};

export const briefDraft = (block: Block, brief: Brief): BriefDraft => ({
  text: textOf(block, brief),
  dueDate: brief.due_date ?? '',
  launchDate: brief.launch_date ?? '',
  amount: brief.budget_amount?.toString() ?? '',
  currency: brief.budget_currency ?? 'EUR',
  maxDuration: brief.constraints.max_duration_s?.toString() ?? '',
  formats: brief.constraints.formats.join(', '),
  mandatory: fromLines(brief.constraints.mandatory),
  refs: brief.reference_ids,
  rows: brief.deliverables.map((d, key) => ({
    key,
    name: d.name,
    format: d.format,
    duration: d.duration_s?.toString() ?? '',
    orientation: d.orientation,
  })),
});

export type BriefMade = { ok: true; patch: BriefPatch } | { ok: false; field: keyof BriefDraft };

/** The whole of what the block owns, as the server would store it. */
export function blockPatch(block: Block, draft: BriefDraft): BriefMade {
  const ok = (patch: BriefPatch): BriefMade => ({ ok: true, patch });
  switch (block) {
    case 'client':
      return ok({ client: draft.text.trim() || null, self_initiated: false });
    case 'product':
      return ok({ product: draft.text });
    case 'piece_type':
      return ok({ piece_type: draft.text });
    case 'objective':
      return ok({ objective: draft.text });
    case 'audience':
      return ok({ audience: draft.text });
    case 'tone':
      return ok({ tone: draft.text, reference_ids: draft.refs });
    case 'key_points':
      return ok({ key_points: toLines(draft.text) });
    case 'due':
      return ok({ due_date: draft.dueDate || null, launch_date: draft.launchDate || null });
    case 'budget': {
      const amount = readNumber(draft.amount, MAX_AMOUNT - 0.01);
      if (amount === undefined) return { ok: false, field: 'amount' };
      return ok(
        amount === null
          ? { budget_amount: null, budget_currency: null }
          : { budget_amount: amount, budget_currency: draft.currency },
      );
    }
    case 'constraints': {
      const max = readNumber(draft.maxDuration, MAX_DURATION_S);
      if (max === undefined) return { ok: false, field: 'maxDuration' };
      return ok({
        constraints: {
          max_duration_s: max,
          formats: draft.formats
            .split(',')
            .map((f) => f.trim())
            .filter(Boolean),
          mandatory: toLines(draft.mandatory),
        },
      });
    }
    case 'deliverables': {
      const rows: BriefDeliverable[] = [];
      for (const r of draft.rows) {
        const duration_s = readNumber(r.duration, MAX_DURATION_S);
        if (duration_s === undefined) return { ok: false, field: 'rows' };
        // a row with nothing written in it yet is not a deliverable
        if (r.name || r.format || duration_s) {
          rows.push({
            name: r.name,
            format: r.format,
            duration_s,
            orientation: r.orientation,
          });
        }
      }
      return ok({ deliverables: rows });
    }
  }
}

/**
 * What changing `field` means against the stored brief. Only the field that holds the unreadable
 * number is blamed: the others keep what they say and travel once it is fixed.
 */
export function briefFieldPatch(
  block: Block,
  field: keyof BriefDraft,
  draft: BriefDraft,
  row: Brief,
): { ok: true; patch: BriefPatch } | { ok: false } {
  const next = blockPatch(block, draft);
  if (!next.ok) return next.field === field ? { ok: false } : { ok: true, patch: {} };
  const stored = blockPatch(block, briefDraft(block, row));
  const same = stored.ok && JSON.stringify(stored.patch) === JSON.stringify(next.patch);
  return { ok: true, patch: same ? {} : next.patch };
}
