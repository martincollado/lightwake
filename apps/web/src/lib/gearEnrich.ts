// SPDX-License-Identifier: AGPL-3.0-or-later
// ADR-031 §6 bis · AI spec-sheet completion: wire types and the pure logic of the flow (budget,
// approve, poll, review). No JSX and no browser globals, so `node --test` loads it. The API decides
// what is official and what is red; this file only mirrors the rules the screen needs to show them
// before the owner presses accept (an edited regulatory field loses its source, exactly as
// `lightwake_domain.services.gear_models.review` does).

import type { FormatLocale } from './format.ts';
import type { CatalogModel, GearCategory } from './gear.ts';
import { fmt } from './i18n/index.ts';
import { formatCost } from './spend.ts';

// ── Wire types ───────────────────────────────────────────────────────────────

export type EnrichReason = 'network_off' | 'no_key' | 'cap_reached';
export type Confidence = 'high' | 'medium' | 'low';
export type ModelStatus = 'proposed' | 'accepted' | 'rejected';

export interface EnrichAvailability {
  available: boolean;
  reason: EnrichReason | null;
  provider: string | null;
  /** Upper-bound cost of one search in `unit`; null when no provider has a key. */
  estimate: number | null;
  unit: string;
  category: string | null;
}

export interface ModelField {
  value: unknown;
  source_url: string | null;
  official: boolean;
  confidence: Confidence;
  edited?: boolean;
  accepted_unofficial?: boolean;
}

export interface GearModelSheet {
  id: string;
  brand: string;
  model: string;
  name: string;
  category: GearCategory;
  status: ModelStatus;
  specs: Record<string, unknown>;
  weight_g: number | null;
  drone_class: string | null;
  fields: Record<string, ModelField>;
  /** `{field: "red"}` for each regulatory field without an official source. */
  flags: Record<string, string>;
  sources: { url: string; title: string }[];
  query: string | null;
  origin: string;
  mode: string;
  searched_at: string | null;
  accepted_at: string | null;
  generation_id: string | null;
  summary: string;
}

export type GenerationStatus =
  | 'budgeted'
  | 'approved'
  | 'running'
  | 'completed'
  | 'failed'
  | 'discarded';

export interface EnrichGeneration {
  id: string;
  provider: string;
  model: string | null;
  kind: string;
  target: Record<string, unknown>;
  status: GenerationStatus;
  estimated_cost: number | null;
  actual_cost: number | null;
  cost_unit: string;
  approved_at: string | null;
  error: string | null;
}

export interface EnrichRequest {
  query: string;
  category?: string;
  mode?: 'specs' | 'firmware';
  model_id?: string;
  force?: boolean;
}

/** 200 with `found` (nothing spent) or 201 with a budgeted generation. */
export interface EnrichResponse {
  found: CatalogModel[];
  generation: EnrichGeneration | null;
  estimate: number | null;
  provider: string | null;
}

export interface EnrichStatusBody {
  generation: EnrichGeneration;
  model_id: string | null;
  model: GearModelSheet | null;
}

export interface ModelReviewBody {
  fields?: Record<string, unknown>;
  accept_unofficial_regulatory?: boolean;
  brand?: string;
  model?: string;
}

// ── Cost ─────────────────────────────────────────────────────────────────────

/**
 * An amount in the cost slot of a button: `~0,12 $` in Spanish, `~$0.12` in English. The estimate
 * is an upper bound, so the tilde stays. No amount gives the template without a cost.
 */
export function costText(locale: FormatLocale, amount: number | null | undefined): string {
  if (amount === null || amount === undefined || !Number.isFinite(amount)) return '';
  return `~${formatCost(locale, amount, '')}`;
}

/** `Buscar la ficha con IA · ~0,12 $`; without a known estimate, the plain label. */
export function buttonWithCost(
  template: string,
  plain: string,
  locale: FormatLocale,
  amount: number | null | undefined,
): string {
  const cost = costText(locale, amount);
  return cost ? fmt(template, { cost }) : plain;
}

