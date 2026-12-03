// SPDX-License-Identifier: AGPL-3.0-or-later
// The connection indicator of the top bar (DESIGN.md §6f · E75), as a pure function of the live
// snapshot so it can be tested without a socket or a clock.
import type { LiveSnapshot } from './live.ts';

/** How long the socket may be down before editing is blocked (the design says 30 s). */
export const OFFLINE_AFTER_MS = 30_000;
/** How long «RECONECTADO» stays on screen. */
export const RECONNECTED_FOR_MS = 4_000;

export type ConnectionView =
  /** Nothing to say: the socket never worked (a stack without the proxy) or the page is idle. */
  | { kind: 'quiet' }
  | { kind: 'live'; people: number }
  | { kind: 'reconnecting'; attempt: number }
  | { kind: 'offline' }
  /** `changes`: how many others made while we were away (null: not known, plain «RECONECTADO»). */
  | { kind: 'reconnected'; changes: number | null }
  | { kind: 'denied' };

export function connectionView(
  snap: Pick<
    LiveSnapshot,
    | 'status'
    | 'attempt'
    | 'offlineSince'
    | 'reconnectedAt'
    | 'deniedAfterOpen'
    | 'peers'
    | 'you'
    | 'missed'
  >,
  now: number,
): ConnectionView {
  if (snap.status === 'denied')
    return snap.deniedAfterOpen ? { kind: 'denied' } : { kind: 'quiet' };
  if (snap.status === 'reconnecting') {
    // `offlineSince` is only set after the socket worked once
    if (snap.offlineSince === null) return { kind: 'quiet' };
    return now - snap.offlineSince >= OFFLINE_AFTER_MS
      ? { kind: 'offline' }
      : { kind: 'reconnecting', attempt: Math.max(1, snap.attempt) };
  }
  if (snap.status === 'open') {
    if (snap.reconnectedAt !== null && now - snap.reconnectedAt < RECONNECTED_FOR_MS)
      return { kind: 'reconnected', changes: snap.missed?.count ?? null };
    // «En vivo · n» counts people: an agent shares the user of the person it acts for (ADR-052)
    const people = new Set(snap.peers.filter((p) => p.kind !== 'agent').map((p) => p.user));
    if (snap.you) people.add(snap.you.user);
    return { kind: 'live', people: Math.max(1, people.size) };
  }
  return { kind: 'quiet' };
}

/** Editing is blocked while offline for long, so a change is never lost on a dead socket. */
export const blocksEditing = (view: ConnectionView): boolean =>
  view.kind === 'offline' || view.kind === 'denied';
