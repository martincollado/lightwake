// SPDX-License-Identifier: AGPL-3.0-or-later
// The typing reveal (ADR-052): when an agent writes the text of a card, the new text appears as if it
// were typed (at most 1.2 s) with «Escrito por Claude (de Lucía)». Only for the text of node cards.
import { useLayoutEffect, useRef, useState } from "react";
import { useCanvasUi } from "./context";

/** A data event of an agent reached the page at `at` (wall clock, ms). */
export interface AgentWrite {
  at: number;
  name: string;
  behalf: string | null;
}

/** The text change that follows an agent event must show up within this window to count as its. */
export const WRITE_WINDOW_MS = 15_000;
/** The reveal never lasts longer than this. */
export const TYPING_MAX_MS = 1200;
/** How long «Escrito por …» stays under the card. */
export const WRITTEN_BY_MS = 6000;

export const typingDuration = (length: number) => Math.min(TYPING_MAX_MS, length * 30);

/** How much of `text` is shown `elapsed` ms into a reveal of `total` ms (whole characters). */
export function typedPrefix(text: string, elapsed: number, total: number): string {
  const chars = Array.from(text);
  if (total <= 0 || elapsed >= total) return text;
  return chars.slice(0, Math.floor((chars.length * Math.max(0, elapsed)) / total)).join("");
}

/** Whether a change of text is an agent's: an agent event arrived recently, and the text did change. */
export function isAgentChange(
  prev: string,
  next: string,
  write: AgentWrite | null | undefined,
  now: number,
): boolean {
  return (
    Boolean(write) && prev !== next && next !== "" && now - (write?.at ?? 0) <= WRITE_WINDOW_MS
  );
}

const reducedMotion = () =>
  typeof window === "undefined" ||
  typeof window.matchMedia !== "function" ||
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** `shown` is what to paint; `by` is set while the attribution should be visible. */
export function useAgentTyping(text: string): { shown: string; by: AgentWrite | null } {
  const { agentWrite } = useCanvasUi();
  const prev = useRef(text);
  const [run, setRun] = useState<{ start: number; total: number } | null>(null);
  const [by, setBy] = useState<AgentWrite | null>(null);
  const [, frame] = useState(0);

  useLayoutEffect(() => {
    const before = prev.current;
    prev.current = text;
    if (!isAgentChange(before, text, agentWrite, Date.now())) return;
    setBy(agentWrite ?? null);
    if (reducedMotion()) {
      setRun(null);
      return;
    }
    setRun({ start: Date.now(), total: typingDuration(Array.from(text).length) });
  }, [text, agentWrite]);

  useLayoutEffect(() => {
    if (!run) return;
    const t = setInterval(() => {
      if (Date.now() - run.start >= run.total) {
        clearInterval(t);
        setRun(null);
      } else frame((n) => n + 1);
    }, 40);
    return () => clearInterval(t);
  }, [run]);

  useLayoutEffect(() => {
    if (!by) return;
    const t = setTimeout(() => setBy(null), WRITTEN_BY_MS);
    return () => clearTimeout(t);
  }, [by]);

  const shown = run ? typedPrefix(text, Date.now() - run.start, run.total) : text;
  return { shown, by };
}
