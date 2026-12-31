// SPDX-License-Identifier: AGPL-3.0-or-later
// Small mappings from what is typed to what is sent, shared by forms that save themselves.
import type { FrameStylePreset } from './frameStyles.ts';

export type Mapped<P> = { ok: true; patch: P } | { ok: false };

/** A name that cannot be emptied: sent only when it really changed. */
export function requiredName(text: string, stored: string): Mapped<{ name?: string }> {
  const name = text.trim();
  if (!name) return { ok: false };
  return { ok: true, patch: name === stored ? {} : { name } };
}

export interface FrameStyle {
  preset: FrameStylePreset;
  text: string;
}

export type FrameStylePatch = { frame_style_preset?: FrameStylePreset; frame_style?: string };

/** An own style needs its text; a preset leaves the written text as it was stored. */
export function frameStylePatch(draft: FrameStyle, row: FrameStyle): Mapped<FrameStylePatch> {
  if (draft.preset !== 'custom') {
    return {
      ok: true,
      patch: draft.preset === row.preset ? {} : { frame_style_preset: draft.preset },
    };
  }
  const text = draft.text.trim();
  if (!text) return { ok: false };
  if (row.preset === 'custom' && text === row.text) return { ok: true, patch: {} };
  return { ok: true, patch: { frame_style_preset: 'custom', frame_style: text } };
}
