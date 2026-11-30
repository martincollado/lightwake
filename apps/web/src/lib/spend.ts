// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure logic of the spend page (E18) and the budget dialog (E9): money, statuses, what the cap
// says about an approval, and who may do what. No React here so it is tested on its own.
import type { FormatLocale } from './format.ts';
import type { Role, SpendRow, SpendStatus } from './types.ts';

/** A cost with its cents, and up to four decimals when the amount is smaller than a cent. */
export function formatCost(
  locale: FormatLocale,
  amount: number | null | undefined,
  notRecorded: string,
  currency = 'USD',
): string {
  if (amount === null || amount === undefined || !Number.isFinite(amount)) return notRecorded;
  return new Intl.NumberFormat(locale, {
    style: 'currency',
    currency,
    currencyDisplay: 'narrowSymbol',
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
  }).format(amount);
}

/** The status the UI shows: an externally registered completed generation is `external`. */
export function effectiveStatus(row: Pick<SpendRow, 'status' | 'external'>): SpendStatus {
  return row.external && row.status === 'completed' ? 'external' : row.status;
}

export const canEdit = (role: Role | null | undefined) => role === 'owner' || role === 'editor';

/** Approve needs a budgeted generation with an estimate (the API refuses it without one). */
export function canApprove(row: SpendRow, role: Role | null | undefined): boolean {
  return canEdit(role) && row.status === 'budgeted' && row.estimated_cost !== null;
}

export function canDiscard(row: SpendRow, role: Role | null | undefined): boolean {
  return canEdit(role) && (row.status === 'budgeted' || row.status === 'approved');
}

/** Run stays disabled unless the API reports that the instance allows the network. */
export function canRun(
  row: SpendRow,
  role: Role | null | undefined,
  networkEnabled: boolean,
): boolean {
  return canEdit(role) && networkEnabled && row.status === 'approved';
}

export interface CapProjection {
  /** `none`: no cap is set. `within`: the estimate fits. `exceeded`: it would pass the cap. */
  state: 'none' | 'within' | 'exceeded';
  /** Cap minus spend after approving; null when there is no cap or no estimate. */
  remainingAfter: number | null;
}

/** What approving `estimate` does to the month: the same rule the API enforces on approval. */
export function projectCap(
  cap: number | null,
  committed: number,
  estimate: number | null,
): CapProjection {
  if (cap === null) return { state: 'none', remainingAfter: null };
  if (estimate === null) return { state: 'within', remainingAfter: null };
  const remainingAfter = Math.round((cap - committed - estimate) * 10_000) / 10_000 + 0; // no -0
  return { state: remainingAfter < 0 ? 'exceeded' : 'within', remainingAfter };
}

/** The approval can go ahead: an estimate exists and it fits under the cap (if any). */
export function canConfirmApproval(
  estimate: number | null,
  cap: number | null,
  committed: number,
): boolean {
  return estimate !== null && projectCap(cap, committed, estimate).state !== 'exceeded';
}

/** The label of the approve button, with its cost in it (DESIGN.md: no payment without a yes). */
export function approveButtonLabel(
  template: string,
  plain: string,
  locale: FormatLocale,
  estimate: number | null,
  notRecorded: string,
): string {
  if (estimate === null) return plain;
  return template.replace('{cost}', formatCost(locale, estimate, notRecorded));
}

/** Reads a cap typed by a person: `1,5`, `1.5` or empty (no cap). `invalid` for anything else. */
export function parseCapInput(text: string): number | null | 'invalid' {
  const clean = text.trim().replace(/\s/g, '');
  if (clean === '') return null;
  if (!/^\d+([.,]\d{1,4})?$/.test(clean)) return 'invalid';
  const value = Number.parseFloat(clean.replace(',', '.'));
  return value <= 1_000_000 ? value : 'invalid';
}

/** `YYYY-MM` for the month of a date, in UTC like the API. */
export function monthKey(date: Date): string {
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`;
}

/** The last `count` months, newest first, ending at `now`'s month. */
export function recentMonths(now: Date, count = 12): string[] {
  const out: string[] = [];
  for (let i = 0; i < count; i++) {
    out.push(monthKey(new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - i, 1))));
  }
  return out;
}

/** `noviembre de 2026` / `November 2026`. */
export function formatMonth(locale: FormatLocale, month: string): string {
  const [year, mon] = month.split('-').map(Number);
  if (!year || !mon) return month;
  const text = new Intl.DateTimeFormat(locale, {
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(new Date(Date.UTC(year, mon - 1, 1)));
  // Sentence case: CSS `capitalize` would also raise the "de" in "noviembre de 2026".
  return text.charAt(0).toLocaleUpperCase(locale) + text.slice(1);
}
