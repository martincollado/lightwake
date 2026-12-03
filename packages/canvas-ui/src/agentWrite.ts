// SPDX-License-Identifier: AGPL-3.0-or-later
// The typing reveal (ADR-052): when an agent writes the text of a card, the new text appears as if it
// were typed (at most 1.2 s) with «Escrito por Claude (de Lucía)». Only for the text of node cards.
import { useLayoutEffect, useRef, useState } from "react";
import { eventTouches } from "./agents";
import { useCanvasUi } from "./context";

/** A data event of an agent reached the page at `at` (wall clock, ms). */
export interface AgentWrite {
  at: number;
  name: string;
  behalf: string | null;
  /** The rows or nodes the event names; null when it names the whole kind. */
  ids: string[] | null;
}

/** The text change that follows an agent event must show up within this window to count as its. */
export const WRITE_WINDOW_MS = 5000;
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

/**
 * The agent event that explains a change of text, or null: the text did change, an agent event
 * arrived a moment ago and it names this node (or its row), so a person's own edit is never signed.
 */
export function agentChange(
  prev: string,
  next: string,
  writes: readonly AgentWrite[] | null | undefined,
  now: number,
  node?: { id: string; ref?: string | null },
): AgentWrite | null {
  if (prev === next || next === "") return null;
  const hits = (writes ?? []).filter(
    (w) => now - w.at <= WRITE_WINDOW_MS && eventTouches(w.ids, node),
  );
  return hits.reduce<AgentWrite | null>((best, w) => (!best || w.at >= best.at ? w : best), null);
}

const reducedMotion = () =>
  typeof window === "undefined" ||
  typeof window.matchMedia !== "function" ||
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** `shown` is what to paint; `by` is set while the attribution should be visible. */
export function useAgentTyping(
  text: string,
  node?: { id: string; ref?: string | null },
): { shown: string; by: AgentWrite | null } {
  const { agentWrites } = useCanvasUi();
  const prev = useRef(text);
  const [run, setRun] = useState<{ start: number; total: number } | null>(null);
  const [by, setBy] = useState<AgentWrite | null>(null);
  const [, frame] = useState(0);

  useLayoutEffect(() => {
    const before = prev.current;
    prev.current = text;
    const write = agentChange(before, text, agentWrites, Date.now(), node);
    if (!write) return;
    setBy(write);
    if (reducedMotion()) {
      setRun(null);
      return;
    }
    setRun({ start: Date.now(), total: typingDuration(Array.from(text).length) });
  }, [text, agentWrites, node?.id, node?.ref]);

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
