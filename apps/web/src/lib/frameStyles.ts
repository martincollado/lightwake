// SPDX-License-Identifier: AGPL-3.0-or-later
// The frame style of a project (E101). The text each preset adds to the prompt lives on the
// server (`lightwake_domain.frame_styles`); the project document carries it resolved as
// `frame_style_prompt`, so the web never keeps a second copy.

export const FRAME_STYLE_PRESETS = [
  'cinematic',
  'wireframe',
  'comic',
  'charcoal',
  'watercolor',
  'custom',
] as const;
export type FrameStylePreset = (typeof FRAME_STYLE_PRESETS)[number];

/** The longest custom style (schemas.FRAME_STYLE_MAX). */
export const FRAME_STYLE_MAX = 2000;

export function isPreset(value: unknown): value is FrameStylePreset {
  return typeof value === 'string' && (FRAME_STYLE_PRESETS as readonly string[]).includes(value);
}

/** The preset a project document says, or the one its text implies (as migration 0062). */
export function presetOf(project: {
  frame_style_preset?: unknown;
  frame_style?: unknown;
}): FrameStylePreset {
  if (isPreset(project.frame_style_preset)) return project.frame_style_preset;
  return String(project.frame_style ?? '').trim() ? 'custom' : 'cinematic';
}

/** The sample image of a preset, made with its prompt text and one invented scene. */
export const sampleSrc = (preset: Exclude<FrameStylePreset, 'custom'>): string =>
  `/frame-styles/${preset}.webp`;

export interface StyleEstimate {
  paid: boolean;
  free: boolean;
  estimated_cost: number | null;
  unit: string;
  model: string;
}

export interface StyleProposal {
  prompt: string;
  why: string;
  model: string;
  offline: boolean;
  cost: number | null;
  unit: string;
}

/** «Mejorar con IA» may be sent only once the shown price is the one for the text being sent:
 * the estimate answered (not pending, not failed) for the current length bucket. */
export function improveReady(
  estimate: StyleEstimate | null,
  estimatedBucket: number | null,
  bucket: number,
): boolean {
  return estimate !== null && estimatedBucket === bucket;
}
