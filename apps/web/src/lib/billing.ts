// SPDX-License-Identifier: AGPL-3.0-or-later
// Cuenta · Plan y facturación (E97): the pure parts. Who may see the tab, what a subscription
// status says, how full a meter is, how money and bytes read, how a failed call is worded. The
// numbers and names all come from the Cloud service's answers; nothing about plans or prices is
// written here. Pure, so each rule is tested without a browser.
import type { FormatLocale } from './format.ts';

// --- Visibility -----------------------------------------------------------------------------

/** The plan tab is for the owner of a Cloud workspace; every other role and edition never sees it. */
export function canSeePlan(me: { edition?: string | null; role?: string | null } | null): boolean {
  return me?.edition === 'cloud' && me.role === 'owner';
}

// --- Cloud service payloads (what the web reads) ----------------------------------------------

export interface CloudPlan {
  id: string;
  name: string;
  editor_seats: number | null;
  active_projects: number | null;
  storage_gb: number | null;
  monthly_ai_credits: number | null;
  price_monthly_cents: number | null;
  price_yearly_cents: number | null;
}

export interface CreditPack {
  id: string;
  name: string;
  credits: number;
  price_cents: number;
  expires_months: number | null;
}

export interface PlansPayload {
  currency: string;
  tax_included: boolean;
  /** Tax rate to add for display when the catalogue is net: 0.21 or "0.21". */
  display_tax_rate?: number | string | null;
  /** Name of that tax as the service words it ("IVA"). */
  display_tax_label?: string | null;
  plans: CloudPlan[];
  credit_packs: CreditPack[];
}

export interface UsageMeter {
  used: number;
  /** Null: no limit on this plan. */
  limit: number | null;
}

export interface AiCredits {
  balance: number;
  used_this_month: number;
  monthly_cap: number | null;
  paused: boolean;
  pause_reason: string | null;
  warning: boolean;
}

export interface UsagePayload {
  plan: string;
  editor_seats: UsageMeter;
  active_projects: UsageMeter;
  storage_bytes: UsageMeter;
  subscription_status: string;
  trial_ends_at: string | null;
  ai_credits: AiCredits;
}

export type Interval = 'month' | 'year';

/** The price of a plan for an interval, or null when the plan has none for it. */
export function planPrice(plan: CloudPlan, interval: Interval): number | null {
  return interval === 'year' ? plan.price_yearly_cents : plan.price_monthly_cents;
}

// --- Tax shown with the price ---------------------------------------------------------------

export interface TaxView {
  /** `as_is`: the catalogue already includes tax. `gross`: tax is added for display. `none`: net. */
  mode: 'as_is' | 'gross' | 'none';
  /** Rate to add, only in `gross` mode. */
  rate: number | null;
  /** The service's name for the tax, or null (the caller then uses its own default). */
  label: string | null;
}

function parseRate(raw: unknown): number | null {
  const value = typeof raw === 'string' ? (raw.trim() === '' ? Number.NaN : Number(raw)) : raw;
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value < 1
    ? value
    : null;
}

/** How prices are shown: as they are when tax is included, grossed up when a display rate is sent. */
export function taxView(
  payload: Pick<PlansPayload, 'tax_included' | 'display_tax_rate' | 'display_tax_label'>,
): TaxView {
  const label = payload.display_tax_label?.trim() || null;
  if (payload.tax_included) return { mode: 'as_is', rate: null, label };
  const rate = parseRate(payload.display_tax_rate);
  return rate === null ? { mode: 'none', rate: null, label } : { mode: 'gross', rate, label };
}

/** Net cents plus tax, rounded to the cent. Works in basis points so half-cents do not drift. */
export function grossCents(netCents: number, rate: number): number {
  return Math.round((netCents * (10_000 + Math.round(rate * 10_000))) / 10_000);
}

/** The cents to show for a catalogue price under the given tax view. */
export function displayCents(netCents: number, tax: TaxView): number {
  return tax.mode === 'gross' && tax.rate !== null ? grossCents(netCents, tax.rate) : netCents;
}

// --- Subscription status ------------------------------------------------------------------------

export type StatusId =
  | 'none'
  | 'trial'
  | 'trial_ended'
  | 'courtesy'
  | 'courtesy_ended'
  | 'active'
  | 'trialing'
  | 'past_due'
  | 'canceled'
  | 'unknown';

export type StatusTone = 'ok' | 'warn' | 'bad' | 'neutral';

export interface StatusView {
  id: StatusId;
  tone: StatusTone;
  /** Whole days left of a trial or courtesy period (never negative); null when not applicable. */
  daysLeft: number | null;
}

const STATUS_TONES: Record<Exclude<StatusId, 'unknown'>, StatusTone> = {
  none: 'neutral',
  trial: 'warn',
  trial_ended: 'bad',
  courtesy: 'warn',
  courtesy_ended: 'bad',
  active: 'ok',
  trialing: 'warn',
  past_due: 'bad',
  canceled: 'bad',
};

