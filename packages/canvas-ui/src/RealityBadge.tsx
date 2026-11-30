// SPDX-License-Identifier: AGPL-3.0-or-later
import { CircleAlert, CircleCheck, KeyRound, Repeat } from "lucide-react";
import { useCanvasUi } from "./context";
import type { Reality } from "./types";

export const REALITY_COLOR: Record<Reality, string> = {
  safe: "var(--ok)",
  permit: "var(--info)",
  to_check: "var(--warn)",
  changed: "var(--fg-muted)",
};

const ICON = {
  safe: CircleCheck,
  permit: KeyRound,
  to_check: CircleAlert,
  changed: Repeat,
} as const;

/** DESIGN.md §6: state by shape, never by colour alone (icon + label + colour). */
export function RealityBadge({ reality }: { reality: Reality }) {
  const { messages } = useCanvasUi();
  const Icon = ICON[reality];
  const color = REALITY_COLOR[reality];
  return (
    <span
      data-testid="reality-badge"
      data-reality={reality}
      className="inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 font-[family-name:var(--font-mono)] text-[10px] leading-none tracking-[1.5px] whitespace-nowrap"
      style={{ color, borderColor: color }}
    >
      <Icon aria-hidden="true" size={12} />
      {messages.reality[reality]}
    </span>
  );
}
