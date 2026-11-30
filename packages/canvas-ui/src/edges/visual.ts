// SPDX-License-Identifier: AGPL-3.0-or-later
import type { EdgeKind } from "../types";

/** Fixed colour allowed by DESIGN.md §2/§6 (same as the title marker). */
export const REFERENCE_PURPLE = "#B48CFF";

export interface EdgeVisual {
  stroke: string;
  /** SVG dash pattern, or undefined for a solid line. */
  dash: string | undefined;
  width: number;
  opacity: number;
  /** Open chevron at the target. */
  arrow: boolean;
  /** Marching-dash animation (ghost edges; disabled by prefers-reduced-motion in CSS). */
  animated: boolean;
}

const BASE: Record<EdgeKind, Pick<EdgeVisual, "stroke" | "dash" | "arrow">> = {
  sequence: { stroke: "var(--fg-muted)", dash: undefined, arrow: true },
  free: { stroke: "var(--control-border)", dash: undefined, arrow: true },
  reference: { stroke: REFERENCE_PURPLE, dash: "2 4", arrow: false },
  inspires: { stroke: "var(--info)", dash: "6 4", arrow: true },
  alternative: { stroke: "var(--fg-muted)", dash: "1 5", arrow: false },
};

export interface EdgeState {
  ghost?: boolean;
  /** Hovered or selected. */
  active?: boolean;
  /** Touches a selected node (focus colour). */
  focused?: boolean;
  /** Another node is selected and this edge is not connected to it. */
  dimmed?: boolean;
}

/** Pure style resolver: kind + state -> how the edge is painted. */
export function edgeVisual(kind: EdgeKind, state: EdgeState = {}): EdgeVisual {
  const base = BASE[kind];
  const width = state.active ? 2.5 : 1.5;
  if (state.ghost) {
    return {
      stroke: "var(--accent)",
      dash: "6 4",
      width,
      opacity: 0.6,
      arrow: base.arrow,
      animated: true,
    };
  }
  return {
    stroke: state.focused ? "var(--accent)" : base.stroke,
    dash: base.dash,
    width,
    opacity: state.dimmed ? 0.25 : 1,
    arrow: base.arrow,
    animated: false,
  };
}