/** A live paid subscription: the service refuses a new checkout for it (changes go via the portal). */
export function hasPaidSubscription(status: string | null | undefined): boolean {
  return status === 'active' || status === 'trialing' || status === 'past_due';
}

const TIMED: ReadonlySet<StatusId> = new Set(['trial', 'courtesy', 'trialing']);

/** Whole days from `now` to `endsAt`, rounded up so "1 hour left" reads as one day. */
export function daysUntil(endsAt: string | null | undefined, now: Date): number | null {
  if (!endsAt) return null;
  const end = new Date(endsAt).getTime();
  if (Number.isNaN(end)) return null;
  return Math.max(0, Math.ceil((end - now.getTime()) / 86_400_000));
}

/** Any status the service sends: a known one gets its tone, an unknown one stays neutral. */
export function subscriptionStatus(
  status: string | null | undefined,
  trialEndsAt: string | null | undefined,
  now: Date,
): StatusView {
  const id: StatusId =
    status && Object.hasOwn(STATUS_TONES, status) ? (status as StatusId) : 'unknown';
  return {
    id,
    tone: id === 'unknown' ? 'neutral' : STATUS_TONES[id],
    daysLeft: TIMED.has(id) ? daysUntil(trialEndsAt, now) : null,
  };
}

// --- Meters ---------------------------------------------------------------------------------

export interface MeterView {
  /** Fill of the track, 0..100. */
  pct: number;
  /** Full (or over): the bar turns to the warning colour. */
  warn: boolean;
  unlimited: boolean;
}

/** `used` of `limit`; a null limit is unlimited (empty track, no warning). A limit of 0 is full. */
export function meterView(used: number, limit: number | null): MeterView {
  if (limit === null) return { pct: 0, warn: false, unlimited: true };
  if (limit <= 0) return { pct: 100, warn: true, unlimited: false };
  const share = used / limit;
  return {
    // A visible sliver as soon as anything is used.
    pct: Math.min(100, Math.max(share * 100, used > 0 ? 1.5 : 0)),
    warn: used >= limit,
    unlimited: false,
  };
}

/** The whole-number percentage written next to a meter ("38 %"), capped at 100. */
export function percentOf(used: number, limit: number): number {
  if (limit <= 0) return 100;
  return Math.min(100, Math.round((used / limit) * 100));
}

// --- Money and bytes ------------------------------------------------------------------------

/** Cents in the catalogue's currency, written for the locale; whole amounts drop the decimals. */
export function formatCents(locale: FormatLocale, cents: number, currency: string): string {
  const amount = cents / 100;
  try {
    return new Intl.NumberFormat(locale, {
      style: 'currency',
      currency,
      minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
    }).format(amount);
  } catch {
    // An unknown currency code: show the plain number with the code rather than failing.
    return `${new Intl.NumberFormat(locale).format(amount)} ${currency}`;
  }
}

const GB = 1_000_000_000;

/** Bytes as decimal GB (plans are sold in decimal units), one decimal below 100 GB: `12,4 GB`. */
export function formatGb(locale: FormatLocale, bytes: number): string {
  const gb = bytes / GB;
  return `${new Intl.NumberFormat(locale, { maximumFractionDigits: gb < 100 ? 1 : 0 }).format(gb)} GB`;
}

export function formatCount(locale: FormatLocale, n: number): string {
  return new Intl.NumberFormat(locale).format(n);
}

// --- Calls and their failures ---------------------------------------------------------------

export type ErrorKind = 'signin' | 'owner' | 'conflict' | 'unavailable' | 'generic';

/** Which message goes with a failed call (the service's own text is English and is not shown). */
export function errorKind(status: number): ErrorKind {
  if (status === 401) return 'signin';
  if (status === 403) return 'owner';
  if (status === 409) return 'conflict';
  if (status === 503) return 'unavailable';
  return 'generic';
}

export class CloudError extends Error {
  readonly status: number;
  constructor(status: number) {
    super(`cloud ${status}`);
    this.status = status;
  }
}

/** The headers of a Cloud call; the workspace header is what disambiguates several. */
export function cloudHeaders(workspaceId: string, json = false): Record<string, string> {
  return { 'x-workspace-id': workspaceId, ...(json ? { 'content-type': 'application/json' } : {}) };
}

/** Only an http(s) address is followed after a checkout or portal call. */
export function safeRedirect(url: unknown): string | null {
  if (typeof url !== 'string') return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.toString() : null;
  } catch {
    return null;
  }
}

export type CheckoutReturn = 'success' | 'cancelled';

export function checkoutReturn(value: string | null | undefined): CheckoutReturn | null {
  return value === 'success' || value === 'cancelled' ? value : null;
}
