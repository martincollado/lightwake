// SPDX-License-Identifier: AGPL-3.0-or-later
// The geometry of the assistant panel, as pure functions: how wide it may be, how a drag or a key
// changes it, when it stops being a column and becomes an overlay, and what is saved. The panel,
// the store and the canvas (which keeps clear of it) all read these, so the numbers live once.

/** The width the panel opens at, and what a double click on the handle returns to. */
export const DEFAULT_WIDTH = 400;
export const MIN_WIDTH = 320;
/** The panel never takes more than this share of the viewport. */
export const MAX_FRACTION = 0.6;
/** Below this viewport width the panel is an overlay with a scrim, not a column (DESIGN §6b: 1024). */
export const OVERLAY_BELOW = 1024;
/** What the «wide» toggle asks for, before the viewport clamps it. */
export const WIDE_WIDTH = 760;
export const KEY_STEP = 16;
export const KEY_STEP_BIG = 64;
export const WIDTH_STORAGE_KEY = 'lightwake.assistant.width';
export const FINDINGS_STORAGE_KEY = 'lightwake.assistant.findingsOpen';

/** The widest the panel may be at this viewport; never below the minimum. */
export const maxWidth = (viewport: number): number =>
  Math.max(MIN_WIDTH, Math.floor(viewport * MAX_FRACTION));

/** Keeps `width` between the minimum and 60 % of the viewport. NaN falls back to the default. */
export function clampWidth(width: number, viewport: number): number {
  const value = Number.isFinite(width) ? Math.round(width) : DEFAULT_WIDTH;
  return Math.min(maxWidth(viewport), Math.max(MIN_WIDTH, value));
}

export const isOverlay = (viewport: number): boolean => viewport < OVERLAY_BELOW;

/** The width the panel occupies in the layout: zero when closed or when it floats over the page. */
export function dockedWidth(open: boolean, width: number, viewport: number): number {
  return open && !isOverlay(viewport) ? clampWidth(width, viewport) : 0;
}

/** Dragging the left edge: moving the pointer left makes the panel wider. */
export function widthFromDrag(
  startWidth: number,
  startX: number,
  currentX: number,
  viewport: number,
): number {
  return clampWidth(startWidth + (startX - currentX), viewport);
}

/**
 * The width after a key on the separator, or null when the key is not for it. ArrowLeft widens
 * (the panel grows towards the left), ArrowRight narrows, Shift takes the big step, Home goes to
 * the minimum and End to the maximum.
 */
export function widthAfterKey(
  key: string,
  shift: boolean,
  width: number,
  viewport: number,
): number | null {
  const step = shift ? KEY_STEP_BIG : KEY_STEP;
  switch (key) {
    case 'ArrowLeft':
      return clampWidth(width + step, viewport);
    case 'ArrowRight':
      return clampWidth(width - step, viewport);
    case 'Home':
      return MIN_WIDTH;
    case 'End':
      return maxWidth(viewport);
    default:
      return null;
  }
}

/** What the «wide» toggle goes to. */
export const wideTarget = (viewport: number): number => clampWidth(WIDE_WIDTH, viewport);

/** Whether the panel is already about as wide as the toggle makes it. */
export const isWide = (width: number, viewport: number): boolean =>
  width >= wideTarget(viewport) - 8 && wideTarget(viewport) > DEFAULT_WIDTH;

/** The toggle: wide from anything narrower, back to the default from wide. */
export const toggledWidth = (width: number, viewport: number): number =>
  isWide(width, viewport) ? clampWidth(DEFAULT_WIDTH, viewport) : wideTarget(viewport);

/** A saved width, or null when it is missing or not a sane number. */
export function parseStoredWidth(raw: string | null | undefined): number | null {
  if (!raw) return null;
  const value = Number(raw);
  return Number.isFinite(value) && value >= 200 && value <= 5000 ? Math.round(value) : null;
}

export interface KeyValueStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

/** The saved width clamped to this viewport; the default when nothing usable is saved. */
export function loadWidth(storage: KeyValueStorage | null, viewport: number): number {
  let raw: string | null = null;
  try {
    raw = storage?.getItem(WIDTH_STORAGE_KEY) ?? null;
  } catch {
    raw = null;
  }
  return clampWidth(parseStoredWidth(raw) ?? DEFAULT_WIDTH, viewport);
}

/** Saves the width. Private mode or a blocked store just means it is not remembered. */
export function saveWidth(storage: KeyValueStorage | null, width: number): void {
  try {
    storage?.setItem(WIDTH_STORAGE_KEY, String(Math.round(width)));
  } catch {
    // Not remembered.
  }
}
