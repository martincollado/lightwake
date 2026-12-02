// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";
import {
  applyChange,
  diffSketch,
  emptySketch,
  inDrawOrder,
  MAX_STROKES,
  parseSketch,
  type SketchContent,
  type Stroke,
  strokeOpacity,
  strokePath,
} from "../src/sketch/model";
import {
  deleteSelection,
  eraseAreaAt,
  lassoSelect,
  moveSelection,
  recolorSelection,
  selectionBox,
  shapePoints,
  toolOf,
  widthOf,
} from "../src/sketch/tools";

const line = (y: number, extra: Partial<Stroke> = {}): Stroke => ({
  c: "fg",
  w: 6,
  p: [100, y, 50, 200, y, 50, 300, y, 50],
  ...extra,
});
const withStrokes = (strokes: Stroke[]): SketchContent => ({ ...emptySketch(), strokes });

describe("the tool of a stroke", () => {
  it("is read and kept, and the pen stores none", () => {
    const read = parseSketch({
      v: 1,
      h: 750,
      strokes: [
        { c: "fg", w: 24, p: [1, 2, 50], t: "highlighter" },
        { c: "fg", w: 6, p: [1, 2, 50] },
      ],
    });
    expect(read?.strokes[0]?.t).toBe("highlighter");
    expect(read?.strokes[1]).not.toHaveProperty("t");
    expect(toolOf("pen")).toBeUndefined();
    expect(toolOf("marker")).toBe("marker");
  });

  it("keeps a tool it does not know (it is part of the stroke's value)", () => {
    const read = parseSketch({
      v: 1,
      h: 750,
      strokes: [{ c: "fg", w: 6, p: [1, 2, 50], t: "crayon" }],
    });
    expect(read?.strokes[0]?.t).toBe("crayon");
  });

  it("counts in the merge: same points with another tool is another stroke", () => {
    const base = withStrokes([line(10)]);
    const next = withStrokes([line(10, { t: "marker" })]);
    const change = diffSketch(base, next);
    expect(change.add_strokes).toEqual([line(10, { t: "marker" })]);
    expect(change.remove_strokes).toEqual([line(10)]);
    expect(applyChange(base, change).strokes).toEqual([line(10, { t: "marker" })]);
  });

  it("paints the highlighter first and translucent", () => {
    const hl = line(20, { t: "highlighter" });
    expect(inDrawOrder([line(10), hl, line(30)])).toEqual([hl, line(10), line(30)]);
    expect(strokeOpacity(hl)).toBeLessThan(1);
    expect(strokeOpacity(line(10))).toBe(1);
  });

  it("draws a finger or mouse pen stroke at one even width", () => {
    const flat = strokePath({ c: "fg", w: 6, p: [100, 100, 50, 400, 100, 50] });
    const ys = [...flat.matchAll(/(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)/g)].map((m) => Number(m[2]));
    // the outline of a straight flat stroke stays within half its width of the line
    expect(Math.max(...ys) - Math.min(...ys)).toBeLessThanOrEqual(6.5);
  });

  it("gives each tool its widths", () => {
    expect(widthOf("pen", "medium")).toBe(6);
    expect(widthOf("highlighter", "thick")).toBeLessThanOrEqual(40);
    expect(widthOf("pencil", "thin")).toBeLessThan(widthOf("pencil", "thick"));
  });
});