// ── Fields ───────────────────────────────────────────────────────────────────

/** Fields that decide the drone regime: without an official source the owner must say yes. */
export const REGULATORY_FIELDS: ReadonlySet<string> = new Set([
  'weight_g',
  'mtom_g',
  'drone_class',
]);

type FieldKind = 'int' | 'float' | 'str' | 'list' | 'enum';
interface FieldSpec {
  kind: FieldKind;
  min: number;
  max: number;
}

/** Mirror of `gear_enrich._FIELD_TYPES`: the API stays the judge, this only gives early feedback. */
export const FIELD_SPECS: Readonly<Record<string, FieldSpec>> = {
  weight_g: { kind: 'int', min: 1, max: 100_000 },
  mtom_g: { kind: 'int', min: 1, max: 100_000 },
  drone_class: { kind: 'enum', min: 0, max: 0 },
  focal_min_mm: { kind: 'int', min: 1, max: 2_000 },
  focal_max_mm: { kind: 'int', min: 1, max: 2_000 },
  aperture_max: { kind: 'float', min: 0.7, max: 64 },
  mount: { kind: 'str', min: 0, max: 40 },
  sensor: { kind: 'str', min: 0, max: 80 },
  codecs: { kind: 'list', min: 0, max: 24 },
  battery_life_min: { kind: 'int', min: 1, max: 2_000 },
  compatible_battery: { kind: 'list', min: 0, max: 24 },
  compatible_with: { kind: 'str', min: 0, max: 80 },
  filter_kind: { kind: 'str', min: 0, max: 40 },
  filter_thread_mm: { kind: 'int', min: 1, max: 300 },
  nd_stops_min: { kind: 'int', min: 0, max: 20 },
  nd_stops_max: { kind: 'int', min: 0, max: 20 },
  diameter_mm: { kind: 'int', min: 1, max: 300 },
  capacity_gb: { kind: 'int', min: 1, max: 100_000 },
  capacity_wh: { kind: 'float', min: 0.1, max: 1_000 },
};

export const DRONE_CLASS_VALUES = ['C0', 'C1', 'C2', 'C3', 'C4', 'C5', 'C6', 'LEGACY'] as const;

/** Display order of the review table: regulatory first, then the rest as the API sent them. */
const FIELD_ORDER = [
  'weight_g',
  'mtom_g',
  'drone_class',
  'focal_min_mm',
  'focal_max_mm',
  'aperture_max',
  'mount',
  'sensor',
  'codecs',
  'filter_kind',
  'nd_stops_min',
  'nd_stops_max',
  'diameter_mm',
  'filter_thread_mm',
  'capacity_gb',
  'capacity_wh',
  'battery_life_min',
  'compatible_battery',
  'compatible_with',
];

/** The text a field value is edited as: a list is comma separated. */
export function fieldText(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (Array.isArray(value)) return value.map((v) => String(v)).join(', ');
  return String(value);
}

/** `dji.com` for `https://www.dji.com/global/mavic-3-pro/specs`; null for anything that is not http(s). */
export function sourceHost(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    return parsed.hostname.replace(/^www\./, '') || null;
  } catch {
    return null;
  }
}

/** Only an http(s) link is rendered as a link (a model's answer is data, never a `javascript:` URL). */
export function safeSourceUrl(url: string | null | undefined): string | null {
  return sourceHost(url) ? (url as string) : null;
}

/** What the owner typed, field by field: only fields they touched are present; `''` drops a field. */
export type Edits = Record<string, string>;

export type RowProblem = 'invalid' | null;

export interface ReviewRow {
  name: string;
  /** The text in the editor: the owner's, or the proposed value. */
  text: string;
  original: string;
  sourceUrl: string | null;
  host: string | null;
  official: boolean;
  confidence: Confidence;
  regulatory: boolean;
  /** Regulatory and not from an official source (or edited, which drops the source). */
  red: boolean;
  /** The text differs from the proposal. */
  changed: boolean;
  /** The field is being dropped (emptied). */
  removed: boolean;
  problem: RowProblem;
}

