// SPDX-License-Identifier: AGPL-3.0-or-later
// The drawing tools of the sketch editor (Pen E99g): what each one stores, the widths it offers,
// the shapes, the eraser that cuts through strokes and the lasso. Pure functions over the model:
// every result is still a list of ordinary strokes (a shape is an even stroke through its points,
// a cut stroke becomes its pieces), so the per-stroke merge and older readers keep working.
import {
  ERASER_RADIUS,
  hits,
  type InkColor,
  MAX_STROKES,
  MAX_TOTAL_POINTS,
  pointCount,
  type SketchContent,
  type SketchText,
  SPACE_WIDTH,
  type Stroke,
  type StrokeTool,
  textBox,
} from "./model";

/** The tools of the bar. The first four draw; the stored `t` of each is in `toolOf`. */
export const DRAW_TOOLS = ["pen", "pencil", "marker", "highlighter"] as const;
export type DrawTool = (typeof DRAW_TOOLS)[number];
export type Tool = DrawTool | "eraser" | "lasso" | "shape" | "text";
export type EraserMode = "stroke" | "area";
export const SHAPES = ["line", "arrow", "rect", "ellipse"] as const;
export type ShapeKind = (typeof SHAPES)[number];
export const WIDTH_STEPS = ["thin", "medium", "thick"] as const;
export type WidthStep = (typeof WIDTH_STEPS)[number];

export const isDrawTool = (t: Tool): t is DrawTool => (DRAW_TOOLS as readonly string[]).includes(t);

/** The `t` a stroke of this tool stores (the pen stores none). */
export function toolOf(tool: DrawTool | "shape"): StrokeTool | undefined {
  return tool === "pen" ? undefined : tool;
}

/** Width in space units of each tool at each step (the pen's medium is the old fixed width). */
const WIDTHS: Record<DrawTool | "shape", Record<WidthStep, number>> = {
  pen: { thin: 3, medium: 6, thick: 10 },
  pencil: { thin: 2, medium: 4, thick: 7 },
  marker: { thin: 6, medium: 10, thick: 16 },
  highlighter: { thin: 16, medium: 24, thick: 36 },
  shape: { thin: 3, medium: 5, thick: 9 },
};
export const widthOf = (tool: DrawTool | "shape", step: WidthStep): number => WIDTHS[tool][step];

const FLAT = 50;
const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));

/** Points every `step` units along a polyline, ends included (so an even stroke keeps its line). */
function densify(corners: readonly [number, number][], step = 8): number[] {
  const out: number[] = [];
  for (let i = 0; i < corners.length; i++) {
    const [x, y] = corners[i] as [number, number];
    if (i === 0) {
      out.push(x, y, FLAT);
      continue;
    }
    const [px, py] = corners[i - 1] as [number, number];
    const n = Math.max(1, Math.ceil(Math.hypot(x - px, y - py) / step));
    for (let k = 1; k <= n; k++) {
      out.push(Math.round(px + ((x - px) * k) / n), Math.round(py + ((y - py) * k) / n), FLAT);
    }
  }
  return out;
}

/**
 * The points of a shape dragged from (x0, y0) to (x1, y1). The arrow is one stroke (line, then the
 * head), so it is erased, moved and undone as one. Rectangle and ellipse end where they begin.
 */
export function shapePoints(
  kind: ShapeKind,
  x0: number,
  y0: number,
  x1: number,
  y1: number,
  width: number,
): number[] {
  if (kind === "line")
    return densify([
      [x0, y0],
      [x1, y1],
    ]);
  if (kind === "arrow") {
    const len = Math.hypot(x1 - x0, y1 - y0);
    if (len === 0)
      return densify([
        [x0, y0],
        [x1, y1],
      ]);
    const head = Math.min(len * 0.4, 18 + width * 2);
    const a = Math.atan2(y1 - y0, x1 - x0);
    const wing = (side: number): [number, number] => [
      Math.round(x1 - head * Math.cos(a + side * 0.45)),
      Math.round(y1 - head * Math.sin(a + side * 0.45)),
    ];
    return densify([[x0, y0], [x1, y1], wing(1), [x1, y1], wing(-1)]);
  }
  if (kind === "rect") {
    return densify([
      [x0, y0],
      [x1, y0],
      [x1, y1],
      [x0, y1],
      [x0, y0],
    ]);
  }
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  const rx = Math.abs(x1 - x0) / 2;
  const ry = Math.abs(y1 - y0) / 2;
  const n = clamp(Math.round((rx + ry) / 4), 16, 96);
  const ring: [number, number][] = [];
  for (let k = 0; k <= n; k++) {
    const t = (k / n) * Math.PI * 2;
    ring.push([Math.round(cx + rx * Math.cos(t)), Math.round(cy + ry * Math.sin(t))]);
  }
  return densify(ring, 6);
}

