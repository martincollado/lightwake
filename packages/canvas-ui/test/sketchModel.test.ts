// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";
import {
  addStroke,
  emptyHistory,
  emptySketch,
  eraseAt,
  fits,
  hits,
  MAX_POINTS_PER_STROKE,
  MAX_STROKES,
  MAX_TOTAL_POINTS,
  parseSketch,
  pointCount,
  pressureOf,
  pushPoint,
  remember,
  type Stroke,
  strokePath,
  toSpace,
  undo,
} from "../src/sketch/model";

const stroke = (p: number[], c: Stroke["c"] = "fg"): Stroke => ({ c, w: 6, p });
const line = (y: number): Stroke => stroke([100, y, 50, 400, y, 50]);

describe("parseSketch", () => {
  it("reads a stored sketch", () => {
    const s = parseSketch({ v: 1, h: 750, title: "Pier", strokes: [line(10)] });
    expect(s?.title).toBe("Pier");
    expect(s?.strokes).toHaveLength(1);
  });

  it("gives null for anything that is not a version-1 sketch", () => {
    expect(parseSketch(null)).toBeNull();
    expect(parseSketch("text")).toBeNull();
    expect(parseSketch({ text: "a note" })).toBeNull();
    expect(parseSketch({ v: 2, strokes: [] })).toBeNull();
  });

  it("skips bad strokes instead of throwing and falls back to black ink", () => {
    const s = parseSketch({
      v: 1,
      strokes: [{ c: "x", w: 4, p: [1, 2, 3] }, { c: "fg", p: [1, 2] }, { p: "no" }, null],
    });
    expect(s?.strokes).toEqual([{ c: "fg", w: 4, p: [1, 2, 3] }]);
  });

  it("clamps the height and the title", () => {
    const s = parseSketch({ v: 1, h: 99999, title: "x".repeat(500), strokes: [] });
    expect(s?.h).toBe(4000);
    expect(s?.title).toHaveLength(80);
  });
});

describe("limits", () => {
  it("refuses a stroke past the total points or the stroke count, and says null", () => {
    const base = emptySketch();
    expect(addStroke(base, line(1))?.strokes).toHaveLength(1);
    const many = {
      ...base,
      strokes: Array.from({ length: MAX_STROKES }, (_, i) => line(i)),
    };
    expect(addStroke(many, line(1))).toBeNull();
    const heavy = stroke(Array.from({ length: MAX_POINTS_PER_STROKE * 3 }, () => 5));
    const full = {
      ...base,
      strokes: Array.from(
        { length: Math.floor(MAX_TOTAL_POINTS / MAX_POINTS_PER_STROKE) },
        () => heavy,
      ),
    };
    expect(fits(full.strokes, MAX_POINTS_PER_STROKE)).toBe(false);
    expect(addStroke(full, heavy)).toBeNull();
    expect(pointCount(full.strokes)).toBeLessThanOrEqual(MAX_TOTAL_POINTS);
  });

  it("decimates points that are too close and stops at the per-stroke cap", () => {
    const list: number[] = [];
    expect(pushPoint(list, 10, 10, 50)).toBe(true);
    expect(pushPoint(list, 11, 10, 50)).toBe(false); // under 2 units from the last
    expect(pushPoint(list, 20, 10, 50)).toBe(true);
    const long: number[] = [];
    for (let i = 0; i < MAX_POINTS_PER_STROKE + 50; i++)
      pushPoint(long, i % 1000, (i * 7) % 700, 50);
    expect(long.length / 3).toBeLessThanOrEqual(MAX_POINTS_PER_STROKE);
  });
});

describe("erase and undo", () => {
  it("erases only the strokes the eraser touches", () => {
    const s = { ...emptySketch(), strokes: [line(100), line(500)] };
    expect(hits(s.strokes[0] as Stroke, 250, 105)).toBe(true);
    const after = eraseAt(s, 250, 105);
    expect(after.strokes).toEqual([line(500)]);
    expect(eraseAt(after, 250, 300)).toBe(after); // nothing touched: same object back
  });

  it("hits a single dot", () => {
    expect(hits(stroke([300, 300, 50]), 305, 300)).toBe(true);
    expect(hits(stroke([300, 300, 50]), 400, 300)).toBe(false);
  });

  it("undo gives back the strokes from before, step by step", () => {
    const a = emptySketch();
    const b = addStroke(a, line(1)) as typeof a;
    const c = addStroke(b, line(2)) as typeof a;
    let h = remember(remember(emptyHistory(), a.strokes), b.strokes);
    const first = undo(h, c);
    expect(first.content.strokes).toEqual(b.strokes);
    h = first.history;
    const second = undo(h, first.content);
    expect(second.content.strokes).toEqual([]);
    const none = undo(second.history, second.content);
    expect(none.content).toBe(second.content); // nothing left to undo
  });
});

describe("space and pressure", () => {
  const rect = { left: 100, top: 50, width: 500, height: 375 };
  it("maps a client point into the 1000-wide space and clamps outside", () => {
    expect(toSpace(350, 237.5, rect, 750)).toEqual({ x: 500, y: 375 });
    expect(toSpace(0, 0, rect, 750)).toEqual({ x: 0, y: 0 });
    expect(toSpace(9999, 9999, rect, 750)).toEqual({ x: 1000, y: 750 });
  });

  it("stores a pen's pressure and a flat 50 for mouse and finger", () => {
    expect(pressureOf("pen", 0.73)).toBe(73);
    expect(pressureOf("pen", 0)).toBe(1);
    expect(pressureOf("mouse", 0.9)).toBe(50);
    expect(pressureOf("touch", 0)).toBe(50);
  });
});

describe("strokePath", () => {
  it("gives a closed outline for a line and a dot for a tap", () => {
    expect(strokePath(stroke([10, 10, 50, 200, 120, 50, 400, 130, 50]))).toMatch(/^M[\d. ]+Q.*Z$/);
    expect(strokePath(stroke([300, 300, 50]))).toMatch(/^M/);
  });

  it("is finite for pen strokes with varying pressure", () => {
    const d = strokePath(stroke([10, 10, 20, 200, 120, 90, 400, 130, 60]));
    expect(d).not.toContain("NaN");
  });
});
