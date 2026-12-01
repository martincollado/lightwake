// SPDX-License-Identifier: AGPL-3.0-or-later
// The data of a hand-drawn sketch node, and the pure operations on it (no DOM, no React). The shape
// and the limits mirror `lightwake_domain.sketch`: strokes in a virtual space SPACE_WIDTH wide and
// `h` high, each point three integers (x, y, pressure 0..100) in one flat list, colours as DESIGN.md
// token names. The server validates the same limits; the editor decimates and stops at them, so a
// drawing is never lost to a refusal.
import { getStroke } from "perfect-freehand";

export const SKETCH_VERSION = 1;
export const SPACE_WIDTH = 1000;
export const DEFAULT_SPACE_HEIGHT = 750;
export const MIN_SPACE_HEIGHT = 100;
export const MAX_SPACE_HEIGHT = 4000;
export const MAX_STROKES = 400;
export const MAX_POINTS_PER_STROKE = 1500;
export const MAX_TOTAL_POINTS = 20000;
export const MAX_TITLE = 80;
export const PEN_WIDTH = 6;
export const PRESSURE_MAX = 100;
/** Points closer than this (space units) to the previous one are dropped. */
export const MIN_POINT_DISTANCE = 2;
/** Radius of the eraser, in space units. */
export const ERASER_RADIUS = 16;
/** Steps the undo remembers. */
export const MAX_UNDO = 50;

/** The inks the toolbar offers (DESIGN.md, "Colores fijos del boceto"): token names, never hex. */
export const INK_COLORS = ["fg", "destructive", "info", "ok", "violet"] as const;
/** Amber is gone from the toolbar, but strokes drawn with it keep their colour. */
export type InkColor = (typeof INK_COLORS)[number] | "warn";
const ALL_INKS: readonly string[] = [...INK_COLORS, "warn"];

/** The four papers, in menu order. The first is the default and what an old sketch has. */
export const PAPERS = ["paper", "ivory", "blue", "grey"] as const;
export type PaperName = (typeof PAPERS)[number];
export const DEFAULT_PAPER: PaperName = "paper";

/**
 * Token name to colour, for the places a CSS variable cannot reach (the exported SVG and PNG).
 * Kept equal to the `--sketch-*` variables of styles.css (a test compares them).
 */
export const INK_HEX: Record<InkColor, string> = {
  fg: "#1f2328",
  destructive: "#c2413a",
  info: "#2e7db5",
  ok: "#2e8556",
  violet: "#7a4fb5",
  warn: "#874f00",
};
export const PAPER_HEX: Record<PaperName, string> = {
  paper: "#f4f4f2",
  ivory: "#f1ebdd",
  blue: "#e4edf4",
  grey: "#e1e3e5",
};

/** Text: the size is the number the person sees (A-/A+); one unit is TEXT_SCALE space units. */
export const TEXT_SCALE = 2;
export const DEFAULT_TEXT_SIZE = 16;
export const MIN_TEXT_SIZE = 8;
export const MAX_TEXT_SIZE = 48;
export const TEXT_SIZE_STEP = 2;
export const MAX_TEXTS = 60;
export const MAX_TEXT_CHARS = 120;
/** Where the baseline sits below the top of a text, as a fraction of its font size. */
const TEXT_ASCENT = 0.8;

export interface Stroke {
  c: InkColor;
  w: number;
  /** x, y, pressure, x, y, pressure ... */
  p: number[];
}

/** One line of text: top-left corner in space units, size as shown (A-/A+), ink token. */
export interface SketchText {
  x: number;
  y: number;
  s: number;
  c: InkColor;
  t: string;
}

/**
 * `paper` and `texts` came after version 1 shipped, as optional fields of the same version: an old
 * sketch has neither (default paper, no texts), and a reader that does not know them ignores them.
 */
export interface SketchContent {
  v: 1;
  h: number;
  title: string;
  strokes: Stroke[];
  paper: PaperName;
  texts: SketchText[];
}

export function emptySketch(h = DEFAULT_SPACE_HEIGHT): SketchContent {
  return { v: SKETCH_VERSION, h, title: "", strokes: [], paper: DEFAULT_PAPER, texts: [] };
}

