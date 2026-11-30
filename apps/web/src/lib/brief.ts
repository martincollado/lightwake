// SPDX-License-Identifier: AGPL-3.0-or-later
// The project brief (E81): the API's shape and the pure helpers the page needs. The brief is what
// the client asked for, in fields; empty means «por escribir», never a made-up value. The assistant
// only PROPOSES values for those fields: nothing is written until the person accepts a block.
import type { FormatLocale } from './format.ts';

export type Orientation = 'landscape' | 'portrait' | 'square';

export interface BriefDeliverable {
  name: string;
  format: string;
  duration_s: number | null;
  orientation: Orientation | null;
}

export interface BriefConstraints {
  max_duration_s: number | null;
  formats: string[];
  mandatory: string[];
}

export interface Brief {
  id: string | null;
  exists: boolean;
  project_id: string;
  client: string | null;
  self_initiated: boolean;
  product: string;
  piece_type: string;
  due_date: string | null;
  launch_date: string | null;
  budget_amount: number | null;
  budget_currency: string | null;
  objective: string;
  key_points: string[];
  audience: string;
  tone: string;
  reference_ids: string[];
  constraints: BriefConstraints;
  deliverables: BriefDeliverable[];
  raw_text: string | null;
  raw_text_at: string | null;
  updated_at: string | null;
  updated_by: string | null;
  updated_by_name: string | null;
  written: string[];
  total_fields: number;
}

/** What `PATCH /brief` takes: only the fields sent change. */
export type BriefPatch = Partial<
  Pick<
    Brief,
    | 'client'
    | 'self_initiated'
    | 'product'
    | 'piece_type'
    | 'due_date'
    | 'launch_date'
    | 'budget_amount'
    | 'budget_currency'
    | 'objective'
    | 'key_points'
    | 'audience'
    | 'tone'
    | 'reference_ids'
    | 'constraints'
    | 'deliverables'
    | 'raw_text'
  >
> & { expected_updated_at?: string | null };

/** The assistant's proposal: only the fields the pasted text states. */
export type BriefFields = Partial<{
  client: string;
  self_initiated: boolean;
  product: string;
  piece_type: string;
  due_date: string;
  launch_date: string;
  budget_amount: number;
  budget_currency: string;
  objective: string;
  key_points: string[];
  audience: string;
  tone: string;
  constraints: Partial<BriefConstraints>;
  deliverables: Partial<BriefDeliverable>[];
}>;

export interface OrganizeResult {
  fields: BriefFields;
  model: string;
  offline: boolean;
  cost: number | null;
  unit: string;
  generated_at: string;
  /** What the gateway hid in the text, as kinds (never values): `email`, `phone`, `dni`, `iban`... */
  redacted?: string[];
}

export interface OrganizeEstimate {
  paid: boolean;
  free: boolean;
  estimated_cost: number | null;
  unit: string;
  model: string;
}

/** The eleven blocks of the page, in reading order; «N of 11 fields written» counts them. */
export const BLOCKS = [
  'client',
  'product',
  'piece_type',
  'due',
  'budget',
  'objective',
  'key_points',
  'audience',
  'tone',
  'constraints',
  'deliverables',
] as const;
export type Block = (typeof BLOCKS)[number];

/** The server's names for those blocks in `written` (the date and budget blocks have their own). */
const WRITTEN_NAME: Record<Block, string> = {
  client: 'client',
  product: 'product',
  piece_type: 'piece_type',
  due: 'due_date',
  budget: 'budget',
  objective: 'objective',
  key_points: 'key_points',
  audience: 'audience',
  tone: 'tone',
  constraints: 'constraints',
  deliverables: 'deliverables',
};

export const isWritten = (brief: Brief, block: Block): boolean =>
  brief.written.includes(WRITTEN_NAME[block]);

/** The proposal keys that belong to each block (a block is accepted or discarded as one). */
export const PROPOSAL_KEYS: Record<Block, (keyof BriefFields)[]> = {
  client: ['client', 'self_initiated'],
  product: ['product'],
  piece_type: ['piece_type'],
  due: ['due_date', 'launch_date'],
  budget: ['budget_amount', 'budget_currency'],
  objective: ['objective'],
  key_points: ['key_points'],
  audience: ['audience'],
  tone: ['tone'],
  constraints: ['constraints'],
  deliverables: ['deliverables'],
};

/** The blocks the assistant has something to propose for, in page order. */
export function proposedBlocks(fields: BriefFields): Block[] {
  return BLOCKS.filter((b) => PROPOSAL_KEYS[b].some((k) => fields[k] !== undefined));
}

/** The body of the PATCH that accepts one block: the proposed keys, with the constraints merged
 * into what is already written (a proposal that only names a duration must not wipe the formats). */
export function patchFor(block: Block, fields: BriefFields, brief: Brief): BriefPatch {
  const patch: Record<string, unknown> = {};
  for (const key of PROPOSAL_KEYS[block]) {
    const value = fields[key];
    if (value === undefined) continue;
    if (key === 'constraints') {
      patch.constraints = { ...brief.constraints, ...(value as Partial<BriefConstraints>) };
    } else if (key === 'deliverables') {
      patch.deliverables = (value as Partial<BriefDeliverable>[]).map((d) => ({
        name: d.name ?? '',
        format: d.format ?? '',
        duration_s: d.duration_s ?? null,
        orientation: d.orientation ?? null,
      }));
    } else {
      patch[key] = value;
    }
  }
  // a budget needs its currency: keep the one already written when the text names only an amount
  if (block === 'budget' && patch.budget_amount !== undefined && !patch.budget_currency) {
    patch.budget_currency = brief.budget_currency ?? 'EUR';
  }
  return patch as BriefPatch;
}

/** One line per deliverable, e.g. «Pieza principal · MP4 · 60 s». The orientation is a word. */
export function deliverableLine(
  d: BriefDeliverable | Partial<BriefDeliverable>,
  orientations: Record<string, string>,
): string {
  return [
    d.name,
    d.format,
    d.duration_s ? `${d.duration_s} s` : '',
    d.orientation ? orientations[d.orientation] : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

/** «0,03 $»: the price of an assistant call. The ledger is in dollars (cost_unit USD). */
export function formatCost(locale: FormatLocale, amount: number, unit = 'USD'): string {
  return new Intl.NumberFormat(locale, {
    style: 'currency',
    currency: unit,
    currencyDisplay: 'narrowSymbol',
    minimumFractionDigits: 2,
    maximumFractionDigits: amount < 0.01 ? 4 : 2,
  }).format(amount);
}

/** The text of a list field as one item per non-empty line (and back). */
export const toLines = (text: string): string[] =>
  text
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
export const fromLines = (items: string[]): string => items.join('\n');

/** The proposal as the browser keeps it between reloads (sessionStorage, per project). */
export interface StoredProposal {
  fields: BriefFields;
  /** blocks already decided in this proposal */
  decided: Partial<Record<Block, 'accepted' | 'discarded'>>;
  generatedAt: string;
  cost: number | null;
  offline: boolean;
  /** Kinds of data the gateway hid: they were not copied into any field. */
  redacted?: string[];
}

export const proposalKey = (slug: string): string => `lightwake-brief-proposal:${slug}`;

export function readStoredProposal(raw: string | null): StoredProposal | null {
  if (!raw) return null;
  try {
    const v = JSON.parse(raw) as StoredProposal;
    return v && typeof v === 'object' && v.fields && typeof v.fields === 'object' ? v : null;
  } catch {
    return null;
  }
}
