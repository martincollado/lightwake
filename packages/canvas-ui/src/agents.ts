// SPDX-License-Identifier: AGPL-3.0-or-later
// Live agents on the board (ADR-052): pure rules, no React. An agent is a peer whose `agent` is set;
// its cursor is not a mouse but the centre of the nodes it touches, it goes idle after 30 s without a
// beacon, and its last five actions are built here from the beacons the host receives.
import type { CanvasAgent, CanvasPeer } from "./types";

/** An agent with no beacon for this long (or with `status: "idle"`) is waiting. */
export const AGENT_IDLE_MS = 30_000;
/** The cursor slides to its new place in at most this long (it jumps with reduced motion). */
export const SLIDE_MS = 600;
/** How many actions the activity strip keeps. */
export const ACTIVITY_LOG_MAX = 5;

export type AgentPeer = CanvasPeer & { agent: CanvasAgent };

export const isAgentPeer = (p: CanvasPeer): p is AgentPeer => Boolean(p.agent);

/** The agents among `peers`, once each, in order of arrival. */
export function agentPeers(peers: readonly CanvasPeer[]): AgentPeer[] {
  const seen = new Set<string>();
  return peers.filter(isAgentPeer).filter((p) => !seen.has(p.id) && Boolean(seen.add(p.id)));
}

/** Waiting: it said so, it never said anything, or it has been quiet for `AGENT_IDLE_MS`. */
export function isAgentIdle(agent: Pick<CanvasAgent, "activity" | "updatedAt">, now: number) {
  const a = agent.activity;
  return !a || a.status === "idle" || now - agent.updatedAt >= AGENT_IDLE_MS;
}

/**
 * A tool that only looks (get, list, read, search, check …): drawn with a book, not a spinner. The wire
 * has no read/write flag, so this goes by the first word of the tool name (`save_view` writes).
 */
export const isReadTool = (tool: string) =>
  /^(read|get|list|search|find|view|inspect|check|describe|show)([._\-\s]|$)/i.test(tool.trim());

/**
 * What an agent's `targets` name is a canvas node id or the id of the domain row the node stands for
 * (a shot's id: `CanvasNode.ref`, ADR-052 «ids de los nodos o filas»). This maps both to the node id.
 */
export function targetIndex(
  nodes: readonly { id: string; ref?: string | null }[],
): Map<string, string> {
  const byRef = new Map<string, string>();
  for (const n of nodes) if (n.ref) byRef.set(n.ref, n.id);
  const out = new Map(byRef);
  for (const n of nodes) out.set(n.id, n.id); // an exact node id wins over a row id
  return out;
}

/** Whether a data event naming `ids` (null: the whole kind) touched this node. */
export function eventTouches(
  ids: readonly string[] | null,
  node: { id: string; ref?: string | null } | undefined,
): boolean {
  if (ids === null) return true;
  return Boolean(node) && (ids.includes(node?.id ?? "") || (!!node?.ref && ids.includes(node.ref)));
}

interface Point {
  x: number;
  y: number;
}
type Box = { x: number; y: number; w: number; h: number };

/** The middle of the nodes it touches (the mean of their centres); null when none is on the board. */
export function centroid(ids: readonly string[], box: (id: string) => Box | null): Point | null {
  let sx = 0;
  let sy = 0;
  let n = 0;
  for (const id of new Set(ids)) {
    const b = box(id);
    if (!b) continue;
    sx += b.x + b.w / 2;
    sy += b.y + b.h / 2;
    n += 1;
  }
  return n === 0 ? null : { x: sx / n, y: sy / n };
}

/** Where an agent with nothing to point at yet waits: the top-right corner of the board's content. */
export function fallbackPoint(rects: readonly Box[]): Point | null {
  if (rects.length === 0) return null;
  let right = -Infinity;
  let top = Infinity;
  for (const r of rects) {
    right = Math.max(right, r.x + r.w);
    top = Math.min(top, r.y);
  }
  return { x: right, y: top };
}

/** One line of the activity strip. */
export interface ActionEntry {
  label: string;
  tool: string;
  /** Wall clock (ms) of the latest beacon that carried it. */
  at: number;
}

/**
 * Adds a beacon to the log: newest first, at most `max` entries. The same sentence twice in a row is
 * one action seen again, so only its time moves.
 */
export function pushAction(
  log: readonly ActionEntry[],
  entry: ActionEntry,
  max = ACTIVITY_LOG_MAX,
): ActionEntry[] {
  const top = log[0];
  if (top && top.label === entry.label && top.tool === entry.tool)
    return [{ ...top, at: entry.at }, ...log.slice(1)];
  return [entry, ...log].slice(0, max);
}

/** The log after a peer update: only a working beacon with a sentence is an action. */
export function recordActivity(log: readonly ActionEntry[], agent: CanvasAgent): ActionEntry[] {
  const a = agent.activity;
  if (!a || a.status !== "working" || !a.label) return [...log];
  return pushAction(log, { label: a.label, tool: a.tool, at: agent.updatedAt });
}

export type Ago = { kind: "now" } | { kind: "seconds"; n: number } | { kind: "minutes"; n: number };

/** «ahora», «hace 12 s», «hace 2 min». */
export function agoOf(now: number, at: number): Ago {
  const s = Math.max(0, Math.round((now - at) / 1000));
  if (s < 3) return { kind: "now" };
  if (s < 60) return { kind: "seconds", n: s };
  return { kind: "minutes", n: Math.floor(s / 60) };
}

/** The agent to show in the strip: the followed one, else the most recently heard. */
export function stripAgent(
  agents: readonly AgentPeer[],
  followKey: string | null | undefined,
): AgentPeer | null {
  if (agents.length === 0) return null;
  const followed = followKey ? agents.find((a) => a.id === followKey) : undefined;
  if (followed) return followed;
  return agents.reduce((best, a) => (a.agent.updatedAt > best.agent.updatedAt ? a : best));
}