/** A stroke with points every few units along every segment, so a cut can fall anywhere. */
function denser(p: readonly number[], step = 4): number[] {
  const out: number[] = [p[0] as number, p[1] as number, p[2] as number];
  for (let i = 3; i < p.length; i += 3) {
    const [px, py, pp] = [p[i - 3] as number, p[i - 2] as number, p[i - 1] as number];
    const [x, y, pr] = [p[i] as number, p[i + 1] as number, p[i + 2] as number];
    const n = Math.max(1, Math.ceil(Math.hypot(x - px, y - py) / step));
    for (let k = 1; k <= n; k++) {
      out.push(
        Math.round(px + ((x - px) * k) / n),
        Math.round(py + ((y - py) * k) / n),
        Math.round(pp + ((pr - pp) * k) / n),
      );
    }
  }
  return out;
}

/**
 * The area eraser: every stroke it touches loses the part under it and keeps the rest as separate
 * strokes (same ink, width and tool). Pieces of a single point are dropped. Texts it touches go,
 * as with the stroke eraser. Same object back when nothing was touched; null when the pieces would
 * not fit the limits (the caller says the sketch is full and erases nothing).
 */
export function eraseAreaAt(
  content: SketchContent,
  x: number,
  y: number,
  radius = ERASER_RADIUS,
): SketchContent | null {
  let changed = false;
  const strokes: Stroke[] = [];
  for (const s of content.strokes) {
    if (!hits(s, x, y, radius)) {
      strokes.push(s);
      continue;
    }
    changed = true;
    const reach = radius + s.w / 2;
    const p = denser(s.p);
    const runs: number[][] = [[]];
    for (let i = 0; i < p.length; i += 3) {
      if (Math.hypot((p[i] as number) - x, (p[i + 1] as number) - y) <= reach) {
        if ((runs.at(-1) as number[]).length > 0) runs.push([]);
      } else (runs.at(-1) as number[]).push(p[i] as number, p[i + 1] as number, p[i + 2] as number);
    }
    // A closed stroke (a rectangle, an ellipse) cut once is one open piece, not two that touch.
    const closed = p.length > 6 && p[0] === p.at(-3) && p[1] === p.at(-2);
    const first = runs[0] as number[];
    const last = runs.at(-1) as number[];
    if (closed && runs.length > 1 && first.length > 0 && last.length > 0) {
      runs[0] = [...last, ...first.slice(3)];
      runs.pop();
    }
    for (const run of runs) if (run.length >= 6) strokes.push({ ...s, p: run });
  }
  const texts = content.texts.filter((t) => !textTouched(t, x, y, radius));
  if (!changed && texts.length === content.texts.length) return content;
  if (strokes.length > MAX_STROKES || pointCount(strokes) > MAX_TOTAL_POINTS) return null;
  return { ...content, strokes, texts };
}

function textTouched(t: SketchText, x: number, y: number, radius: number): boolean {
  const b = textBox(t);
  return (
    x >= b.x - radius && x <= b.x + b.w + radius && y >= b.y - radius && y <= b.y + b.h + radius
  );
}

