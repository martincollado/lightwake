// SPDX-License-Identifier: AGPL-3.0-or-later
import { Position } from "@xyflow/react";

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** Spacing between parallel edges of the same pair (DESIGN.md §6). */
export const PARALLEL_GAP = 12;
export const CURVATURE = 0.4;

/**
 * Which sides an edge leaves and enters, decided by how the two boxes are separated:
 * - side by side (the horizontal gap wins): a horizontal edge, right->left when the target is
 *   to the right and left->right when it is behind, so a back edge between neighbours is a short
 *   straight hop instead of a loop around the cards;
 * - stacked (the vertical gap wins, or the boxes overlap horizontally): bottom->top or top->bottom.
 * The curve therefore never wraps around or crosses either card.
 */
export function chooseSides(source: Box, target: Box): { source: Position; target: Position } {
  const gapRight = target.x - (source.x + source.width);
  const gapLeft = source.x - (target.x + target.width);
  const gapDown = target.y - (source.y + source.height);
  const gapUp = source.y - (target.y + target.height);
  const dx = Math.max(gapRight, gapLeft);
  const dy = Math.max(gapDown, gapUp);
  if (dx >= 0 && dx >= dy) {
    return gapRight >= gapLeft
      ? { source: Position.Right, target: Position.Left }
      : { source: Position.Left, target: Position.Right };
  }
  const sourceCy = source.y + source.height / 2;
  const targetCy = target.y + target.height / 2;
  return targetCy >= sourceCy
    ? { source: Position.Bottom, target: Position.Top }
    : { source: Position.Top, target: Position.Bottom };
}

/** Handle ids are the lower-case side names. */
export function handleId(pos: Position): string {
  return pos;
}

/**
 * Offset (in px, centred on 0) for each edge that shares its unordered node pair with others:
 * 2 edges -> -6 and +6, 3 edges -> -12, 0, +12. Edges alone get no entry.
 */
export function parallelOffsets(
  edges: { id: string; source: string; target: string }[],
): Record<string, number> {
  const groups = new Map<string, string[]>();
  for (const e of edges) {
    const key = [e.source, e.target].sort().join("\u0000");
    groups.set(key, [...(groups.get(key) ?? []), e.id]);
  }
  const out: Record<string, number> = {};
  for (const ids of groups.values()) {
    if (ids.length < 2) continue;
    ids.sort();
    ids.forEach((id, i) => {
      out[id] = (i - (ids.length - 1) / 2) * PARALLEL_GAP;
    });
  }
  return out;
}

/** Shifts an endpoint perpendicular to the side it sits on. */
export function offsetPoint(
  x: number,
  y: number,
  side: Position,
  offset: number,
): { x: number; y: number } {
  return side === Position.Left || side === Position.Right
    ? { x, y: y + offset }
    : { x: x + offset, y };
}

/** Gap under which two cards in the same row count as neighbours (px). */
export const NEIGHBOUR_GAP = 80;

/**
 * A sequence edge between neighbours in the same row is implied by the layout itself (the shots
 * read left to right), so it is only drawn when one of its ends is selected (DESIGN.md §6).
 */
export function isImpliedSequence(kind: string, source: Box, target: Box): boolean {
  if (kind !== "sequence") return false;
  const sameRow = Math.abs(source.y - target.y) < 10;
  const gap = target.x - (source.x + source.width);
  return sameRow && gap >= 0 && gap < NEIGHBOUR_GAP;
}

/**
 * Facing horizontal sides almost at the same height: a straight hop reads better than a
 * bezier, which would turn into an S in a short gap.
 */
export function isStraightHop(
  sourcePos: Position,
  targetPos: Position,
  sy: number,
  ty: number,
): boolean {
  const horizontal =
    (sourcePos === Position.Right && targetPos === Position.Left) ||
    (sourcePos === Position.Left && targetPos === Position.Right);
  return horizontal && Math.abs(sy - ty) <= PARALLEL_GAP * 2;
}
