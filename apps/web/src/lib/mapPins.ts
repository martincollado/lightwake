// SPDX-License-Identifier: AGPL-3.0-or-later
// Pin drawing for the maps: colour AND glyph per reality status, never colour alone (DESIGN.md §6).
// Pure: the SVG is a string. The island rasterises it and registers it with MapLibre.
import { REALITY_STATUSES } from './reality.ts';
import type { RealityStatus } from './types.ts';

export type PinGlyph = 'check' | 'key' | 'alert' | 'repeat';
export type PinState = 'normal' | 'focus';

/** Status → the design token that colours the body and the glyph drawn inside the disc. */
export const PIN_STYLE: Record<RealityStatus, { token: string; glyph: PinGlyph }> = {
  safe: { token: '--ok', glyph: 'check' },
  permit: { token: '--info', glyph: 'key' },
  to_check: { token: '--warn', glyph: 'alert' },
  changed: { token: '--control-border', glyph: 'repeat' },
};

/** Fixed ink of the pin (outline and disc) and of its glyph; the same in both themes. */
export const PIN_INK = '#0d0d0d';
export const PIN_PAPER = '#fafafa';

/** The drawing is 40 × 54 units; the tip sits 9 units above the bottom edge (shadow below). */
export const PIN_WIDTH = 40;
export const PIN_HEIGHT = 54;
export const PIN_TIP = 9;

/** Glyph paths in a 12 × 12 box centred on the origin, stroked (no fill). */
const GLYPH_PATH: Record<PinGlyph, string> = {
  check: 'M-4.2 0.4 L-1.4 3.2 L4.4 -3.2',
  key: 'M-1 1 L4.5 -4.5 M2.2 -2.2 L4 -0.4 M-1.4 -3.8 A2.8 2.8 0 1 0 -4.2 -1 A2.8 2.8 0 0 0 -1.4 -3.8',
  alert: 'M0 -4.6 L0 0.6 M0 3.6 L0 3.7',
  repeat:
    'M-4.4 -1.2 L-4.4 -3 L2.6 -3 M0.6 -5 L2.8 -3 L0.6 -1 M4.4 1.2 L4.4 3 L-2.6 3 M-0.6 1 L-2.8 3 L-0.6 5',
};

export function pinStyleFor(status: RealityStatus): { token: string; glyph: PinGlyph } {
  return PIN_STYLE[status];
}

/** Id under which a pin image is registered in the map style. */
export const pinImageId = (status: RealityStatus, state: PinState): string =>
  `rd-pin-${status}-${state}`;

/** Every image id, so the island registers the whole set once. */
export function allPinImageIds(): { id: string; status: RealityStatus; state: PinState }[] {
  const states: PinState[] = ['normal', 'focus'];
  return REALITY_STATUSES.flatMap((status) =>
    states.map((state) => ({ id: pinImageId(status, state), status, state })),
  );
}

/**
 * The SVG of one pin. `color` is the already-resolved token (a hex), `ring` the accent colour of
 * the focus state (selected, hovered or highlighted by `?shots`).
 */
export function pinSvg(options: {
  color: string;
  glyph: PinGlyph;
  state: PinState;
  ring: string;
}): string {
  const { color, glyph, state, ring } = options;
  const focus = state === 'focus';
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${PIN_WIDTH} ${PIN_HEIGHT}" width="${PIN_WIDTH}" height="${PIN_HEIGHT}">`,
    '<ellipse cx="20" cy="49" rx="8" ry="2.6" fill="#000" opacity=".25"/>',
    focus ? `<circle cx="20" cy="18" r="17.5" fill="none" stroke="${ring}" stroke-width="3"/>` : '',
    '<path d="M20,45 C14,35 6.5,26.5 6.5,18 C6.5,10.5 12.5,4.5 20,4.5 C27.5,4.5 33.5,10.5 33.5,18 C33.5,26.5 26,35 20,45 Z"',
    ` fill="${color}" stroke="${PIN_INK}" stroke-width="${focus ? 2.4 : 1.8}" stroke-linejoin="round"/>`,
    `<circle cx="20" cy="18" r="9" fill="${PIN_INK}"/>`,
    `<path transform="translate(20,18)" d="${GLYPH_PATH[glyph]}" fill="none" stroke="${PIN_PAPER}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>`,
    '</svg>',
  ].join('');
}

export const pinDataUri = (svg: string): string =>
  `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`;
