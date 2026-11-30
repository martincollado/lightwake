// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure maths for a canvas that fills the viewport while the host floats chrome over it.

export interface Insets {
  top?: number;
  right?: number;
  bottom?: number;
  left?: number;
}

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** Gap between the free area's top edge and the floating toolbar. */
export const TOOLBAR_GAP_PX = 12;
/** Room the floating toolbar takes at the top of the free area (gap + bar + breathing space). */
export const TOP_OVERLAY_PX = 64;
/** The batch bar sits this far below the free area's top edge, under the toolbar. */
export const BATCH_BAR_OFFSET_PX = 64;

/** Smallest free width or height the fit maths uses. */
export const MIN_FREE_PX = 160;

const clean = (n: number | undefined): number => (n !== undefined && n > 0 ? n : 0);

/** Insets with every side a non-negative number. */
export function normalizeInsets(insets?: Insets): Required<Insets> {
  return {
    top: clean(insets?.top),
    right: clean(insets?.right),
    bottom: clean(insets?.bottom),
    left: clean(insets?.left),
  };
}

/** The part of a `width` x `height` canvas left after the insets and the overlays. */
export function freeRect(
  size: { width: number; height: number },
  insets?: Insets,
  extra: { top?: number; bottom?: number } = {},
): Rect {
  const i = normalizeInsets(insets);
  const top = i.top + clean(extra.top);
  // the measured overlay (ask bar) already includes the bottom inset when it is positioned in it
  const bottom = Math.max(i.bottom, clean(extra.bottom));
  // a floor keeps the maths sane when the chrome covers nearly everything; it is small on purpose,
  // so a narrow free area (sidebar + complement + inspector) still centres between them
  const width = Math.max(size.width - i.left - i.right, Math.min(MIN_FREE_PX, size.width));
  const height = Math.max(size.height - top - bottom, Math.min(MIN_FREE_PX, size.height));
  return { x: i.left, y: top, width, height };
}

export interface FitOptions {
  /** Fraction of the free area kept empty on each side. Default 0.08. */
  padding?: number;
  minZoom?: number;
  maxZoom?: number;
}

/**
 * Viewport that centres `bounds` (flow coordinates) in `area` (screen px, relative to the canvas).
 * Used instead of fitView, whose padding cannot express edges covered by host chrome.
 */
export function fitViewport(
  bounds: Rect,
  area: Rect,
  { padding = 0.08, minZoom = 0.1, maxZoom = 1 }: FitOptions = {},
): { x: number; y: number; zoom: number } {
  const raw = Math.min(
    (area.width * (1 - 2 * padding)) / bounds.width,
    (area.height * (1 - 2 * padding)) / bounds.height,
  );
  const zoom = Math.min(maxZoom, Math.max(minZoom, raw));
  return {
    zoom,
    x: area.x + area.width / 2 - (bounds.x + bounds.width / 2) * zoom,
    y: area.y + area.height / 2 - (bounds.y + bounds.height / 2) * zoom,
  };
}
