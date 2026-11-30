// SPDX-License-Identifier: AGPL-3.0-or-later
// When an MCP token was last used, as the tokens list shows it (E20): never, a recent relative
// time, or an old absolute date. Pure.
import { type Elapsed, elapsedSince } from './access.ts';

export type TokenUse =
  | { kind: 'never' }
  | { kind: 'recent'; elapsed: Elapsed }
  | { kind: 'yesterday' }
  | { kind: 'old' };

/** After this many days the list stops saying «hace n días» and shows the date. */
export const RECENT_DAYS = 30;

export function tokenUse(lastUsedAt: string | null | undefined, now: Date = new Date()): TokenUse {
  const elapsed = elapsedSince(lastUsedAt, now);
  if (!elapsed) return { kind: 'never' };
  if (elapsed.unit === 'days') {
    if (elapsed.n === 1) return { kind: 'yesterday' };
    if (elapsed.n > RECENT_DAYS) return { kind: 'old' };
  }
  return { kind: 'recent', elapsed };
}
