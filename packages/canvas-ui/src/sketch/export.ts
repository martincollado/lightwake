// SPDX-License-Identifier: AGPL-3.0-or-later
// Exporting a sketch: a vector SVG (strokes and text, no paper) and a PNG (with paper, 2x). Pure
// functions plus one download helper. Colours come from the token maps of the model, because a
// standalone file cannot carry the CSS variables of the board. The PNG is painted straight onto a
// canvas (Path2D strokes, fillText) instead of rasterising the SVG, which would lose the font.
import {
  inDrawOrder,
  PALETTES,
  type SketchContent,
  type SketchStyle,
  SPACE_WIDTH,
  strokeOpacity,
  strokePath,
  textBaseline,
  textFontSize,
} from "./model";

export const EXPORT_SCALE = 2;
const FONT_STACK = '"DM Sans", system-ui, sans-serif';
const font = (size: number) => `italic ${size}px ${FONT_STACK}`;

/** A file name from the node label and the title: "Sketch Pier plan" gives "sketch-pier-plan". */
export function exportName(label: string, title: string): string {
  const slug = `${label} ${title}`
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "sketch";
}

const escapeXml = (s: string) =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** The colours a sketch exports with: the style asked for, else its own, else the classic one. */
const paletteOf = (content: SketchContent, style?: SketchStyle) =>
  PALETTES[style ?? content.style ?? "classic"];

/**
 * The sketch as a standalone SVG document, in the colours of `style` (the one shown on the board).
 * `paper` adds the paper as a background rectangle.
 */
export function sketchSvg(
  content: SketchContent,
  opts: { paper: boolean; style?: SketchStyle },
): string {
  const { paper: PAPER_HEX, ink: INK_HEX } = paletteOf(content, opts.style);
  const w = SPACE_WIDTH;
  const h = content.h;
  const parts = [
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}">`,
  ];
  if (opts.paper) {
    parts.push(`<rect width="${w}" height="${h}" fill="${PAPER_HEX[content.paper]}"/>`);
  }
  for (const s of inDrawOrder(content.strokes)) {
    const d = strokePath(s);
    const o = strokeOpacity(s);
    if (d)
      parts.push(`<path d="${d}" fill="${INK_HEX[s.c]}"${o === 1 ? "" : ` fill-opacity="${o}"`}/>`);
  }
  for (const t of content.texts) {
    parts.push(
      `<text x="${t.x}" y="${Math.round(textBaseline(t))}" font-size="${textFontSize(t)}" ` +
        `font-style="italic" font-family='${FONT_STACK}' fill="${INK_HEX[t.c]}">${escapeXml(t.t)}</text>`,
    );
  }
  parts.push("</svg>");
  return parts.join("");
}

/** The minimal part of a canvas 2D context the painting uses (so a test can record the calls). */
export type PaintContext = Pick<
  CanvasRenderingContext2D,
  "fillRect" | "fill" | "fillText" | "scale" | "save" | "restore"
> & {
  globalAlpha: number;
  fillStyle: string | CanvasGradient | CanvasPattern;
  font: string;
  textBaseline: string;
};

/** Paints paper, strokes and texts on a context whose pixels are `scale` per space unit. */
export function paintSketch(
  ctx: PaintContext,
  content: SketchContent,
  scale = EXPORT_SCALE,
  path2d: new (d: string) => Path2D = Path2D,
  style?: SketchStyle,
): void {
  const { paper: PAPER_HEX, ink: INK_HEX } = paletteOf(content, style);
  ctx.save();
  ctx.scale(scale, scale);
  ctx.fillStyle = PAPER_HEX[content.paper];
  ctx.fillRect(0, 0, SPACE_WIDTH, content.h);
  for (const s of inDrawOrder(content.strokes)) {
    const d = strokePath(s);
    if (!d) continue;
    ctx.fillStyle = INK_HEX[s.c];
    ctx.globalAlpha = strokeOpacity(s);
    ctx.fill(new path2d(d));
  }
  ctx.globalAlpha = 1;
  ctx.textBaseline = "alphabetic";
  for (const t of content.texts) {
    ctx.fillStyle = INK_HEX[t.c];
    ctx.font = font(textFontSize(t));
    ctx.fillText(t.t, t.x, textBaseline(t));
  }
  ctx.restore();
}

/** The PNG of the sketch with its paper, EXPORT_SCALE pixels per space unit. */
export function sketchPng(
  content: SketchContent,
  scale = EXPORT_SCALE,
  style?: SketchStyle,
): Promise<Blob> {
  const canvas = document.createElement("canvas");
  canvas.width = SPACE_WIDTH * scale;
  canvas.height = content.h * scale;
  const ctx = canvas.getContext("2d");
  if (!ctx) return Promise.reject(new Error("no 2d canvas"));
  paintSketch(ctx, content, scale, Path2D, style);
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("empty PNG"))), "image/png"),
  );
}

/** Hands a blob to the browser as a download. */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export function downloadSvg(content: SketchContent, name: string, style?: SketchStyle): void {
  const blob = new Blob([sketchSvg(content, { paper: false, style })], { type: "image/svg+xml" });
  downloadBlob(blob, `${name}.svg`);
}

export async function downloadPng(
  content: SketchContent,
  name: string,
  style?: SketchStyle,
): Promise<void> {
  downloadBlob(await sketchPng(content, EXPORT_SCALE, style), `${name}.png`);
}
