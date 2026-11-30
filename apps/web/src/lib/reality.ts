// SPDX-License-Identifier: AGPL-3.0-or-later
// Reality badge = icon + label + colour, never colour alone (DESIGN.md §6).
import type { RealityStatus } from './types.ts';

export const REALITY_STATUSES: readonly RealityStatus[] = ['safe', 'permit', 'to_check', 'changed'];

/** lucide icon per status, and the text/border colour role. */
export const REALITY_STYLE: Record<
  RealityStatus,
  { icon: 'circle-check' | 'key-round' | 'circle-alert' | 'repeat'; tone: string }
> = {
  safe: { icon: 'circle-check', tone: 'text-ok border-ok' },
  permit: { icon: 'key-round', tone: 'text-info border-info' },
  to_check: { icon: 'circle-alert', tone: 'text-warn border-warn' },
  changed: { icon: 'repeat', tone: 'text-fg-muted border-control-border' },
};

export function isRealityStatus(value: unknown): value is RealityStatus {
  return typeof value === 'string' && (REALITY_STATUSES as readonly string[]).includes(value);
}