describe("shapes", () => {
  const ends = (p: number[]) => [p.slice(0, 2), p.slice(-3, -1)];

  it("a rectangle and an ellipse end where they start; a line does not", () => {
    const [a, b] = ends(shapePoints("rect", 100, 100, 300, 200, 5));
    expect(a).toEqual(b);
    const [c, d] = ends(shapePoints("ellipse", 100, 100, 300, 200, 5));
    expect(c).toEqual(d);
    const [e, f] = ends(shapePoints("line", 100, 100, 300, 200, 5));
    expect(e).not.toEqual(f);
  });

  it("a rectangle keeps its corners as points and is dense along its sides", () => {
    const p = shapePoints("rect", 100, 100, 300, 200, 5);
    const pts = new Set<string>();
    for (let i = 0; i < p.length; i += 3) pts.add(`${p[i]},${p[i + 1]}`);
    for (const corner of ["100,100", "300,100", "300,200", "100,200"])
      expect(pts.has(corner)).toBe(true);
    expect(p.length / 3).toBeGreaterThan(20);
  });

  it("an arrow is one stroke that reaches its tip", () => {
    const p = shapePoints("arrow", 100, 100, 300, 100, 5);
    expect(p.length % 3).toBe(0);
    let tip = false;
    for (let i = 0; i < p.length; i += 3) if (p[i] === 300 && p[i + 1] === 100) tip = true;
    expect(tip).toBe(true);
  });
});

describe("the area eraser", () => {
  it("cuts a stroke in two, keeping its ink, width and tool", () => {
    const content = withStrokes([line(100, { t: "marker", c: "info" })]);
    const next = eraseAreaAt(content, 200, 100, 10);
    expect(next?.strokes).toHaveLength(2);
    for (const s of next?.strokes ?? []) {
      expect(s.t).toBe("marker");
      expect(s.c).toBe("info");
      expect(s.w).toBe(6);
      for (let i = 0; i < s.p.length; i += 3)
        expect(Math.abs((s.p[i] as number) - 200)).toBeGreaterThan(10);
    }
  });

  it("cuts a sparse two-point line and keeps its pieces' ends at the circle", () => {
    const content = withStrokes([{ c: "fg", w: 4, p: [100, 100, 50, 900, 100, 50] }]);
    const next = eraseAreaAt(content, 500, 100, 10);
    expect(next?.strokes.map((s) => s.p)).toEqual([
      [100, 100, 50, 488, 100, 50],
      [512, 100, 50, 900, 100, 50],
    ]);
  });

  it("never makes a piece longer than a stroke may be", () => {
    const p: number[] = [];
    for (let i = 0; i < 1500; i++) p.push(i % 2 === 0 ? 100 : 900, 100 + i * 2, 50);
    const next = eraseAreaAt(withStrokes([{ c: "fg", w: 4, p }]), 500, 3000, 10);
    for (const s of next?.strokes ?? []) expect(s.p.length / 3).toBeLessThanOrEqual(1500);
  });

  it("leaves what it does not touch as the same object", () => {
    const content = withStrokes([line(100)]);
    expect(eraseAreaAt(content, 200, 400)).toBe(content);
  });

  it("refuses a cut that would pass the stroke limit", () => {
    const content = withStrokes(Array.from({ length: MAX_STROKES }, (_, i) => line(i)));
    expect(eraseAreaAt(content, 200, 0, 1)).toBeNull();
  });
});

describe("the lasso", () => {
  const square = [50, 50, 350, 50, 350, 150, 50, 150];

  it("takes the strokes mostly inside it and moves them inside the page", () => {
    const content = withStrokes([line(100), line(400)]);
    const sel = lassoSelect(content, square);
    expect(sel.strokes).toEqual([0]);
    const moved = moveSelection(content, sel, 50, 20);
    expect(moved.strokes[0]?.p.slice(0, 2)).toEqual([150, 120]);
    expect(moved.strokes[1]).toBe(content.strokes[1]);
    const far = moveSelection(content, sel, 5000, 0);
    expect(selectionBox(far, sel)?.x).toBeLessThanOrEqual(1000);
    // on the server a move is a remove and an add of the same stroke
    const change = diffSketch(content, moved);
    expect(change.remove_strokes).toEqual([line(100)]);
    expect(change.add_strokes).toHaveLength(1);
  });

  it("recolours and deletes what it holds", () => {
    const content = withStrokes([line(100), line(400)]);
    const sel = lassoSelect(content, square);
    expect(recolorSelection(content, sel, "destructive").strokes[0]?.c).toBe("destructive");
    expect(deleteSelection(content, sel).strokes).toEqual([line(400)]);
  });
});
