// SPDX-License-Identifier: AGPL-3.0-or-later
// Small label bundles handed to React islands as props (islands never import the whole page copy).
import type { Messages } from './index.ts';

export const errorLabels = (t: Messages): Record<string, string> => ({ ...t.errors });

export const realityLabels = (t: Messages) => t.enums.reality;

/** Looks an enum value up in a label table, falling back to the raw value (never blank). */
export function enumLabel(table: Record<string, string>, value: string | null | undefined): string {
  if (!value) return '—';
  return table[value] ?? value;
}
