// SPDX-License-Identifier: AGPL-3.0-or-later
import { Position } from "@xyflow/react";
import { describe, expect, it } from "vitest";
import {
  chooseSides,
  isImpliedSequence,
  isStraightHop,
  offsetPoint,
  parallelOffsets,
} from "../src/edges/geometry";
import { edgeVisual, REFERENCE_PURPLE } from "../src/edges/visual";
import { catalogues } from "../src/i18n";
import type { EdgeKind } from "../src/types";

const box = (x: number, y: number) => ({ x, y, width: 220, height: 190 });

describe("chooseSides", () => {
  it("goes right to left when the target is to the right", () => {
    expect(chooseSides(box(0, 0), box(300, 40))).toEqual({
      source: Position.Right,
      target: Position.Left,
    });
  });
  it("hops left when the target is a neighbour behind in the same row (no loop)", () => {
    expect(chooseSides(box(250, 0), box(0, 0))).toEqual({
      source: Position.Left,
      target: Position.Right,
    });
  });
  it("stays horizontal for a neighbour slightly offset vertically", () => {
    expect(chooseSides(box(0, 0), box(250, 120))).toEqual({
      source: Position.Right,
      target: Position.Left,
    });
  });
  it("goes vertical when the boxes overlap horizontally", () => {
    expect(chooseSides(box(0, 300), box(150, 0))).toEqual({
      source: Position.Top,
      target: Position.Bottom,
    });
  });
  it("uses bottom to top when the target is below and not to the right", () => {
    expect(chooseSides(box(0, 0), box(50, 300))).toEqual({
      source: Position.Bottom,
      target: Position.Top,
    });
  });
  it("uses top to bottom when the target is behind and above", () => {
    expect(chooseSides(box(300, 300), box(0, 0))).toEqual({
      source: Position.Top,
      target: Position.Bottom,
    });
  });
});

describe("parallelOffsets", () => {
  it("gives single edges no offset", () => {
    expect(parallelOffsets([{ id: "a", source: "1", target: "2" }])).toEqual({});
  });
  it("separates two edges of the same pair by 12px, in either direction", () => {
    const o = parallelOffsets([
      { id: "a", source: "1", target: "2" },
      { id: "b", source: "2", target: "1" },
    ]);
    expect(o.a).toBe(-6);
    expect(o.b).toBe(6);
    expect((o.b ?? 0) - (o.a ?? 0)).toBe(12);
  });
  it("centres three edges", () => {
    const o = parallelOffsets(["a", "b", "c"].map((id) => ({ id, source: "1", target: "2" })));
    expect([o.a, o.b, o.c]).toEqual([-12, 0, 12]);
  });
});

describe("offsetPoint", () => {
  it("shifts perpendicular to the side", () => {
    expect(offsetPoint(10, 10, Position.Right, 6)).toEqual({ x: 10, y: 16 });
    expect(offsetPoint(10, 10, Position.Top, 6)).toEqual({ x: 16, y: 10 });
  });
});

describe("edgeVisual", () => {
  it("colours and dashes per kind, from tokens", () => {
    expect(edgeVisual("sequence")).toMatchObject({ stroke: "var(--fg-muted)", dash: undefined });
    expect(edgeVisual("free")).toMatchObject({ stroke: "var(--control-border)" });
    expect(edgeVisual("inspires")).toMatchObject({ stroke: "var(--info)", dash: "6 4" });
    expect(edgeVisual("reference")).toMatchObject({ stroke: REFERENCE_PURPLE, dash: "2 4" });
    expect(edgeVisual("alternative")).toMatchObject({ stroke: "var(--fg-muted)", dash: "1 5" });
  });
  it("puts the chevron only on sequence, free and inspires", () => {
    const kinds: EdgeKind[] = ["sequence", "free", "inspires", "reference", "alternative"];
    expect(kinds.filter((k) => edgeVisual(k).arrow)).toEqual(["sequence", "free", "inspires"]);
  });
  it("is 1.5px at rest and 2.5px when active", () => {
    expect(edgeVisual("free").width).toBe(1.5);
    expect(edgeVisual("free", { active: true }).width).toBe(2.5);
  });
  it("ghost edges are accent, dashed 6/4, animated and 60% opaque", () => {
    expect(edgeVisual("reference", { ghost: true })).toMatchObject({
      stroke: "var(--accent)",
      dash: "6 4",
      animated: true,
      opacity: 0.6,
    });
  });
  it("focus turns edges accent and dims the rest to 25%", () => {
    expect(edgeVisual("sequence", { focused: true }).stroke).toBe("var(--accent)");
    expect(edgeVisual("sequence", { dimmed: true }).opacity).toBe(0.25);
  });
  it("only the reference purple is a raw hex", () => {
    for (const k of ["sequence", "free", "inspires", "reference", "alternative"] as EdgeKind[]) {
      const { stroke } = edgeVisual(k);
      expect(stroke.startsWith("#") ? stroke : "var").toMatch(/^(var|#B48CFF)$/);
    }
  });
});

describe("edge i18n", () => {
  it("names every kind in both locales", () => {
    for (const cat of Object.values(catalogues)) {
      for (const k of ["free", "sequence", "inspires", "alternative", "reference"] as EdgeKind[]) {
        expect(cat.edge[k]).toBeTruthy();
      }
    }
  });
});

describe("implied sequence and straight hops", () => {
  it("hides sequence between neighbours of the same row only", () => {
    expect(isImpliedSequence("sequence", box(0, 0), box(250, 0))).toBe(true);
    expect(isImpliedSequence("sequence", box(0, 0), box(600, 0))).toBe(false);
    expect(isImpliedSequence("sequence", box(0, 0), box(250, 300))).toBe(false);
    expect(isImpliedSequence("free", box(0, 0), box(250, 0))).toBe(false);
  });
  it("draws facing sides at the same height as a straight hop", () => {
    expect(isStraightHop(Position.Right, Position.Left, 100, 106)).toBe(true);
    expect(isStraightHop(Position.Left, Position.Right, 100, 94)).toBe(true);
    expect(isStraightHop(Position.Right, Position.Left, 100, 180)).toBe(false);
    expect(isStraightHop(Position.Bottom, Position.Top, 100, 100)).toBe(false);
  });
});