const normalizeDecimal = (text: string) => text.trim().replace(',', '.');

/** Whether `text` fits the field's type and range; an empty text means «drop the field». */
export function validateText(name: string, text: string): boolean {
  const trimmed = text.trim();
  if (trimmed === '') return true;
  const spec = FIELD_SPECS[name];
  if (!spec) return false;
  switch (spec.kind) {
    case 'int': {
      if (!/^\d+$/.test(trimmed)) return false;
      const n = Number(trimmed);
      return n >= spec.min && n <= spec.max;
    }
    case 'float': {
      const clean = normalizeDecimal(trimmed);
      if (!/^\d+(\.\d+)?$/.test(clean)) return false;
      const n = Number(clean);
      return n >= spec.min && n <= spec.max;
    }
    case 'enum':
      return (DRONE_CLASS_VALUES as readonly string[]).includes(trimmed.toUpperCase());
    case 'list': {
      const items = trimmed.split(',').filter((i) => i.trim() !== '');
      return items.length > 0 && items.length <= spec.max;
    }
    default:
      return trimmed.length <= spec.max;
  }
}

/** The value sent for a text: numbers as numbers, lists as arrays, the class in capitals. */
export function valueFromText(name: string, text: string): unknown {
  const trimmed = text.trim();
  const spec = FIELD_SPECS[name];
  if (trimmed === '') return null;
  switch (spec?.kind) {
    case 'int':
      return Number(trimmed);
    case 'float':
      return Number(normalizeDecimal(trimmed));
    case 'enum':
      return trimmed.toUpperCase();
    case 'list':
      return trimmed
        .split(',')
        .map((i) => i.trim())
        .filter(Boolean);
    default:
      return trimmed;
  }
}

/** Rows for the table, in a stable order; unknown names come last in the order the API gave them. */
export function reviewRows(fields: Record<string, ModelField>, edits: Edits = {}): ReviewRow[] {
  const names = Object.keys(fields);
  const rank = (n: string) => {
    const i = FIELD_ORDER.indexOf(n);
    return i === -1 ? FIELD_ORDER.length : i;
  };
  const ordered = [...names].sort((a, b) => rank(a) - rank(b));
  return ordered.map((name) => {
    const entry = fields[name] as ModelField;
    const original = fieldText(entry.value);
    const text = name in edits ? (edits[name] as string) : original;
    const changed = text.trim() !== original.trim();
    const regulatory = REGULATORY_FIELDS.has(name);
    const removed = changed && text.trim() === '';
    return {
      name,
      text,
      original,
      sourceUrl: entry.source_url,
      host: sourceHost(entry.source_url),
      official: entry.official && !changed,
      confidence: entry.confidence,
      regulatory,
      // A removed field is gone, so it asks for nothing; an edited one has no source any more.
      red: regulatory && !removed && (changed || !entry.official),
      changed,
      removed,
      problem: changed && !validateText(name, text) ? 'invalid' : null,
    };
  });
}

export interface ReviewState {
  rows: ReviewRow[];
  /** Regulatory fields the owner has to accept without an official source. */
  red: string[];
  needsAck: boolean;
  invalid: string[];
  /** How many fields stay in the sheet. */
  remaining: number;
  canAccept: boolean;
}

export function reviewState(input: {
  fields: Record<string, ModelField>;
  edits: Edits;
  brand: string;
  model: string;
  ack: boolean;
}): ReviewState {
  const rows = reviewRows(input.fields, input.edits);
  const red = rows.filter((r) => r.red).map((r) => r.name);
  const invalid = rows.filter((r) => r.problem === 'invalid').map((r) => r.name);
  const remaining = rows.filter((r) => !r.removed).length;
  const needsAck = red.length > 0;
  const canAccept =
    input.brand.trim() !== '' &&
    input.model.trim() !== '' &&
    invalid.length === 0 &&
    remaining > 0 &&
    (!needsAck || input.ack);
  return { rows, red, needsAck, invalid, remaining, canAccept };
}

