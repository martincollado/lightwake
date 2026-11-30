// SPDX-License-Identifier: AGPL-3.0-or-later
// How an invitation's expiry reads in the list (E73c): days left, under a day, or gone. Pure.
// The API gives no bounce state, so none is invented here.

export type InvitationExpiry =
  | { kind: 'days'; days: number }
  | { kind: 'soon' }
  | { kind: 'expired' };

export type InvitationTone = 'neutral' | 'warn';

const DAY_MS = 86_400_000;

/** Days left (2 or more), under a day, or expired (the date is past, or missing/invalid). */
export function invitationExpiry(
  expiresAt: string | null | undefined,
  now: Date = new Date(),
): InvitationExpiry {
  const ms = expiresAt ? new Date(expiresAt).getTime() - now.getTime() : Number.NaN;
  if (Number.isNaN(ms) || ms <= 0) return { kind: 'expired' };
  if (ms <= DAY_MS) return { kind: 'soon' };
  return { kind: 'days', days: Math.ceil(ms / DAY_MS) };
}

/** Warn for the last day and for expired ones; the rest is neutral. */
export function invitationTone(expiry: InvitationExpiry): InvitationTone {
  return expiry.kind === 'days' ? 'neutral' : 'warn';
}
