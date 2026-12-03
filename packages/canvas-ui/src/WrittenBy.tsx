// SPDX-License-Identifier: AGPL-3.0-or-later
import { Sparkles } from "lucide-react";
import type { AgentWrite } from "./agentWrite";
import { useCanvasUi } from "./context";
import { format } from "./i18n";

/** «Escrito por Claude (de Lucía)», on the top edge of a card whose text an agent just wrote. */
export function WrittenBy({ by }: { by: AgentWrite | null }) {
  const { messages } = useCanvasUi();
  if (!by) return null;
  const m = messages.agent;
  return (
    <span
      role="status"
      data-testid="agent-written-by"
      className="pointer-events-none absolute -top-6 right-0 z-10 inline-flex h-5 items-center gap-1 rounded-full bg-[var(--surface)] px-2 text-[10px] font-semibold whitespace-nowrap text-[var(--fg-muted)]"
      style={{ border: "1px solid var(--border)" }}
    >
      <Sparkles size={10} aria-hidden="true" />
      {by.behalf
        ? format(m.writtenBy, { name: by.name, behalf: by.behalf })
        : format(m.writtenByNoBehalf, { name: by.name })}
    </span>
  );
}