/** The body of the review call: only changed fields travel (`null` drops one), the yes only when red. */
export function buildReviewBody(input: {
  fields: Record<string, ModelField>;
  edits: Edits;
  brand: string;
  model: string;
  original: { brand: string; model: string };
  ack: boolean;
}): ModelReviewBody {
  const state = reviewState(input);
  const fields: Record<string, unknown> = {};
  for (const row of state.rows)
    if (row.changed) fields[row.name] = valueFromText(row.name, row.text);
  const body: ModelReviewBody = { fields };
  if (state.needsAck && input.ack) body.accept_unofficial_regulatory = true;
  const brand = input.brand.trim();
  const model = input.model.trim();
  if (brand !== input.original.brand) body.brand = brand;
  if (model !== input.original.model) body.model = model;
  return body;
}

/** The entry of the catalogue for an accepted sheet: what `from-catalog` takes as `model:<id>`. */
export const modelCatalogKey = (id: string): string => `model:${id}`;

/** `model:<id>` → the id; null for a seed key. */
export function modelIdOfKey(key: string | null | undefined): string | null {
  return key?.startsWith('model:') ? key.slice('model:'.length) || null : null;
}

/** Counts for a proposal row: fields, and how many of them are red. */
export function proposalSummary(model: GearModelSheet): { fields: number; red: number } {
  const names = Object.keys(model.fields);
  return { fields: names.length, red: names.filter((n) => n in model.flags).length };
}

/** The latest firmware an accepted sheet remembers (`specs.latest_firmware`), if any. */
export function latestFirmware(
  model: Pick<GearModelSheet, 'specs'> | null | undefined,
): { value: string; sourceUrl: string | null; searchedAt: string | null } | null {
  const raw = model?.specs.latest_firmware;
  if (!raw || typeof raw !== 'object') return null;
  const entry = raw as Record<string, unknown>;
  const value = typeof entry.value === 'string' ? entry.value : '';
  if (!value) return null;
  return {
    value,
    sourceUrl: typeof entry.source_url === 'string' ? entry.source_url : null,
    searchedAt: typeof entry.searched_at === 'string' ? entry.searched_at : null,
  };
}

// ── The flow as a state machine ──────────────────────────────────────────────

export const POLL_INTERVAL_MS = 2_000;
/** A search that has not finished by then is reported, never polled forever. */
export const POLL_TIMEOUT_MS = 180_000;

export type FlowMode = 'specs' | 'firmware';

export type EnrichPhase =
  | { kind: 'idle' }
  | { kind: 'budgeting' }
  /** A budgeted generation: nothing is spent until the explicit approval. */
  | { kind: 'budgeted'; generation: EnrichGeneration; estimate: number | null }
  | { kind: 'approving'; generation: EnrichGeneration; estimate: number | null }
  | { kind: 'running'; generationId: string; startedAt: number }
  /** Specs mode: the proposed sheet is ready for review. */
  | { kind: 'review'; modelId: string }
  /** Firmware mode: the version was stored on the accepted model. */
  | { kind: 'done' }
  /** Paid, and the answer had nothing usable. */
  | { kind: 'no_fields' }
  /** Paid, but the sheet could not be stored. */
  | { kind: 'store_failed' }
  | { kind: 'failed'; error: string | null }
  | { kind: 'timeout'; generationId: string }
  | { kind: 'discarded' }
  | { kind: 'unavailable'; reason: EnrichReason | null }
  | { kind: 'error' };

export type EnrichEvent =
  | { type: 'budget' }
  | { type: 'budgeted'; generation: EnrichGeneration; estimate: number | null }
  | { type: 'unavailable'; reason: EnrichReason | null }
  | { type: 'approve' }
  | { type: 'approved'; now: number }
  /** The approval was refused (cap reached, network off): back to the budget with the reason. */
  | { type: 'approve-refused'; reason: EnrichReason | null }
  | { type: 'poll'; body: EnrichStatusBody; now: number; mode: FlowMode }
  /** A tick without news (a failed poll): only the clock moves. */
  | { type: 'tick'; now: number }
  | { type: 'discarded' }
  | { type: 'error' }
  | { type: 'reset' };

