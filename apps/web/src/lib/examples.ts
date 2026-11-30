// SPDX-License-Identifier: AGPL-3.0-or-later
// Template example shots (ADR-043): the count behind the «N de M siguen siendo de ejemplo» banner.
import type { Shot } from './types.ts';

export interface ExampleCount {
  /** Shots still marked as template examples. */
  examples: number;
  total: number;
}

export function countExamples(shots: readonly Pick<Shot, 'is_example'>[]): ExampleCount {
  return { examples: shots.filter((s) => s.is_example === true).length, total: shots.length };
}

/** The banner shows only for someone who can delete, and only while examples remain. */
export function showExampleBanner(count: ExampleCount, canEdit: boolean): boolean {
  return canEdit && count.examples > 0;
}