const isRecord = (v: unknown): v is Record<string, unknown> =>
  v !== null && typeof v === "object" && !Array.isArray(v);
const isInk = (v: unknown): v is InkColor => ALL_INKS.includes(v as string);
const isPaper = (v: unknown): v is PaperName => PAPERS.includes(v as PaperName);
const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));

/**
 * What the server stored, read defensively: anything that is not a version-1 sketch gives null
 * (the node then shows as an empty page), and bad strokes are skipped instead of throwing, so one
 * odd row never breaks the board.
 */
export function parseSketch(content: unknown): SketchContent | null {
  if (!isRecord(content) || content.v !== SKETCH_VERSION) return null;
  const rawStrokes = Array.isArray(content.strokes) ? content.strokes : [];
  const strokes: Stroke[] = [];
  for (const raw of rawStrokes.slice(0, MAX_STROKES)) {
    if (!isRecord(raw) || !Array.isArray(raw.p) || raw.p.length < 3 || raw.p.length % 3 !== 0) {
      continue;
    }
    if (!raw.p.every((n) => typeof n === "number" && Number.isFinite(n))) continue;
    strokes.push({
      c: isInk(raw.c) ? raw.c : "fg",
      w: typeof raw.w === "number" ? clamp(Math.round(raw.w), 1, 40) : PEN_WIDTH,
      p: raw.p.slice(0, MAX_POINTS_PER_STROKE * 3) as number[],
    });
  }
  const h = typeof content.h === "number" ? content.h : DEFAULT_SPACE_HEIGHT;
  const texts: SketchText[] = [];
  for (const raw of (Array.isArray(content.texts) ? content.texts : []).slice(0, MAX_TEXTS)) {
    if (!isRecord(raw) || typeof raw.t !== "string" || raw.t.trim() === "") continue;
    if (typeof raw.x !== "number" || typeof raw.y !== "number") continue;
    if (!Number.isFinite(raw.x) || !Number.isFinite(raw.y)) continue;
    texts.push({
      x: clamp(Math.round(raw.x), 0, SPACE_WIDTH),
      y: clamp(Math.round(raw.y), 0, MAX_SPACE_HEIGHT),
      s: clampTextSize(typeof raw.s === "number" ? raw.s : DEFAULT_TEXT_SIZE),
      c: isInk(raw.c) ? raw.c : "fg",
      t: raw.t.slice(0, MAX_TEXT_CHARS),
    });
  }
  return {
    v: SKETCH_VERSION,
    h: clamp(Math.round(h), MIN_SPACE_HEIGHT, MAX_SPACE_HEIGHT),
    title: typeof content.title === "string" ? content.title.slice(0, MAX_TITLE) : "",
    strokes,
    paper: isPaper(content.paper) ? content.paper : DEFAULT_PAPER,
    texts,
  };
}

export const clampTextSize = (n: number): number =>
  clamp(Math.round(n), MIN_TEXT_SIZE, MAX_TEXT_SIZE);

/** Font size of a text in space units. */
export const textFontSize = (t: Pick<SketchText, "s">): number => t.s * TEXT_SCALE;
/** Baseline of a text in space units (its `y` is the top). */
export const textBaseline = (t: Pick<SketchText, "y" | "s">): number =>
  t.y + textFontSize(t) * TEXT_ASCENT;

/** A text's box in space units, estimated from its length (for picking it with the text tool). */
export function textBox(t: SketchText): { x: number; y: number; w: number; h: number } {
  const size = textFontSize(t);
  return { x: t.x, y: t.y, w: Math.max(size, t.t.length * size * 0.55), h: size * 1.25 };
}

/** Index of the topmost text under (x, y), or -1. */
export function textAt(content: SketchContent, x: number, y: number): number {
  for (let i = content.texts.length - 1; i >= 0; i--) {
    const b = textBox(content.texts[i] as SketchText);
    if (x >= b.x - 8 && x <= b.x + b.w + 8 && y >= b.y - 8 && y <= b.y + b.h + 8) return i;
  }
  return -1;
}

