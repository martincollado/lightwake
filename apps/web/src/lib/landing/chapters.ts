// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · the one-take journey: where the scroll is along the chapters. Pure.

/**
 * Progress `s` along the chapters for a scroll position: 0 at the top of the page and `k` when the
 * card of chapter `k` is centred. `anchors[k]` is the scroll position of chapter `k` (ascending,
 * `anchors[0]` = 0). Between two anchors it is linear; past the last one it stays on it.
 */
export function progressAt(anchors: readonly number[], y: number): number {
  const last = anchors.length - 1;
  if (last < 1) return 0;
  for (let i = 0; i < last; i++) {
    const from = anchors[i] ?? 0;
    const to = anchors[i + 1] ?? from;
    if (y <= to) return to > from ? i + Math.max(0, y - from) / (to - from) : i;
  }
  return last;
}

/** Jumps further than this many chapters cut (a short fade) instead of flying through the journey. */
export const CUT_DISTANCE = 1.3;

export const isFarJump = (from: number, to: number): boolean => Math.abs(to - from) > CUT_DISTANCE;

/**
 * Whether a menu link is the current one at chapter `k`. A link names the chapter it jumps to and,
 * optionally, the last chapter of the stretch it stands for ("How it works" covers 1–5); a chapter
 * that has its own link (`owned`) is never claimed by a stretch.
 */
export function linkIsCurrent(
  link: { jump: number; until?: number },
  k: number,
  owned: readonly number[],
): boolean {
  if (link.jump === k) return true;
  if (link.until === undefined) return false;
  return k > link.jump && k <= link.until && !owned.includes(k);
}

/** "03". */
export const pad2 = (n: number): string => String(Math.floor(n)).padStart(2, '0');

/**
 * How far a label centred on `x` must slide to stay inside a screen `width` wide, keeping `margin`
 * on both sides. `half` is half the width of the label. A label wider than the room is centred.
 */
export function edgeShift(x: number, half: number, width: number, margin: number): number {
  const min = margin + half;
  const max = width - margin - half;
  if (min > max) return width / 2 - x;
  return Math.min(Math.max(x, min), max) - x;
}

/** A box as the screen sees it. */
export interface Box {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

/** Whether two boxes meet, with `gap` pixels of air kept between them. */
export function boxesMeet(a: Box, b: Box, gap: number): boolean {
  return (
    a.left < b.right + gap &&
    a.right > b.left - gap &&
    a.top < b.bottom + gap &&
    a.bottom > b.top - gap
  );
}
