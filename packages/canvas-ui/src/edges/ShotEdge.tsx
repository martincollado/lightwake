// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  BaseEdge,
  type ConnectionLineComponentProps,
  type Edge,
  EdgeLabelRenderer,
  type EdgeProps,
  getBezierPath,
} from "@xyflow/react";
import { X } from "lucide-react";
import { useState } from "react";
import { useCanvasUi } from "../context";
import type { EdgeKind } from "../types";
import { CURVATURE, isStraightHop, offsetPoint } from "./geometry";
import { edgeVisual } from "./visual";

export interface ShotEdgeData extends Record<string, unknown> {
  kind: EdgeKind;
  proposal: string | null;
  note: string | null;
  offset: number;
  focused: boolean;
  dimmed: boolean;
}
export type RjEdge = Edge<ShotEdgeData, "rj">;

/** Smooth bezier, open-chevron arrowhead, focus and label rules from DESIGN.md §6 "Aristas del lienzo". */
export function ShotEdge(props: EdgeProps<RjEdge>) {
  const { id, data, selected, sourcePosition, targetPosition } = props;
  const { messages, onEdgeHover, onRemoveEdge } = useCanvasUi();
  const [hover, setHover] = useState(false);
  const kind = data?.kind ?? "free";
  const ghost = data?.proposal != null;
  const active = hover || !!selected;
  const visual = edgeVisual(kind, {
    ghost,
    active,
    focused: data?.focused,
    dimmed: data?.dimmed,
  });

  const offset = data?.offset ?? 0;
  const s = offsetPoint(props.sourceX, props.sourceY, sourcePosition, offset);
  const t = offsetPoint(props.targetX, props.targetY, targetPosition, offset);
  const [path, labelX, labelY] = isStraightHop(sourcePosition, targetPosition, s.y, t.y)
    ? [`M${s.x},${s.y} L${t.x},${t.y}`, (s.x + t.x) / 2, (s.y + t.y) / 2]
    : getBezierPath({
        sourceX: s.x,
        sourceY: s.y,
        sourcePosition,
        targetX: t.x,
        targetY: t.y,
        targetPosition,
        curvature: CURVATURE,
      });

  const markerId = `rj-chevron-${id}`;
  const text = kind === "free" && data?.note ? data.note : messages.edge[kind];
  const set = (v: boolean) => {
    setHover(v);
    onEdgeHover?.(v ? id : null);
  };

  return (
    <g
      role="presentation"
      onMouseEnter={() => set(true)}
      onMouseLeave={() => set(false)}
      style={{ opacity: visual.opacity }}
      data-testid="rj-edge"
      data-kind={kind}
    >
      {visual.arrow && (
        <defs>
          <marker
            id={markerId}
            viewBox="0 0 8 8"
            refX="7"
            refY="4"
            markerWidth="8"
            markerHeight="8"
            markerUnits="userSpaceOnUse"
            orient="auto-start-reverse"
          >
            <path
              d="M1 1 L7 4 L1 7"
              fill="none"
              stroke={visual.stroke}
              strokeWidth={1.5}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </marker>
        </defs>
      )}
      <BaseEdge
        id={id}
        path={path}
        interactionWidth={18}
        markerEnd={visual.arrow ? `url(#${markerId})` : undefined}
        className={visual.animated ? "rj-edge-ghost" : undefined}
        style={{
          stroke: visual.stroke,
          strokeWidth: visual.width,
          strokeDasharray: visual.dash,
          strokeLinecap: "round",
          fill: "none",
        }}
      />
      {active && (
        <EdgeLabelRenderer>
          <div
            role="presentation"
            onMouseEnter={() => set(true)}
            onMouseLeave={() => set(false)}
            className="nodrag nopan absolute flex items-center gap-1"
            style={{
              transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
              pointerEvents: "all",
            }}
          >
            <span
              data-testid="edge-label"
              className="rounded-full border border-[var(--border)] bg-[var(--surface-2)] px-2 py-0.5 font-[family-name:var(--font-mono)] text-[10px] uppercase leading-none tracking-[1.5px] text-[var(--fg)]"
            >
              {text}
            </span>
            {selected && !ghost && onRemoveEdge && (
              <button
                type="button"
                aria-label={messages.edge.remove}
                title={messages.edge.remove}
                onClick={() => onRemoveEdge(id)}
                className="flex size-4 items-center justify-center rounded-full border border-[var(--control-border)] bg-[var(--surface-2)] text-[var(--fg)]"
              >
                <X aria-hidden="true" size={10} />
              </button>
            )}
          </div>
        </EdgeLabelRenderer>
      )}
    </g>
  );
}

/** The line dragged while connecting: same bezier, accent and dashed. */
export function ConnectionLine({
  fromX,
  fromY,
  toX,
  toY,
  fromPosition,
  toPosition,
}: ConnectionLineComponentProps) {
  const [path] = getBezierPath({
    sourceX: fromX,
    sourceY: fromY,
    sourcePosition: fromPosition,
    targetX: toX,
    targetY: toY,
    targetPosition: toPosition,
    curvature: CURVATURE,
  });
  return (
    <path
      d={path}
      fill="none"
      stroke="var(--accent)"
      strokeWidth={2}
      strokeDasharray="6 4"
      strokeLinecap="round"
    />
  );
}
