// SPDX-License-Identifier: AGPL-3.0-or-later
// Live agents on the board (ADR-052, Pen frames E101a–d): their cursor with «Claude · de Lucía» and
// what they do, the halo on the nodes they touch, and the strip with their last five actions. The
// colour is the one of the person they act for. Text from the wire is always painted as text.
import { useViewportStore, ViewportPortal } from "@xyflow/react";
import {
  BookOpen,
  ChevronDown,
  ChevronUp,
  LoaderCircle,
  type LucideIcon,
  Pause,
  Sparkles,
} from "lucide-react";
import { type CSSProperties, useEffect, useRef, useState } from "react";
import {
  type ActionEntry,
  type AgentPeer,
  type Ago,
  agoOf,
  centroid,
  fallbackPoint,
  isAgentIdle,
  isReadTool,
  recordActivity,
  SLIDE_MS,
  stripAgent,
} from "./agents";
import { format, type Messages } from "./i18n";
import { firstName, presenceColor } from "./Presence";

type Box = { x: number; y: number; w: number; h: number };
type BoxOf = (id: string) => Box | null;

/** Ticks once a second while `active`, so «hace 12 s» and the 30 s idle rule move without a beacon. */
export function useClock(active: boolean, ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [active, ms]);
  return now;
}

export function agoText(ago: Ago, m: Messages["agent"]): string {
  if (ago.kind === "now") return m.now;
  return format(ago.kind === "seconds" ? m.secondsAgo : m.minutesAgo, { n: ago.n });
}

/** The «Claude · de Lucía» of the filled pill. */
export function agentByline(p: AgentPeer, m: Messages["agent"]): string {
  return p.agent.behalf
    ? format(m.byline, { name: p.name, behalf: firstName(p.agent.behalf) })
    : p.name;
}

/** The icon of what an agent does: a spinner when it works, a book when it reads, a pause when idle. */
function activityIcon(p: AgentPeer, idle: boolean): { Icon: LucideIcon; spin: boolean } {
  if (idle) return { Icon: Pause, spin: false };
  if (isReadTool(p.agent.activity?.tool ?? "")) return { Icon: BookOpen, spin: false };
  return { Icon: LoaderCircle, spin: true };
}

