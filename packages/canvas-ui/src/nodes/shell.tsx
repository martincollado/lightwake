// SPDX-License-Identifier: AGPL-3.0-or-later
import { Handle, type Node, type NodeProps, Position } from "@xyflow/react";
import type { CSSProperties, ReactNode } from "react";
import { useCanvasUi } from "../context";
import { handleId } from "../edges/geometry";
import type { CanvasNode } from "../types";

/** React Flow node data: the canvas node as the API returned it. */
export type RjNode = Node<{ node: CanvasNode }>;
export type RjNodeProps = NodeProps<RjNode>;

export interface ShellProps {
  proposal: string | null;
  selected?: boolean;
  /** Dashed border (part groups). Ghosts are always dashed. */
  dashed?: boolean;
  className?: string;
  testId?: string;
  /** Inline style (a sketch sets its colour variables here). */
  style?: CSSProperties;
  children: ReactNode;
}

/**
 * Common card frame. A node with `proposal != null` is a ghost: dashed accent border,
 * accent-soft fill and a PROPOSAL label (DESIGN.md §8b).
 */
export function NodeShell({
  proposal,
  selected,
  dashed,
  className = "",
  testId,
  style,
  children,
}: ShellProps) {
  const { messages } = useCanvasUi();
  const ghost = proposal != null;
  const border = ghost
    ? "border-dashed border-[var(--accent)] bg-[color-mix(in_srgb,var(--accent-soft)_55%,transparent)]"
    : selected
      ? "border-[var(--accent)] bg-[var(--surface)] ring-1 ring-[var(--accent)]"
      : dashed
        ? "border-dashed border-[var(--control-border)] bg-[var(--surface)]"
        : "border-[var(--border)] bg-[var(--surface)]";
  return (
    <div
      data-testid={testId}
      data-ghost={ghost ? "true" : undefined}
      data-selected={selected ? "true" : undefined}
      style={style}
      className={`relative rounded-[var(--radius)] border text-[var(--fg)] ${border} ${className}`}
    >
      {ghost && (
        <span
          data-testid="proposal-label"
          className="absolute -top-2.5 left-2 rounded-[var(--radius-sm)] bg-[var(--accent)] px-1.5 py-0.5 font-[family-name:var(--font-mono)] text-[9px] leading-none tracking-[1.5px] text-[var(--bg)]"
        >
          {messages.node.proposal}
        </span>
      )}
      {children}
    </div>
  );
}

export function Handles() {
  return (
    <>
      {[Position.Left, Position.Right, Position.Top, Position.Bottom].map((pos) => (
        <Handle key={`t-${pos}`} id={handleId(pos)} type="target" position={pos} />
      ))}
      {[Position.Left, Position.Right, Position.Top, Position.Bottom].map((pos) => (
        <Handle key={`s-${pos}`} id={handleId(pos)} type="source" position={pos} />
      ))}
    </>
  );
}

export function MonoLabel({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={`font-[family-name:var(--font-mono)] text-[10px] uppercase tracking-[1.5px] text-[var(--fg-muted)] ${className}`}
    >
      {children}
    </span>
  );
}