/** Adds a text; null when there are too many or it is blank. The text is cut at the limit. */
export function addText(content: SketchContent, text: SketchText): SketchContent | null {
  if (content.texts.length >= MAX_TEXTS || text.t.trim() === "") return null;
  return { ...content, texts: [...content.texts, normalText(text)] };
}

/** Replaces one text; a blank text removes it. Same object back when the index is unknown. */
export function setText(content: SketchContent, index: number, text: SketchText): SketchContent {
  if (!content.texts[index]) return content;
  const texts =
    text.t.trim() === ""
      ? content.texts.filter((_, i) => i !== index)
      : content.texts.map((t, i) => (i === index ? normalText(text) : t));
  return { ...content, texts };
}

const normalText = (t: SketchText): SketchText => ({
  ...t,
  s: clampTextSize(t.s),
  x: clamp(Math.round(t.x), 0, SPACE_WIDTH),
  y: clamp(Math.round(t.y), 0, MAX_SPACE_HEIGHT),
  t: t.t.slice(0, MAX_TEXT_CHARS),
});

export const pointCount = (strokes: readonly Stroke[]): number =>
  strokes.reduce((n, s) => n + s.p.length / 3, 0);

/** Whether one more stroke of `points` points still fits the limits. */
export function fits(strokes: readonly Stroke[], points: number): boolean {
  return strokes.length < MAX_STROKES && pointCount(strokes) + points <= MAX_TOTAL_POINTS;
}

/** A client position inside `rect` as a point of the sketch space (integers, inside the space). */
export function toSpace(
  clientX: number,
  clientY: number,
  rect: { left: number; top: number; width: number; height: number },
  h: number,
): { x: number; y: number } {
  const w = rect.width || 1;
  const hh = rect.height || 1;
  return {
    x: clamp(Math.round(((clientX - rect.left) / w) * SPACE_WIDTH), 0, SPACE_WIDTH),
    y: clamp(Math.round(((clientY - rect.top) / hh) * h), 0, h),
  };
}

/** Pressure 0..1 of a pointer event as the stored 0..100 (a mouse or finger reads 0.5 or 0). */
export function pressureOf(pointerType: string, pressure: number): number {
  if (pointerType !== "pen") return 50;
  return clamp(Math.round(pressure * PRESSURE_MAX), 1, PRESSURE_MAX);
}

/**
 * Appends a point to a flat list unless it is closer than MIN_POINT_DISTANCE to the last one.
 * Returns whether it was kept. Stops at the per-stroke cap.
 */
export function pushPoint(list: number[], x: number, y: number, pressure: number): boolean {
  const n = list.length;
  if (n / 3 >= MAX_POINTS_PER_STROKE) return false;
  if (
    n >= 3 &&
    Math.hypot(x - (list[n - 3] as number), y - (list[n - 2] as number)) < MIN_POINT_DISTANCE
  ) {
    return false;
  }
  list.push(x, y, pressure);
  return true;
}

/** Adds a finished stroke; null when it does not fit the limits (the caller tells the person). */
export function addStroke(content: SketchContent, stroke: Stroke): SketchContent | null {
  if (stroke.p.length < 3 || !fits(content.strokes, stroke.p.length / 3)) return null;
  return { ...content, strokes: [...content.strokes, stroke] };
}

