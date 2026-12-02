// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { exportName, type PaintContext, paintSketch, sketchSvg } from "../src/sketch/export";
import {
  addText,
  emptySketch,
  INK_HEX,
  PALETTES,
  PAPER_HEX,
  type SketchContent,
} from "../src/sketch/model";

const drawn = (): SketchContent => {
  const base: SketchContent = {
    ...emptySketch(),
    paper: "ivory",
    strokes: [
      { c: "destructive", w: 6, p: [100, 100, 50, 300, 140, 50, 500, 120, 50] },
      { c: "violet", w: 6, p: [100, 300, 50, 400, 320, 50] },
    ],
  };
  return addText(base, { x: 200, y: 400, s: 16, c: "ok", t: 'a < b & "c"' }) as SketchContent;
};

describe("file name", () => {
  it("is the node label and the title as a slug", () => {
    expect(exportName("Boceto", "Planta del muelle")).toBe("boceto-planta-del-muelle");
    expect(exportName("Sketch", "Ñandú: faro #2")).toBe("sketch-nandu-faro-2");
    expect(exportName("", "")).toBe("sketch");
  });
});

describe("SVG", () => {
  it("is vector, with token colours resolved, escaped text and no paper by default", () => {
    const svg = sketchSvg(drawn(), { paper: false });
    expect(svg.startsWith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 750"')).toBe(
      true,
    );
    expect(svg).not.toContain("<rect");
    expect(svg).not.toContain("var(");
    expect(svg).toContain(`fill="${INK_HEX.destructive}"`);
    expect(svg).toContain(`fill="${INK_HEX.violet}"`);
    expect(svg).toContain(`fill="${INK_HEX.ok}"`);
    expect(svg).toContain("a &lt; b &amp; &quot;c&quot;");
    expect((svg.match(/<path /g) ?? []).length).toBe(2);
    expect((svg.match(/<text /g) ?? []).length).toBe(1);
  });

  it("can carry the paper", () => {
    expect(sketchSvg(drawn(), { paper: true })).toContain(
      `<rect width="1000" height="750" fill="${PAPER_HEX.ivory}"/>`,
    );
  });
});

describe("canvas painting", () => {
  it("paints paper first, then the strokes and the texts, scaled", () => {
    const calls: string[] = [];
    const ctx = {
      fillStyle: "",
      font: "",
      textBaseline: "",
      save: () => calls.push("save"),
      restore: () => calls.push("restore"),
      scale: (x: number) => calls.push(`scale${x}`),
      fillRect: () => calls.push(`rect:${ctx.fillStyle}`),
      fill: () => calls.push(`fill:${ctx.fillStyle}`),
      fillText: (t: string) => calls.push(`text:${t}:${ctx.fillStyle}:${ctx.font}`),
    };
    class P {
      constructor(public d: string) {}
    }
    paintSketch(ctx as unknown as PaintContext, drawn(), 2, P as unknown as typeof Path2D);
    expect(calls.slice(0, 3)).toEqual(["save", "scale2", `rect:${PAPER_HEX.ivory}`]);
    expect(calls).toContain(`fill:${INK_HEX.destructive}`);
    expect(calls).toContain(`fill:${INK_HEX.violet}`);
    const text = calls.find((c) => c.startsWith("text:")) ?? "";
    expect(text).toContain(INK_HEX.ok);
    expect(text).toContain("italic 32px");
    expect(calls.at(-1)).toBe("restore");
  });

  it("paints with the colours of the style the sketch is shown in", () => {
    const calls: string[] = [];
    const ctx = {
      fillStyle: "",
      font: "",
      textBaseline: "",
      save: () => {},
      restore: () => {},
      scale: () => {},
      fillRect: () => calls.push(`rect:${ctx.fillStyle}`),
      fill: () => calls.push(`fill:${ctx.fillStyle}`),
      fillText: () => calls.push(`text:${ctx.fillStyle}`),
    };
    class P {
      constructor(public d: string) {}
    }
    const slate = PALETTES.slate;
    paintSketch(ctx as unknown as PaintContext, drawn(), 2, P as unknown as typeof Path2D, "slate");
    expect(calls[0]).toBe(`rect:${slate.paper.ivory}`);
    expect(calls).toContain(`fill:${slate.ink.destructive}`);
    // the SVG has no paper but keeps the style's inks
    const svg = sketchSvg(drawn(), { paper: false, style: "notebook" });
    expect(svg).toContain(`fill="${PALETTES.notebook.ink.destructive}"`);
    expect(svg).not.toContain("<rect");
  });
});

describe("token colours", () => {
  it("the hex maps of the exports equal the CSS variables of the board", () => {
    const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
    const read = (name: string) =>
      new RegExp(`--sketch-${name}:\\s*(#[0-9a-f]{6})`, "i").exec(css)?.[1]?.toLowerCase();
    for (const [k, v] of Object.entries(INK_HEX)) expect(read(`ink-${k}`)).toBe(v);
    for (const [k, v] of Object.entries(PAPER_HEX)) expect(read(`paper-${k}`)).toBe(v);
  });
});
