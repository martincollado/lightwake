// SPDX-License-Identifier: AGPL-3.0-or-later
// Where a dropped reference goes: beside the shot it belongs to, never on top of other cards.
// Geometry is in flow units from the stored node sizes, so the answer does not depend on the zoom
// (cards render compact when zoomed out, which changes their measured size, not their place).

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

const overlaps = (a: Box, b: Box) =>
  a.x < b.x + b.width && a.x + a.width > b.x && a.y < b.y + b.height && a.y + a.height > b.y;

const free = (spot: Box, obstacles: readonly Box[]) => !obstacles.some((o) => overlaps(spot, o));

/**
 * A free spot of `size` for a reference to `shot` (its card box, inside `part` if it has one).
 * Tries the right of the card, then its left, then below the part frame; `obstacles` are the
 * other cards and the other parts' frames (the shot's own part frame is not one).
 */
export function spotBeside(
  shot: Box,
  part: Box | null,
  size: { width: number; height: number },
  obstacles: readonly Box[],
  gap = 40,
): { x: number; y: number } {
  const candidates: Box[] = [
    { x: shot.x + shot.width + gap, y: shot.y, ...size },
    { x: shot.x - gap - size.width, y: shot.y, ...size },
  ];
  const below = part ?? shot;
  for (let row = 0; row < 20; row++) {
    candidates.push({
      x: shot.x,
      y: below.y + below.height + gap + row * (size.height + gap),
      ...size,
    });
  }
  const spot = candidates.find((c) => free(c, obstacles)) ?? candidates[candidates.length - 1];
  return { x: spot?.x ?? shot.x, y: spot?.y ?? shot.y };
}

/** A free spot near `at` (the drop point, top-left of the new card): nudged down until clear. */
export function spotNear(
  at: { x: number; y: number },
  size: { width: number; height: number },
  obstacles: readonly Box[],
  gap = 24,
): { x: number; y: number } {
  for (let row = 0; row < 40; row++) {
    const spot = { x: at.x, y: at.y + row * (size.height + gap), ...size };
    if (free(spot, obstacles)) return { x: spot.x, y: spot.y };
  }
  return at;
}
