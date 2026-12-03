// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";
import {
  ACTIVITY_LOG_MAX,
  AGENT_IDLE_MS,
  agentPeers,
  agoOf,
  centroid,
  fallbackPoint,
  isAgentIdle,
  isAgentPeer,
  isReadTool,
  pushAction,
  recordActivity,
  stripAgent,
} from "../src/agents";
import { isAgentChange, typedPrefix, typingDuration, WRITE_WINDOW_MS } from "../src/agentWrite";
import type { CanvasAgent, CanvasPeer } from "../src/types";

const person = (id: string): CanvasPeer => ({
  id,
  user: `u-${id}`,
  name: id,
  image: null,
  color: 0,
  cursor: null,
  selection: [],
  viewport: null,
});
const agent = (id: string, over: Partial<CanvasAgent> = {}): CanvasPeer => ({
  ...person(id),
  user: "u-lucia",
  name: "Claude",
  agent: {
    behalf: "Lucía Ferrer",
    updatedAt: 1000,
    activity: { status: "working", tool: "move_shots", label: "Moving 3 shots", targets: ["a"] },
    ...over,
  },
});

describe("agent detection", () => {
  it("tells agents from people, once each, in order", () => {
    const peers = [person("p1"), agent("agent:1:s"), agent("agent:1:s"), agent("agent:2:s")];
    expect(peers.map(isAgentPeer)).toEqual([false, true, true, true]);
    expect(agentPeers(peers).map((p) => p.id)).toEqual(["agent:1:s", "agent:2:s"]);
  });

  it("an agent that acts for a person present is still its own entry", () => {
    const peers = [{ ...person("p1"), user: "u-lucia" }, agent("agent:1:s")];
    expect(agentPeers(peers)).toHaveLength(1);
  });
});

describe("centroid", () => {
  const boxes: Record<string, { x: number; y: number; w: number; h: number }> = {
    a: { x: 0, y: 0, w: 100, h: 100 },
    b: { x: 200, y: 100, w: 100, h: 100 },
  };
  const box = (id: string) => boxes[id] ?? null;

  it("is the mean of the centres of the nodes it touches", () => {
    expect(centroid(["a", "b"], box)).toEqual({ x: 150, y: 100 });
  });
  it("counts a node once and ignores ids that are not on the board", () => {
    expect(centroid(["a", "a", "gone"], box)).toEqual({ x: 50, y: 50 });
  });
  it("is null with no targets on the board, so the cursor stays where it was", () => {
    expect(centroid([], box)).toBeNull();
    expect(centroid(["gone"], box)).toBeNull();
  });
  it("waits at the top-right corner of the content when it has never pointed anywhere", () => {
    expect(fallbackPoint(Object.values(boxes))).toEqual({ x: 300, y: 0 });
    expect(fallbackPoint([])).toBeNull();
  });
});

describe("idle after 30 s", () => {
  const working = agent("x").agent as CanvasAgent;
  it("is working until the 30th second without a beacon", () => {
    expect(isAgentIdle(working, 1000 + AGENT_IDLE_MS - 1)).toBe(false);
    expect(isAgentIdle(working, 1000 + AGENT_IDLE_MS)).toBe(true);
  });
  it("is idle when it says so, and when it never said anything", () => {
    const a = { ...working, activity: { ...working.activity!, status: "idle" as const } };
    expect(isAgentIdle(a, 1001)).toBe(true);
    expect(isAgentIdle({ ...working, activity: null }, 1001)).toBe(true);
  });
  it("reads a tool that only looks as a read", () => {
    expect(isReadTool("get_project")).toBe(true);
    expect(isReadTool("check_permissions")).toBe(true);
    expect(isReadTool("move_shots")).toBe(false);
  });
  it("says «ahora», seconds and minutes", () => {
    expect(agoOf(2000, 1000)).toEqual({ kind: "now" });
    expect(agoOf(13_000, 1000)).toEqual({ kind: "seconds", n: 12 });
    expect(agoOf(1000 + 150_000, 1000)).toEqual({ kind: "minutes", n: 2 });
  });
});

describe("activity strip ring buffer", () => {
  const e = (label: string, at = 1) => ({ label, tool: "t", at });

  it("keeps the last 5, newest first", () => {
    let log: ReturnType<typeof pushAction> = [];
    for (let i = 1; i <= 8; i++) log = pushAction(log, e(`action ${i}`, i));
    expect(ACTIVITY_LOG_MAX).toBe(5);
    expect(log.map((x) => x.label)).toEqual([
      "action 8",
      "action 7",
      "action 6",
      "action 5",
      "action 4",
    ]);
  });
  it("the same sentence twice in a row is one action seen again", () => {
    const log = pushAction(pushAction([], e("Reading", 1)), e("Reading", 9));
    expect(log).toEqual([{ label: "Reading", tool: "t", at: 9 }]);
  });
  it("only a working beacon with a sentence is an action", () => {
    const a = agent("x").agent as CanvasAgent;
    expect(recordActivity([], a)).toHaveLength(1);
    expect(recordActivity([], { ...a, activity: { ...a.activity!, status: "idle" } })).toEqual([]);
    expect(recordActivity([], { ...a, activity: null })).toEqual([]);
  });
  it("shows the followed agent, else the one heard last", () => {
    const peers = agentPeers([
      agent("agent:1:s", { updatedAt: 5 }),
      agent("agent:2:s", { updatedAt: 9 }),
    ]);
    expect(stripAgent(peers, null)?.id).toBe("agent:2:s");
    expect(stripAgent(peers, "agent:1:s")?.id).toBe("agent:1:s");
    expect(stripAgent([], null)).toBeNull();
  });
});

describe("typing reveal rules", () => {
  it("never lasts more than 1.2 s", () => {
    expect(typingDuration(10)).toBe(300);
    expect(typingDuration(10_000)).toBe(1200);
  });
  it("reveals a growing prefix and ends on the whole text", () => {
    expect(typedPrefix("abcd", 0, 400)).toBe("");
    expect(typedPrefix("abcd", 200, 400)).toBe("ab");
    expect(typedPrefix("abcd", 400, 400)).toBe("abcd");
  });
  it("only a change that follows a recent agent event counts", () => {
    const write = { at: 1000, name: "Claude", behalf: "Lucía" };
    expect(isAgentChange("old", "new", write, 2000)).toBe(true);
    expect(isAgentChange("same", "same", write, 2000)).toBe(false);
    expect(isAgentChange("old", "new", null, 2000)).toBe(false);
    expect(isAgentChange("old", "new", write, 1000 + WRITE_WINDOW_MS + 1)).toBe(false);
  });
});
