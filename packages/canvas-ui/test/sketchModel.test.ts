// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";
import {
  addStroke,
  addText,
  applyChange,
  diffSketch,
  emptyHistory,
  emptySketch,
  eraseAt,
  extendLast,
  fits,
  hits,
  isEmptyChange,
  MAX_POINTS_PER_STROKE,
  MAX_STROKES,
  MAX_TEXTS,
  MAX_TOTAL_POINTS,
  parseSketch,
  pointCount,
  pressureOf,
  pushPoint,
  rebase,
  remember,
  type SketchContent,
  type Stroke,
  setText,
  snapshotOf,
  strokePath,
  textAt,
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
    let h = remember(remember(emptyHistory(), { before: snapshotOf(a), after: snapshotOf(b) }), {
      before: snapshotOf(b),
      after: snapshotOf(c),
    });
    const first = undo(h, c);
    expect(first.content.strokes).toEqual(b.strokes);
    h = first.history;
    const second = undo(h, first.content);
    expect(second.content.strokes).toEqual([]);
    const none = undo(second.history, second.content);
    expect(none.content).toBe(second.content); // nothing left to undo
  });
});

describe("merging with what others drew", () => {
  it("diffs by value and applies a change the way the server merges it", () => {
    const base = { ...emptySketch(), strokes: [line(1), line(2)] };
    const mine = { ...base, strokes: [line(2), line(3)], title: "Pier" };
    const change = diffSketch(base, mine);
    expect(change.add_strokes).toEqual([line(3)]);
    expect(change.remove_strokes).toEqual([line(1)]);
    expect(change.title).toBe("Pier");
    expect(change.paper).toBeUndefined();
    expect(isEmptyChange(diffSketch(base, { ...base, strokes: [line(1), line(2)] }))).toBe(true);
    const theirs = { ...base, strokes: [...base.strokes, line(9)] };
    expect(applyChange(theirs, change).strokes).toEqual([line(2), line(9), line(3)]);
    expect(
      applyChange(theirs, { ...change, title: undefined, add_strokes: [], remove_strokes: [] }),
    ).toBe(theirs);
  });

  it("rebases local work over the stored drawing and keeps the objects already shown", () => {
    const base = { ...emptySketch(), strokes: [line(1)] };
    const mine = addStroke(base, line(2)) as typeof base;
    const remote = { ...base, strokes: [line(1), line(7)], paper: "ivory" as const };
    const out = rebase(mine, base, remote);
    expect(out.strokes).toEqual([line(1), line(7), line(2)]);
    expect(out.paper).toBe("ivory");
    expect(out.strokes[2]).toBe(mine.strokes[1]); // same object: its outline is not redrawn
    expect(rebase(mine, base, base)).toBe(mine);
  });

  it("the style travels in a change only when it changed, and is kept by a merge", () => {
    const base = emptySketch();
    const slate = { ...base, style: "slate" as const };
    expect(diffSketch(base, slate).style).toBe("slate");
    expect(isEmptyChange(diffSketch(slate, { ...slate }))).toBe(true);
    expect(applyChange(base, diffSketch(base, slate)).style).toBe("slate");
    expect(parseSketch({ v: 1, style: "neon" })?.style).toBeUndefined();
    expect(parseSketch({ v: 1, style: "notebook" })?.style).toBe("notebook");
  });

  it("undo takes back only its own step, never what others drew meanwhile", () => {
    const a = emptySketch();
    const b = addStroke(a, line(1)) as typeof a;
    const h = remember(emptyHistory(), { before: snapshotOf(a), after: snapshotOf(b) });
    const withTheirs = { ...b, strokes: [...b.strokes, line(8)] };
    expect(undo(h, withTheirs).content.strokes).toEqual([line(8)]);
    // an eraser drag is one step
    const erased = { ...withTheirs, strokes: [line(8)] };
    let h2 = remember(emptyHistory(), {
      before: snapshotOf(withTheirs),
      after: snapshotOf(withTheirs),
    });
    h2 = extendLast(h2, snapshotOf(erased));
    expect(undo(h2, erased).content.strokes).toEqual([line(8), line(1)]);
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

describe("texts, paper and the new inks", () => {
  it("an old sketch (no paper, no texts) loads with the default paper and no texts", () => {
    const s = parseSketch({ v: 1, h: 750, title: "", strokes: [] });
    expect(s?.paper).toBe("paper");
    expect(s?.texts).toEqual([]);
  });

  it("reads texts defensively and keeps the legacy amber ink on old strokes", () => {
    const s = parseSketch({
      v: 1,
      paper: "sepia",
      strokes: [{ c: "warn", w: 4, p: [1, 1, 1] }],
      texts: [
        { x: 10, y: 20, s: 16, c: "violet", t: "ok" },
        { x: 10, y: 20, s: 999, c: "#fff", t: "clamped" },
        { x: 10, y: 20, s: 16, t: "   " },
        { x: "a", y: 1, t: "bad" },
        null,
      ],
    });
    expect(s?.paper).toBe("paper");
    expect(s?.strokes[0]?.c).toBe("warn");
    expect(s?.texts.map((t) => [t.t, t.s, t.c])).toEqual([
      ["ok", 16, "violet"],
      ["clamped", 48, "fg"],
    ]);
  });

  it("addText and setText respect the limits; a blank text removes it", () => {
    const base = emptySketch();
    const one = addText(base, { x: 5, y: 5, s: 16, c: "fg", t: "a" }) as SketchContent;
    expect(one.texts).toHaveLength(1);
    expect(addText(base, { x: 5, y: 5, s: 16, c: "fg", t: "  " })).toBeNull();
    const full = { ...base, texts: Array.from({ length: MAX_TEXTS }, () => one.texts[0] as never) };
    expect(addText(full, { x: 5, y: 5, s: 16, c: "fg", t: "z" })).toBeNull();
    expect(setText(one, 0, { x: 5, y: 5, s: 100, c: "fg", t: "b" }).texts[0]).toMatchObject({
      t: "b",
      s: 48,
    });
    expect(setText(one, 0, { x: 5, y: 5, s: 16, c: "fg", t: "" }).texts).toEqual([]);
    expect(setText(one, 7, one.texts[0] as never)).toBe(one);
  });

  it("textAt finds the topmost text and the eraser removes a text it touches", () => {
    const c = addText(emptySketch(), {
      x: 100,
      y: 100,
      s: 16,
      c: "fg",
      t: "hello",
    }) as SketchContent;
    expect(textAt(c, 120, 110)).toBe(0);
    expect(textAt(c, 900, 700)).toBe(-1);
    expect(eraseAt(c, 120, 110).texts).toEqual([]);
    expect(eraseAt(c, 900, 700)).toBe(c);
  });

  it("undo gives back the texts too", () => {
    const withText = addText(emptySketch(), {
      x: 1,
      y: 1,
      s: 16,
      c: "fg",
      t: "a",
    }) as SketchContent;
    const h = remember(emptyHistory(), {
      before: snapshotOf(emptySketch()),
      after: snapshotOf(withText),
    });
    expect(undo(h, withText).content.texts).toEqual([]);
  });
});
