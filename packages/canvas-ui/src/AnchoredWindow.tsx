// SPDX-License-Identifier: AGPL-3.0-or-later
// The thread window of the canvas (DESIGN.md §6g · E76). It hangs from its anchor (a card or a spot
// of the canvas) and FOLLOWS it while the view pans and zooms: the position is derived from the
// viewport on every change, never stored. It flips to the other side of the pin near the right edge,
// stays inside the free area (clear of the host's panels) and hides, without unmounting, when its
// anchor leaves the screen, so a half-written reply survives a long pan. The host supplies the
// content; focus is never moved from here.
import { useViewportStore } from "@xyflow/react";
import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import type { PinAnchor, RefBox, ShotBox } from "./CommentPins";
import { pinPoint } from "./CommentPins";
import { freeRect, type Insets } from "./freeArea";

/** Window width on the canvas (DESIGN.md §6g). */
export const WINDOW_WIDTH = 340;
const GAP = 16;
const MARGIN = 8;
/** Height assumed until the window has been measured. */
const GUESS_HEIGHT = 380;
/** How far past the canvas edge an anchor may sit before the window hides. */
const SLACK = 24;

export interface WindowPlacement {
  left: number;
  top: number;
  /** Which side of the pin the window is on. */
  side: "right" | "left" | "docked";
  /** The anchor is off the screen: the window is kept, but not shown. */
  hidden: boolean;
}

/**
 * Where a window of `size` goes for a pin tip at `point` (px relative to the canvas), inside a canvas
 * of `pane` px with host chrome covering `insets`. A null `point` (the anchor is not on this canvas)
 * docks the window to the top-right corner of the free area.
 */
export function placeWindow(
  point: { x: number; y: number } | null,
  size: { width: number; height: number },
  pane: { width: number; height: number },
  insets?: Insets,
): WindowPlacement {
  const area = freeRect(pane, insets);
  const minLeft = area.x + MARGIN;
  const maxLeft = Math.max(minLeft, area.x + area.width - size.width - MARGIN);
  const minTop = area.y + MARGIN;
  const maxTop = Math.max(minTop, area.y + area.height - size.height - MARGIN);
  const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi);
  if (!point) return { left: maxLeft, top: minTop, side: "docked", hidden: false };
  const hidden =
    point.x < -SLACK ||
    point.y < -SLACK ||
    point.x > pane.width + SLACK ||
    point.y > pane.height + SLACK;
  const fitsRight = point.x + GAP + size.width <= area.x + area.width - MARGIN;
  const side = fitsRight ? "right" : "left";
  const left = clamp(
    side === "right" ? point.x + GAP : point.x - GAP - size.width,
    minLeft,
    maxLeft,
  );
  const top = clamp(point.y - 30, minTop, maxTop);
  return { left, top, side, hidden };
}

export function AnchoredWindow({
  anchor,
  shotBox,
  nodeBox,
  insets,
  label,
  children,
}: {
  anchor: PinAnchor | null;
  shotBox: ShotBox;
  nodeBox?: RefBox;
  insets?: Insets;
  /** Accessible name of the dialog. */
  label: string;
  children: ReactNode;
}) {
  const tx = useViewportStore((s) => s.transform[0]);
  const ty = useViewportStore((s) => s.transform[1]);
  const zoom = useViewportStore((s) => s.transform[2]) || 1;
  const width = useViewportStore((s) => s.width);
  const height = useViewportStore((s) => s.height);
  const ref = useRef<HTMLDivElement>(null);
  const [measured, setMeasured] = useState<number | null>(null);
  // the content grows (replies, the @ list): measure after every render and re-place if it changed
  useLayoutEffect(() => {
    const h = ref.current?.offsetHeight;
    if (h && h !== measured) setMeasured(h);
  });
  const at = anchor ? pinPoint(anchor, shotBox, nodeBox) : null;
  const point = at ? { x: at.x * zoom + tx, y: at.y * zoom + ty } : null;
  const placed = placeWindow(
    point,
    { width: WINDOW_WIDTH, height: measured ?? GUESS_HEIGHT },
    { width, height },
    insets,
  );
  return (
    <div
      ref={ref}
      role="dialog"
      aria-label={label}
      aria-hidden={placed.hidden || undefined}
      inert={placed.hidden || undefined}
      data-testid="anchored-window"
      data-side={placed.side}
      data-hidden={placed.hidden ? "" : undefined}
      className="nodrag nopan nowheel absolute"
      style={{
        left: placed.left,
        top: placed.top,
        width: WINDOW_WIDTH,
        zIndex: 1200,
        visibility: placed.hidden ? "hidden" : "visible",
        pointerEvents: placed.hidden ? "none" : "auto",
      }}
    >
      {children}
    </div>
  );
}
