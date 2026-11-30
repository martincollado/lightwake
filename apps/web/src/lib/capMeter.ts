// SPDX-License-Identifier: AGPL-3.0-or-later
// The month's spend against the workspace cap (E90a side card, E90e): how full the bar is, which
// words go with it and when the counter starts again. Months are UTC, like the API. Pure.
import type { FormatLocale } from './format.ts';

export type CapState = 'nocap' | 'ok' | 'near' | 'full';

export interface CapMeter {
  state: CapState;
  /** Share of the cap already committed, 0..100 (0 when there is no cap). */
  pct: number;
  /** Cap minus spend, never negative; null without a cap. */
  remaining: number | null;
}

/** Near the cap from 90 %; full at the cap itself (a cap of 0 is full from the start). */
export const NEAR_SHARE = 0.9;

export function capMeter(spent: number, cap: number | null): CapMeter {
  if (cap === null) return { state: 'nocap', pct: 0, remaining: null };
  const remaining = Math.max(0, Math.round((cap - spent) * 100) / 100);
  if (cap <= 0 || spent >= cap) return { state: 'full', pct: 100, remaining };
  const share = spent / cap;
  return {
    state: share >= NEAR_SHARE ? 'near' : 'ok',
    // A visible sliver as soon as anything is spent, so 0,42 of 20 does not look like 0.
    pct: Math.min(100, Math.max(share * 100, spent > 0 ? 1.5 : 0)),
    remaining,
  };
}

/** First day of the next UTC month: when the counter starts again. */
export function nextReset(now: Date): Date {
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1));
}

/** `1 de diciembre` / `1 December`. */
export function formatReset(locale: FormatLocale, now: Date): string {
  return new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'long', timeZone: 'UTC' }).format(
    nextReset(now),
  );
}