function distanceToSegment(
  px: number,
  py: number,
  ax: number,
  ay: number,
  bx: number,
  by: number,
): number {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  const t = len2 === 0 ? 0 : clamp(((px - ax) * dx + (py - ay) * dy) / len2, 0, 1);
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

/** Whether the eraser at (x, y) touches the stroke (its ink is `w` wide). */
export function hits(stroke: Stroke, x: number, y: number, radius = ERASER_RADIUS): boolean {
  const reach = radius + stroke.w / 2;
  const p = stroke.p;
  if (p.length === 3) return Math.hypot(x - (p[0] as number), y - (p[1] as number)) <= reach;
  for (let i = 0; i + 5 < p.length; i += 3) {
    const d = distanceToSegment(
      x,
      y,
      p[i] as number,
      p[i + 1] as number,
      p[i + 3] as number,
      p[i + 4] as number,
    );
    if (d <= reach) return true;
  }
  return false;
}

/** Removes every stroke and text the eraser touches. Same object back when none was touched. */
export function eraseAt(content: SketchContent, x: number, y: number): SketchContent {
  const kept = content.strokes.filter((s) => !hits(s, x, y));
  const texts = content.texts.filter((t) => {
    const b = textBox(t);
    return !(
      x >= b.x - ERASER_RADIUS &&
      x <= b.x + b.w + ERASER_RADIUS &&
      y >= b.y - ERASER_RADIUS &&
      y <= b.y + b.h + ERASER_RADIUS
    );
  });
  return kept.length === content.strokes.length && texts.length === content.texts.length
    ? content
    : { ...content, strokes: kept, texts };
}

/** What an undo step gives back: the strokes and the texts (the paper and the title are not undone). */
export interface Snapshot {
  strokes: Stroke[];
  texts: SketchText[];
}
export const snapshotOf = (content: SketchContent): Snapshot => ({
  strokes: content.strokes,
  texts: content.texts,
});

/** Undo stack of snapshots (immutable). */
export interface History {
  past: Snapshot[];
}
export const emptyHistory = (): History => ({ past: [] });
export function remember(history: History, snapshot: Snapshot): History {
  return { past: [...history.past, snapshot].slice(-MAX_UNDO) };
}
export function undo(
  history: History,
  content: SketchContent,
): { history: History; content: SketchContent } {
  const last = history.past[history.past.length - 1];
  if (!last) return { history, content };
  return {
    history: { past: history.past.slice(0, -1) },
    content: { ...content, strokes: last.strokes, texts: last.texts },
  };
}

const average = (a: number, b: number) => (a + b) / 2;

/** The outline of a stroke as an SVG path (perfect-freehand), in sketch-space units. */
export function strokePath(stroke: Stroke, live = false): string {
  const pts: [number, number, number][] = [];
  let flat = true;
  for (let i = 0; i < stroke.p.length; i += 3) {
    const pr = (stroke.p[i + 2] as number) / PRESSURE_MAX;
    if (pr !== 0.5) flat = false;
    pts.push([stroke.p[i] as number, stroke.p[i + 1] as number, pr]);
  }
  const outline = getStroke(pts, {
    size: stroke.w,
    thinning: flat ? 0.5 : 0.6,
    smoothing: 0.5,
    streamline: 0.4,
    simulatePressure: flat,
    last: !live,
  });
  if (outline.length === 0) return "";
  if (outline.length < 3) {
    const [x, y] = outline[0] as number[];
    return `M${r(x as number)} ${r(y as number)}h0`;
  }
  // Quadratic curves through the midpoints, the usual way to draw a perfect-freehand outline.
  let d = `M${r((outline[0] as number[])[0] as number)} ${r((outline[0] as number[])[1] as number)}Q`;
  for (let i = 0; i < outline.length; i++) {
    const a = outline[i] as number[];
    const b = outline[(i + 1) % outline.length] as number[];
    d += `${r(a[0] as number)} ${r(a[1] as number)} ${r(average(a[0] as number, b[0] as number))} ${r(average(a[1] as number, b[1] as number))} `;
  }
  return `${d}Z`;
}
const r = (n: number) => Math.round(n * 10) / 10;

/** Colour of an ink as a CSS value (the paper-fixed tokens of styles.css). */
export const inkVar = (c: InkColor) => `var(--sketch-ink-${c})`;
/** Colour of a paper as a CSS value. */
export const paperVar = (p: PaperName) => `var(--sketch-paper-${p})`;

const pathCache = new WeakMap<Stroke, string>();
/** `strokePath` of a finished stroke, computed once per stroke object (strokes are immutable). */
export function cachedStrokePath(stroke: Stroke): string {
  let d = pathCache.get(stroke);
  if (d === undefined) {
    d = strokePath(stroke);
    pathCache.set(stroke, d);
  }
  return d;
}
