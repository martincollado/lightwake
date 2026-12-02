// SPDX-License-Identifier: AGPL-3.0-or-later
// The lowercase status badge ("Insignia estado", DESIGN.md §6i): a pill with an icon and a word.
// State is never colour alone: every tone has its own default glyph. Pure, so it is tested alone.

export type BadgeTone = 'ok' | 'info' | 'warn' | 'danger' | 'neutral' | 'busy';

/** The lucide glyph each tone paints when the caller does not pick one. */
export type BadgeGlyph =
  | 'circle-check'
  | 'shield-check'
  | 'circle-alert'
  | 'circle-x'
  | 'circle-minus'
  | 'pause'
  | 'loader'
  | 'server'
  | 'circle-dashed'
  | 'power-off'
  | 'hourglass'
  | 'wifi-off'
  | 'circle-slash';

interface ToneStyle {
  /** Border and text colour, from the DESIGN.md state tokens. */
  classes: string;
  glyph: BadgeGlyph;
  /** The glyph turns (the work is still going on). */
  spin: boolean;
}

export const BADGE_TONES: Record<BadgeTone, ToneStyle> = {
  ok: { classes: 'border-ok text-ok', glyph: 'circle-check', spin: false },
  info: { classes: 'border-info text-info', glyph: 'shield-check', spin: false },
  warn: { classes: 'border-warn text-warn', glyph: 'circle-alert', spin: false },
  danger: { classes: 'border-destructive text-destructive', glyph: 'circle-x', spin: false },
  neutral: { classes: 'border-control-border text-fg-muted', glyph: 'circle-minus', spin: false },
  busy: { classes: 'border-info text-info', glyph: 'loader', spin: true },
};

export function badgeStyle(tone: BadgeTone): ToneStyle {
  return BADGE_TONES[tone];
}