function ArrowCursor({ color, label }: { color: string; label: string }) {
  return (
    <svg
      width="14"
      height="20"
      viewBox="0 0 14 20"
      role="img"
      aria-label={label}
      style={{ display: "block", color }}
    >
      <path
        d="M1 1 L1 16 L4.6 12.8 L7.4 19 L9.8 18 L7 11.8 L12.6 11.8 Z"
        fill="currentColor"
        stroke="var(--bg)"
        strokeWidth="1.2"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/**
 * Each agent's pointer: not a real mouse but the centre of the nodes it touches, reached by sliding
 * for at most SLIDE_MS (a jump with reduced motion). Without targets it stays where it was, or waits
 * at the top-right corner of the content.
 */
export function AgentCursors({
  agents,
  box,
  rects,
  messages,
  animate,
  now,
}: {
  agents: readonly AgentPeer[];
  box: BoxOf;
  rects: readonly Box[];
  messages: Messages;
  animate: boolean;
  now: number;
}) {
  const tx = useViewportStore((s) => s.transform[0]);
  const ty = useViewportStore((s) => s.transform[1]);
  const zoom = useViewportStore((s) => s.transform[2]) || 1;
  const width = useViewportStore((s) => s.width);
  const height = useViewportStore((s) => s.height);
  const last = useRef(new Map<string, { x: number; y: number }>());
  const m = messages.agent;
  return (
    <ViewportPortal>
      {agents.map((p) => {
        const here = centroid(p.agent.activity?.targets ?? [], box);
        const at = here ?? last.current.get(p.id) ?? fallbackPoint(rects);
        if (!at) return null;
        if (here) last.current.set(p.id, here);
        let { x, y } = at;
        if (width > 0 && height > 0) {
          const sx = Math.min(Math.max(x * zoom + tx, 0), width - 160);
          const sy = Math.min(Math.max(y * zoom + ty, 0), height - 70);
          x = (sx - tx) / zoom;
          y = (sy - ty) / zoom;
        }
        const idle = isAgentIdle(p.agent, now);
        const color = presenceColor(p);
        const { Icon, spin } = activityIcon(p, idle);
        // an agent that has not said anything yet has no «hace …» to count from
        const label = idle
          ? p.agent.updatedAt > 0
            ? format(m.idleLabel, { ago: agoText(agoOf(now, p.agent.updatedAt), m) })
            : m.idle
          : (p.agent.activity?.label ?? "");
        return (
          <div
            key={p.id}
            data-testid="agent-cursor"
            data-peer={p.id}
            data-idle={idle ? "true" : "false"}
            style={
              {
                position: "absolute",
                left: 0,
                top: 0,
                transform: `translate(${x}px, ${y}px) scale(${1 / zoom})`,
                transformOrigin: "0 0",
                transition: animate ? `transform ${SLIDE_MS}ms ease` : "none",
                opacity: idle ? 0.6 : 1,
                pointerEvents: "none",
                zIndex: 1000,
              } as CSSProperties
            }
          >
            <ArrowCursor
              color={color}
              label={
                p.agent.behalf
                  ? format(m.cursorOf, { name: p.name, behalf: firstName(p.agent.behalf) })
                  : format(messages.presence.cursorOf, { name: p.name })
              }
            />
            <div
              style={{
                marginTop: -4,
                marginLeft: 10,
                display: "grid",
                gap: 4,
                justifyItems: "start",
              }}
            >
              <span
                data-testid="agent-byline"
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                  height: 20,
                  padding: "0 8px",
                  borderRadius: 10,
                  whiteSpace: "nowrap",
                  background: color,
                  color: "var(--presence-fg)",
                  fontFamily: "var(--font-text)",
                  fontSize: 11,
                  fontWeight: 600,
                }}
              >
                <Sparkles size={12} aria-hidden="true" />
                {agentByline(p, m)}
              </span>
              {label ? (
                <span
                  data-testid="agent-action"
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    maxWidth: 260,
                    height: 24,
                    padding: "0 10px",
                    borderRadius: 12,
                    background: "var(--surface)",
                    border: `1px solid ${idle ? "var(--border)" : color}`,
                    color: idle ? "var(--fg-muted)" : "var(--fg)",
                    fontFamily: "var(--font-text)",
                    fontSize: 11,
                    whiteSpace: "nowrap",
                  }}
                >
                  <Icon
                    size={12}
                    aria-hidden="true"
                    className={spin ? "motion-safe:animate-spin" : undefined}
                  />
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{label}</span>
                </span>
              ) : null}
            </div>
          </div>
        );
      })}
    </ViewportPortal>
  );
}

/** A 2 px border in the agent's colour and a soft glow on every node it touches, while it works. */
export function AgentHalos({
  agents,
  box,
  now,
}: {
  agents: readonly AgentPeer[];
  box: BoxOf;
  now: number;
}) {
  const zoom = useViewportStore((s) => s.transform[2]) || 1;
  return (
    <ViewportPortal>
      {agents.flatMap((p) => {
        if (isAgentIdle(p.agent, now)) return [];
        const color = presenceColor(p);
        return [...new Set(p.agent.activity?.targets ?? [])].map((id) => {
          const b = box(id);
          if (!b) return null;
          return (
            <div
              key={`${p.id}:${id}`}
              data-testid="agent-halo"
              data-peer={p.id}
              data-node={id}
              aria-hidden="true"
              style={{
                position: "absolute",
                left: b.x,
                top: b.y,
                width: b.w,
                height: b.h,
                borderRadius: "var(--radius)",
                boxShadow: `0 0 0 ${2 / zoom}px ${color}, 0 0 ${28 / zoom}px color-mix(in srgb, ${color} 35%, transparent)`,
                pointerEvents: "none",
                zIndex: 800,
              }}
            />
          );
        });
      })}
    </ViewportPortal>
  );
}

