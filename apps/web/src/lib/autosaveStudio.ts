// SPDX-License-Identifier: AGPL-3.0-or-later
// The studio's texts that save themselves: the vision, a take's note and a cue's indication.
import type { CuePatch } from './studio-api.ts';

/** A free text kept exactly as written (vision, take note). */
export function textPatch<K extends string>(
  key: K,
  draft: string,
  stored: string,
): { ok: true; patch: Partial<Record<K, string>> } {
  return { ok: true, patch: draft === stored ? {} : ({ [key]: draft } as Record<K, string>) };
}

/** The indication is trimmed, and an emptied one is cleared. */
export function directionPatch(
  draft: string,
  stored: string | null,
): { ok: true; patch: CuePatch } {
  const next = draft.trim() || null;
  return { ok: true, patch: next === (stored ?? null) ? {} : { direction: next } };
}