/** Phases in which a generation exists that the owner may still discard (nothing is running). */
export const isBudgeted = (
  phase: EnrichPhase,
): phase is Extract<EnrichPhase, { kind: 'budgeted' }> => phase.kind === 'budgeted';

/** Phases that must show progress and block closing the panel behind the owner's back. */
export const isBusy = (phase: EnrichPhase): boolean =>
  phase.kind === 'budgeting' || phase.kind === 'approving' || phase.kind === 'running';

export function enrichReducer(phase: EnrichPhase, event: EnrichEvent): EnrichPhase {
  switch (event.type) {
    case 'reset':
      return { kind: 'idle' };
    case 'budget':
      return phase.kind === 'idle' ||
        phase.kind === 'discarded' ||
        phase.kind === 'unavailable' ||
        phase.kind === 'error'
        ? { kind: 'budgeting' }
        : phase;
    case 'budgeted':
      return phase.kind === 'budgeting'
        ? { kind: 'budgeted', generation: event.generation, estimate: event.estimate }
        : phase;
    case 'unavailable':
      return phase.kind === 'budgeting' ? { kind: 'unavailable', reason: event.reason } : phase;
    case 'error':
      return phase.kind === 'budgeting' ? { kind: 'error' } : phase;
    case 'approve':
      // The only road to a paid run goes through a budgeted generation and this event.
      return phase.kind === 'budgeted'
        ? { kind: 'approving', generation: phase.generation, estimate: phase.estimate }
        : phase;
    case 'approved':
      return phase.kind === 'approving'
        ? { kind: 'running', generationId: phase.generation.id, startedAt: event.now }
        : phase;
    case 'approve-refused':
      return phase.kind === 'approving'
        ? event.reason
          ? { kind: 'unavailable', reason: event.reason }
          : { kind: 'budgeted', generation: phase.generation, estimate: phase.estimate }
        : phase;
    case 'discarded':
      return phase.kind === 'budgeted' || phase.kind === 'approving'
        ? { kind: 'discarded' }
        : phase;
    case 'tick':
      return phase.kind === 'running' && event.now - phase.startedAt >= POLL_TIMEOUT_MS
        ? { kind: 'timeout', generationId: phase.generationId }
        : phase;
    case 'poll': {
      if (phase.kind !== 'running') return phase;
      const gen = event.body.generation;
      switch (gen.status) {
        case 'failed':
          return { kind: 'failed', error: gen.error };
        case 'discarded':
          return { kind: 'discarded' };
        case 'completed':
          if (gen.error === 'no_fields') return { kind: 'no_fields' };
          if (event.mode === 'firmware') return { kind: 'done' };
          // A completed search with no sheet: the cost is recorded but the sheet was not stored.
          return event.body.model_id
            ? { kind: 'review', modelId: event.body.model_id }
            : { kind: 'store_failed' };
        default:
          return event.now - phase.startedAt >= POLL_TIMEOUT_MS
            ? { kind: 'timeout', generationId: phase.generationId }
            : phase;
      }
    }
    default:
      return phase;
  }
}

/** The wait before the next poll: quick at first, then calmer, never over five seconds. */
export function pollDelay(elapsedMs: number): number {
  if (elapsedMs < 10_000) return POLL_INTERVAL_MS;
  if (elapsedMs < 60_000) return 3_000;
  return 5_000;
}

/** The reason an unavailable answer gives, from a refused request (409 with `context.reason`). */
export function reasonOf(context: Record<string, string> | undefined): EnrichReason | null {
  const reason = context?.reason;
  return reason === 'network_off' || reason === 'no_key' || reason === 'cap_reached'
    ? reason
    : null;
}