/** Whether (x, y) is inside the polygon of flat x, y pairs (even-odd rule). */
export function inPolygon(poly: readonly number[], x: number, y: number): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 2; i < poly.length; j = i, i += 2) {
    const xi = poly[i] as number;
    const yi = poly[i + 1] as number;
    const xj = poly[j] as number;
    const yj = poly[j + 1] as number;
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** What the lasso holds: indexes into the strokes and the texts of the content it was drawn on. */
export interface Selection {
  strokes: number[];
  texts: number[];
}
export const emptySelection = (): Selection => ({ strokes: [], texts: [] });
export const isEmptySelection = (s: Selection) => s.strokes.length + s.texts.length === 0;

/** The strokes with most of their points inside the lasso, and the texts whose middle is inside. */
export function lassoSelect(content: SketchContent, poly: readonly number[]): Selection {
  if (poly.length < 6) return emptySelection();
  const strokes: number[] = [];
  content.strokes.forEach((s, i) => {
    let inside = 0;
    const n = s.p.length / 3;
    for (let k = 0; k < s.p.length; k += 3) {
      if (inPolygon(poly, s.p[k] as number, s.p[k + 1] as number)) inside++;
    }
    if (inside * 2 >= n && inside > 0) strokes.push(i);
  });
  const texts: number[] = [];
  content.texts.forEach((t, i) => {
    const b = textBox(t);
    if (inPolygon(poly, b.x + b.w / 2, b.y + b.h / 2)) texts.push(i);
  });
  return { strokes, texts };
}

/** The box around what is selected, in space units (null when nothing is). */
export function selectionBox(
  content: SketchContent,
  sel: Selection,
): { x: number; y: number; w: number; h: number } | null {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const i of sel.strokes) {
    const s = content.strokes[i];
    if (!s) continue;
    for (let k = 0; k < s.p.length; k += 3) {
      x0 = Math.min(x0, (s.p[k] as number) - s.w / 2);
      y0 = Math.min(y0, (s.p[k + 1] as number) - s.w / 2);
      x1 = Math.max(x1, (s.p[k] as number) + s.w / 2);
      y1 = Math.max(y1, (s.p[k + 1] as number) + s.w / 2);
    }
  }
  for (const i of sel.texts) {
    const t = content.texts[i];
    if (!t) continue;
    const b = textBox(t);
    x0 = Math.min(x0, b.x);
    y0 = Math.min(y0, b.y);
    x1 = Math.max(x1, b.x + b.w);
    y1 = Math.max(y1, b.y + b.h);
  }
  return x0 === Infinity ? null : { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

/**
 * The selection moved by (dx, dy), kept inside the page: the moved strokes and texts replace the
 * old ones in place (on the server: removed and added by value). The selection keeps its indexes.
 */
export function moveSelection(
  content: SketchContent,
  sel: Selection,
  dx: number,
  dy: number,
): SketchContent {
  const box = selectionBox(content, sel);
  if (!box) return content;
  const mx = Math.round(clamp(dx, -box.x, SPACE_WIDTH - box.x - box.w));
  const my = Math.round(clamp(dy, -box.y, content.h - box.y - box.h));
  if (mx === 0 && my === 0) return content;
  const picked = new Set(sel.strokes);
  const strokes = content.strokes.map((s, i) => {
    if (!picked.has(i)) return s;
    const p = s.p.slice();
    for (let k = 0; k < p.length; k += 3) {
      p[k] = clamp((p[k] as number) + mx, 0, SPACE_WIDTH);
      p[k + 1] = clamp((p[k + 1] as number) + my, 0, content.h);
    }
    return { ...s, p };
  });
  const tPicked = new Set(sel.texts);
  const texts = content.texts.map((t, i) =>
    tPicked.has(i)
      ? {
          ...t,
          x: clamp(t.x + mx, 0, SPACE_WIDTH),
          y: clamp(t.y + my, 0, content.h),
        }
      : t,
  );
  return { ...content, strokes, texts };
}

/** The selection gone. */
export function deleteSelection(content: SketchContent, sel: Selection): SketchContent {
  const s = new Set(sel.strokes);
  const t = new Set(sel.texts);
  return {
    ...content,
    strokes: content.strokes.filter((_, i) => !s.has(i)),
    texts: content.texts.filter((_, i) => !t.has(i)),
  };
}

/** The selection in another ink. */
export function recolorSelection(
  content: SketchContent,
  sel: Selection,
  c: InkColor,
): SketchContent {
  const s = new Set(sel.strokes);
  const t = new Set(sel.texts);
  return {
    ...content,
    strokes: content.strokes.map((x, i) => (s.has(i) && x.c !== c ? { ...x, c } : x)),
    texts: content.texts.map((x, i) => (t.has(i) && x.c !== c ? { ...x, c } : x)),
  };
}