/** The last actions of each agent, built from the beacons that reach this page (newest first). */
export function useActionLogs(agents: readonly AgentPeer[]): Map<string, ActionEntry[]> {
  const logs = useRef(new Map<string, ActionEntry[]>());
  const seen = new Set<string>();
  for (const p of agents) {
    seen.add(p.id);
    logs.current.set(p.id, recordActivity(logs.current.get(p.id) ?? [], p.agent));
  }
  for (const id of [...logs.current.keys()]) if (!seen.has(id)) logs.current.delete(id);
  return logs.current;
}

/** «Lo que está haciendo Claude»: bottom-left, collapsible, with the current action in its colour. */
export function AgentActivityStrip({
  agents,
  logs,
  followKey,
  messages,
  now,
  left,
  bottom,
}: {
  agents: readonly AgentPeer[];
  logs: Map<string, ActionEntry[]>;
  followKey: string | null | undefined;
  messages: Messages;
  now: number;
  left: number;
  bottom: number;
}) {
  const [open, setOpen] = useState(true);
  const agent = stripAgent(agents, followKey);
  if (!agent) return null;
  const m = messages.agent;
  const color = presenceColor(agent);
  const idle = isAgentIdle(agent.agent, now);
  const log = logs.get(agent.id) ?? [];
  return (
    <section
      data-testid="agent-strip"
      aria-label={format(m.stripTitle, { name: agent.name })}
      className="absolute z-20 w-[260px] rounded-[var(--radius)] border border-[var(--border)] bg-[var(--surface)] text-[12px] text-[var(--fg)]"
      style={{ left, bottom }}
    >
      <button
        type="button"
        aria-expanded={open}
        title={m.stripToggle}
        onClick={() => setOpen((v) => !v)}
        className="flex h-9 w-full items-center gap-2 px-3 text-left font-semibold"
      >
        <span
          aria-hidden="true"
          className="flex size-5 shrink-0 items-center justify-center rounded-[6px]"
          style={{ background: color, color: "var(--presence-fg)" }}
        >
          <Sparkles size={12} />
        </span>
        <span className="min-w-0 flex-1 truncate">
          {format(m.stripTitle, { name: agent.name })}
        </span>
        {open ? (
          <ChevronDown size={14} aria-hidden="true" />
        ) : (
          <ChevronUp size={14} aria-hidden="true" />
        )}
      </button>
      {open ? (
        <ul className="m-0 flex list-none flex-col gap-0.5 p-1 pt-0">
          {log.map((entry, i) => {
            const current = i === 0 && !idle;
            const { Icon, spin } = current
              ? activityIcon(agent, false)
              : { Icon: isReadTool(entry.tool) ? BookOpen : Sparkles, spin: false };
            return (
              <li
                key={`${entry.label}:${i}`}
                data-testid="agent-strip-item"
                data-current={current ? "true" : undefined}
                className="flex items-center gap-2 rounded-[6px] px-2 py-1"
                style={
                  current
                    ? {
                        background: `color-mix(in srgb, ${color} 14%, transparent)`,
                        boxShadow: `inset 2px 0 0 ${color}`,
                      }
                    : { color: "var(--fg-muted)" }
                }
              >
                <Icon
                  size={12}
                  aria-hidden="true"
                  className={spin ? "shrink-0 motion-safe:animate-spin" : "shrink-0"}
                  style={current ? { color } : undefined}
                />
                <span
                  className="min-w-0 flex-1 truncate"
                  style={current ? { color: "var(--fg)" } : undefined}
                >
                  {entry.label}
                </span>
                <span className="shrink-0 text-[10px] tabular-nums">
                  {agoText(agoOf(now, entry.at), m)}
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}
