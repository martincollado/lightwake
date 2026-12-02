// SPDX-License-Identifier: AGPL-3.0-or-later
// The hand-drawn sketch node (README §11, phase 7; Pen E95). Viewing paints the stored strokes as
// SVG paths (perfect-freehand). Editing is made for a tablet with a pen first: pointer events with
// pressure, coalesced and predicted samples, the live stroke on its own path updated once per
// animation frame, and a save only after the stroke ends (debounced, flushed on Done, Esc and
// unmount). While a pen is around, touch never draws: fingers pan and zoom the canvas.
import {
  Brush,
  Check,
  ChevronDown,
  Circle,
  Download,
  Eraser,
  FileCode,
  Highlighter,
  Image as ImageIcon,
  Lasso,
  Minus,
  MoveUpRight,
  Pencil,
  PenLine,
  Shapes,
  Square,
  Trash2,
  Type,
  Undo2,
  X,
} from "lucide-react";
import {
  type CSSProperties,
  type ReactNode,
  type PointerEvent as ReactPointerEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { useCanvasUi } from "../context";
import { downloadPng, downloadSvg, exportName } from "../sketch/export";
import {
  addStroke,
  addText,
  cachedStrokePath,
  clampTextSize,
  DEFAULT_TEXT_SIZE,
  ERASER_RADIUS,
  emptyHistory,
  emptySketch,
  eraseAt,
  extendLast,
  type History,
  type InkColor,
  inDrawOrder,
  inkVar,
  MAX_POINTS_PER_STROKE,
  MAX_TEXT_CHARS,
  MAX_TEXT_SIZE,
  MAX_TITLE,
  MIN_TEXT_SIZE,
  PALETTES,
  PAPERS,
  type PaperName,
  paletteVars,
  paperVar,
  parseSketch,
  pressureOf,
  pushPoint,
  rebase,
  remember,
  reuse,
  SKETCH_STYLES,
  type SketchContent,
  type SketchStyle,
  type SketchText,
  SPACE_WIDTH,
  type Stroke,
  type StrokeTool,
  setText,
  snapshotOf,
  strokeOpacity,
  strokePath,
  styleFor,
  TEXT_SCALE,
  TEXT_SIZE_STEP,
  textAt,
  textBaseline,
  textFontSize,
  toSpace,
  undo,
} from "../sketch/model";
import {
  markPenSeen,
  penSeen,
  useCoarsePointer,
  useHostTheme,
  usePhoneEditor,
} from "../sketch/pen";
import {
  DRAW_TOOLS,
  deleteSelection,
  type EraserMode,
  emptySelection,
  eraseAreaAt,
  isDrawTool,
  isEmptySelection,
  lassoSelect,
  moveSelection,
  recolorSelection,
  type Selection,
  SHAPES,
  type ShapeKind,
  selectionBox,
  shapePoints,
  type Tool,
  toolOf,
  WIDTH_STEPS,
  type WidthStep,
  widthOf,
} from "../sketch/tools";
import type { CanvasNode } from "../types";
import { Handles, MonoLabel, NodeShell, type RjNodeProps } from "./shell";

type SaveState = "idle" | "saving" | "saved" | "error";

/** Quiet period after a stroke before the drawing is saved. */
export const SAVE_DEBOUNCE_MS = 700;

/** The strokes and texts as SVG, in sketch space. `skipText` is the text being typed (the field shows it). */
function Drawing({ content, skipText }: { content: SketchContent; skipText?: number | null }) {
  return (
    <>
      {inDrawOrder(content.strokes).map((s, i) => (
        // strokes only ever append or disappear, and an undo restores the same objects
        <path
          key={i}
          d={cachedStrokePath(s)}
          fill={inkVar(s.c)}
          fillOpacity={strokeOpacity(s) === 1 ? undefined : strokeOpacity(s)}
        />
      ))}
      {content.texts.map((t, i) =>
        i === skipText ? null : (
          <text
            key={`t${i}`}
            x={t.x}
            y={textBaseline(t)}
            fontSize={textFontSize(t)}
            fontStyle="italic"
            fill={inkVar(t.c)}
            style={{ fontFamily: "var(--font-text), system-ui, sans-serif" }}
          >
            {t.t}
          </text>
        ),
      )}
    </>
  );
}

function Header({ children, title }: { children?: ReactNode; title: ReactNode }) {
  return (
    <div className="flex h-7 shrink-0 items-center gap-1.5 border-b border-[var(--border)] px-2">
      {title}
      {children}
    </div>
  );
}

function PaperLabel({ text }: { text: string }) {
  const { messages } = useCanvasUi();
  return (
    <MonoLabel className="min-w-0 truncate">
      {messages.sketch.node}
      {text ? ` · ${text}` : ""}
    </MonoLabel>
  );
}

function toolButtonClass(active: boolean) {
  return `flex size-8 shrink-0 items-center justify-center rounded-[var(--radius-sm)] border-0 pointer-coarse:size-11 ${
    active
      ? "bg-[var(--accent-soft)] text-[var(--accent)]"
      : "bg-transparent text-[var(--fg-muted)] hover:text-[var(--fg)]"
  }`;
}

type Menu = "paper" | "export" | "eraser" | "shape" | null;

const TOOL_ICONS = {
  pen: PenLine,
  pencil: Pencil,
  marker: Brush,
  highlighter: Highlighter,
} as const;
const SHAPE_ICONS = { line: Minus, arrow: MoveUpRight, rect: Square, ellipse: Circle } as const;
const MENU_ITEM =
  "flex w-full items-center gap-2 rounded-[var(--radius-sm)] border-0 bg-transparent px-2 py-1.5 text-left text-[0.8125rem] text-[var(--fg)] hover:bg-[var(--surface-2)] pointer-coarse:py-3";

type SketchMessages = ReturnType<typeof useCanvasUi>["messages"]["sketch"];
/** An ink's name in a style (slate calls its light ink chalk; amber only lives there). */
const inkName = (m: SketchMessages, style: SketchStyle, c: InkColor) =>
  c === "warn" ? m.warn : style === "slate" && c === "fg" ? m.chalk : m[c];
/** A paper's name in a style. */
const paperName = (m: SketchMessages, style: SketchStyle, p: PaperName) =>
  style === "classic" ? m.papers[p] : m.stylePapers[style][p];

/** The colour variables of the style a sketch is shown in, for an element's inline style. */
const varsOf = (style: SketchStyle) => paletteVars(style) as CSSProperties;

interface ToolsProps {
  tool: Tool;
  eraserMode: EraserMode;
  shape: ShapeKind;
  width: WidthStep;
  /** The lasso holds something: the bar offers to delete it and an ink recolours it. */
  hasSelection: boolean;
  onEraserMode: (m: EraserMode) => void;
  onShape: (k: ShapeKind) => void;
  onWidth: (w: WidthStep) => void;
  onDeleteSelection: () => void;
  color: InkColor;
  paper: PaperName;
  /** The style the sketch is shown in (its own or the theme's). */
  sketchStyle: SketchStyle;
  menu: Menu;
  canUndo: boolean;
  status: SaveState;
  full: boolean;
  exportFailed: boolean;
  fileName: string;
  onTool: (t: Tool) => void;
  onColor: (c: InkColor) => void;
  onPaper: (p: PaperName) => void;
  onStyle: (s: SketchStyle) => void;
  onMenu: (m: Menu) => void;
  onExport: (kind: "png" | "svg") => void;
  onUndo: () => void;
  onDone: () => void;
  /** A phone: the bar sits in the flow of the full-screen editor, and Export and Done are in its header. */
  phone?: boolean;
}

/** The three strokes painted on each style card (Pen E99f): black, red and blue (amber on slate). */
const STYLE_SAMPLE = [
  ["fg", "80%"],
  ["destructive", "57%"],
  ["info", "67%"],
] as const;

const POPOVER =
  "nodrag nopan nowheel absolute z-10 w-72 rounded-[var(--radius)] border border-[var(--border)] bg-[var(--surface)] p-3 text-[var(--fg)] shadow-[0_10px_30px_rgba(0,0,0,0.4)]";

function InkButtons({ p, big }: { p: ToolsProps; big?: boolean }) {
  const { messages } = useCanvasUi();
  const m = messages.sketch;
  const inking = p.tool !== "eraser";
  return (
    <>
      {PALETTES[p.sketchStyle].inks.map((c) => (
        <button
          key={c}
          type="button"
          aria-label={inkName(m, p.sketchStyle, c)}
          title={inkName(m, p.sketchStyle, c)}
          aria-pressed={inking && p.color === c}
          className={toolButtonClass(inking && p.color === c)}
          onClick={() => {
            // an ink picked with the eraser in hand goes back to the pen; with the text tool it stays
            if (p.tool === "eraser") p.onTool("pen");
            p.onColor(c);
          }}
        >
          <span
            aria-hidden="true"
            style={{ background: inkVar(c) }}
            className={`rounded-full border border-[var(--control-border)] ${big ? "size-6" : "size-4 pointer-coarse:size-5"}`}
          />
        </button>
      ))}
    </>
  );
}

/**
 * Pen, eraser, text, paper, five inks, undo, Export and Done (Pen E99a-d). Buttons are 44 px where
 * the pointer is coarse (a finger or a Pencil on a tablet). There the bar sits at the bottom of the
 * screen on two rows (tools, then inks) and Export opens as a bottom sheet; with a mouse it floats
 * above the sketch and the menus drop below it.
 */
function SketchTools(p: ToolsProps) {
  const { messages } = useCanvasUi();
  const m = messages.sketch;
  const coarse = useCoarsePointer();
  const side = coarse ? "bottom-full mb-2" : "top-full mt-2";
  const exportItems = [
    { kind: "png", Icon: ImageIcon, label: m.exportPng, hint: m.exportPngHint },
    { kind: "svg", Icon: FileCode, label: m.exportSvg, hint: m.exportSvgHint },
  ] as const;
  const exportList = (
    <>
      <div className="mb-2 font-[family-name:var(--font-mono)] text-[10px] tracking-[1.5px] text-[var(--fg-muted)] uppercase">
        {m.exportTitle}
      </div>
      <div className="flex flex-col gap-2">
        {exportItems.map(({ kind, Icon, label, hint }) => (
          <button
            key={kind}
            type="button"
            onClick={() => p.onExport(kind)}
            className="flex items-center gap-3 rounded-[var(--radius-sm)] border border-[var(--border)] bg-transparent p-2.5 text-left text-[var(--fg)] hover:bg-[var(--surface-2)] pointer-coarse:p-3.5"
          >
            <Icon aria-hidden="true" size={18} />
            <span className="flex flex-col">
              <span className="text-[0.8125rem]">{label}</span>
              <span className="text-[0.6875rem] text-[var(--fg-muted)]">{hint}</span>
            </span>
          </button>
        ))}
      </div>
      <div className="mt-2 font-[family-name:var(--font-mono)] text-[10px] text-[var(--fg-muted)]">
        {p.fileName}
      </div>
    </>
  );
  const bar = (
    <div
      role="toolbar"
      aria-label={m.tools}
      data-testid="sketch-tools"
      data-sketch-menu=""
      style={varsOf(p.sketchStyle)}
      className={`nodrag nopan nowheel pointer-events-auto flex items-center gap-0.5 rounded-[var(--radius)] border border-[var(--border)] bg-[var(--surface)] p-1 text-[var(--fg)] shadow-[0_10px_30px_rgba(0,0,0,0.4)] ${
        p.phone
          ? "w-full flex-none flex-wrap rounded-b-none border-x-0 border-b-0 !px-3 !pt-2 !pb-[max(0.75rem,env(safe-area-inset-bottom))]"
          : coarse
            ? "fixed bottom-4 left-1/2 z-[70] w-[min(calc(100vw-1rem),48rem)] -translate-x-1/2 flex-wrap"
            : "absolute bottom-full left-0 mb-2 w-max max-w-[calc(100vw-1rem)] flex-wrap"
      }`}
    >
      {DRAW_TOOLS.map((t) => {
        const Icon = TOOL_ICONS[t];
        return (
          <button
            key={t}
            type="button"
            aria-label={m[t]}
            title={m[t]}
            aria-pressed={p.tool === t}
            className={toolButtonClass(p.tool === t)}
            onClick={() => p.onTool(t)}
          >
            <Icon aria-hidden="true" size={16} />
          </button>
        );
      })}
      <span aria-hidden="true" className="mx-1 h-5 w-px shrink-0 bg-[var(--border)]" />
      <div className="relative" data-sketch-menu="">
        <button
          type="button"
          aria-label={m.eraser}
          title={p.eraserMode === "area" ? m.eraserArea : m.eraserStroke}
          aria-pressed={p.tool === "eraser"}
          aria-haspopup="menu"
          aria-expanded={p.menu === "eraser"}
          className={`${toolButtonClass(p.tool === "eraser")} !w-auto gap-0.5 px-1.5`}
          onClick={() => {
            if (p.tool === "eraser") p.onMenu(p.menu === "eraser" ? null : "eraser");
            else p.onTool("eraser");
          }}
        >
          <Eraser aria-hidden="true" size={16} />
          <ChevronDown aria-hidden="true" size={10} />
        </button>
        {p.menu === "eraser" && (
          <div role="menu" aria-label={m.eraser} className={`${POPOVER} !w-52 left-0 ${side}`}>
            {(["stroke", "area"] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                role="menuitemradio"
                aria-checked={p.eraserMode === mode}
                onClick={() => {
                  p.onEraserMode(mode);
                  p.onMenu(null);
                }}
                className={MENU_ITEM}
              >
                <span className="flex-1">{mode === "area" ? m.eraserArea : m.eraserStroke}</span>
                {p.eraserMode === mode && <Check aria-hidden="true" size={14} />}
              </button>
            ))}
          </div>
        )}
      </div>
      <button
        type="button"
        aria-label={m.lasso}
        title={m.lasso}
        aria-pressed={p.tool === "lasso"}
        className={toolButtonClass(p.tool === "lasso")}
        onClick={() => p.onTool("lasso")}
      >
        <Lasso aria-hidden="true" size={16} />
      </button>
      <div className="relative" data-sketch-menu="">
        <button
          type="button"
          aria-label={m.shapes}
          title={`${m.shapes} · ${m.shapeNames[p.shape]}`}
          aria-pressed={p.tool === "shape"}
          aria-haspopup="menu"
          aria-expanded={p.menu === "shape"}
          className={`${toolButtonClass(p.tool === "shape")} !w-auto gap-0.5 px-1.5`}
          onClick={() => {
            if (p.tool === "shape") p.onMenu(p.menu === "shape" ? null : "shape");
            else p.onTool("shape");
          }}
        >
          <Shapes aria-hidden="true" size={16} />
          <ChevronDown aria-hidden="true" size={10} />
        </button>
        {p.menu === "shape" && (
          <div role="menu" aria-label={m.shapes} className={`${POPOVER} !w-56 left-0 ${side}`}>
            {SHAPES.map((k) => {
              const Icon = SHAPE_ICONS[k];
              return (
                <button
                  key={k}
                  type="button"
                  role="menuitemradio"
                  aria-checked={p.shape === k}
                  onClick={() => {
                    p.onShape(k);
                    p.onMenu(null);
                  }}
                  className={MENU_ITEM}
                >
                  <Icon aria-hidden="true" size={16} />
                  <span className="flex-1">{m.shapeNames[k]}</span>
                  {p.shape === k && <Check aria-hidden="true" size={14} />}
                </button>
              );
            })}
            <p className="m-0 mt-2 text-[0.6875rem] leading-snug text-[var(--fg-muted)]">
              {m.shapesNote}
            </p>
          </div>
        )}
      </div>
      <button
        type="button"
        aria-label={m.text}
        title={m.text}
        aria-pressed={p.tool === "text"}
        className={toolButtonClass(p.tool === "text")}
        onClick={() => p.onTool("text")}
      >
        <Type aria-hidden="true" size={16} />
      </button>
      {p.hasSelection && (
        <button
          type="button"
          aria-label={m.lassoDelete}
          title={m.lassoDelete}
          className={toolButtonClass(false)}
          onClick={p.onDeleteSelection}
        >
          <Trash2 aria-hidden="true" size={16} />
        </button>
      )}
      <span aria-hidden="true" className="mx-1 h-5 w-px shrink-0 bg-[var(--border)]" />
      <fieldset aria-label={m.width} className="m-0 flex gap-0.5 border-0 p-0">
        {WIDTH_STEPS.map((w, i) => (
          <button
            key={w}
            type="button"
            aria-label={`${m.width}: ${m.widths[w]}`}
            title={`${m.width}: ${m.widths[w]}`}
            aria-pressed={p.width === w}
            className={toolButtonClass(p.width === w)}
            onClick={() => p.onWidth(w)}
          >
            <span
              aria-hidden="true"
              style={{ width: 4 + i * 4, height: 4 + i * 4 }}
              className="rounded-full bg-current"
            />
          </button>
        ))}
      </fieldset>
      {coarse && (
        <button
          type="button"
          aria-label={m.undo}
          title={m.undo}
          disabled={!p.canUndo}
          className={`${toolButtonClass(false)} disabled:opacity-40`}
          onClick={p.onUndo}
        >
          <Undo2 aria-hidden="true" size={16} />
        </button>
      )}
      {coarse && <span className="flex-1" />}
      <div className="relative" data-sketch-menu="">
        <button
          type="button"
          aria-label={m.paper}
          title={m.paper}
          aria-haspopup="dialog"
          aria-expanded={p.menu === "paper"}
          className={`flex h-8 shrink-0 items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--control-border)] bg-transparent px-1.5 text-[var(--fg-muted)] hover:text-[var(--fg)] pointer-coarse:h-11 pointer-coarse:px-2.5 ${p.menu === "paper" ? "border-[var(--accent)]" : ""}`}
          onClick={() => p.onMenu(p.menu === "paper" ? null : "paper")}
        >
          <span
            aria-hidden="true"
            style={{ background: paperVar(p.paper) }}
            className="size-4 rounded-[3px] border border-[var(--control-border)]"
          />
          {coarse && <span className="text-[0.8125rem] text-[var(--fg)]">{m.paper}</span>}
          <ChevronDown aria-hidden="true" size={12} />
        </button>
        {p.menu === "paper" && (
          <div role="dialog" aria-label={m.paper} className={`${POPOVER} left-0 ${side}`}>
            <div className="mb-2 font-[family-name:var(--font-mono)] text-[10px] tracking-[1.5px] text-[var(--fg-muted)] uppercase">
              {m.style} · {m.styles[p.sketchStyle]}
            </div>
            <fieldset aria-label={m.style} className="m-0 grid grid-cols-3 gap-2 border-0 p-0">
              {SKETCH_STYLES.map((st) => {
                const pal = PALETTES[st];
                const on = p.sketchStyle === st;
                return (
                  <button
                    key={st}
                    type="button"
                    aria-pressed={on}
                    aria-label={m.styles[st]}
                    onClick={() => p.onStyle(st)}
                    className="flex flex-col items-center gap-1 border-0 bg-transparent p-0 text-[0.6875rem] leading-tight text-[var(--fg-muted)]"
                  >
                    <span
                      aria-hidden="true"
                      style={{ background: pal.paper.paper }}
                      className={`flex h-[52px] w-full flex-col justify-center gap-[5px] rounded-[var(--radius-sm)] border px-2.5 pointer-coarse:h-[60px] ${on ? "border-[var(--accent)] ring-1 ring-[var(--accent)]" : "border-[var(--control-border)]"}`}
                    >
                      {STYLE_SAMPLE.map(([c, w]) => (
                        <span
                          key={c}
                          style={{
                            background: pal.ink[st === "slate" && c === "info" ? "warn" : c],
                            width: w,
                          }}
                          className="h-[3px] rounded-full"
                        />
                      ))}
                    </span>
                    <span aria-hidden="true" className={on ? "font-medium text-[var(--fg)]" : ""}>
                      {m.styleShort[st]}
                    </span>
                  </button>
                );
              })}
            </fieldset>
            <div className="mt-3 mb-2 border-t border-[var(--border)] pt-2 font-[family-name:var(--font-mono)] text-[10px] tracking-[1.5px] text-[var(--fg-muted)] uppercase">
              {m.paper}
            </div>
            <div className="grid grid-cols-4 gap-2">
              {PAPERS.map((name) => (
                <button
                  key={name}
                  type="button"
                  aria-label={paperName(m, p.sketchStyle, name)}
                  aria-pressed={p.paper === name}
                  onClick={() => p.onPaper(name)}
                  className="flex flex-col items-center gap-1 border-0 bg-transparent p-0 text-[0.6875rem] text-[var(--fg-muted)]"
                >
                  <span
                    style={{ background: paperVar(name) }}
                    className={`flex h-10 w-full items-center justify-center rounded-[var(--radius-sm)] border text-[var(--sketch-ink-fg)] ${p.paper === name ? "border-[var(--accent)] ring-1 ring-[var(--accent)]" : "border-[var(--control-border)]"}`}
                  >
                    {p.paper === name && <Check aria-hidden="true" size={14} />}
                  </span>
                  <span className={p.paper === name ? "font-medium text-[var(--fg)]" : ""}>
                    {paperName(m, p.sketchStyle, name)}
                  </span>
                </button>
              ))}
            </div>
            <div className="mt-3 border-t border-[var(--border)] pt-2 font-[family-name:var(--font-mono)] text-[10px] tracking-[1.5px] text-[var(--fg-muted)] uppercase">
              {m.inkHeading.replace("{name}", inkName(m, p.sketchStyle, p.color))}
            </div>
            <div className="mt-1 flex justify-between">
              <InkButtons p={p} big />
            </div>
            <p className="m-0 mt-2 text-[0.6875rem] leading-snug text-[var(--fg-muted)]">
              {m.styleNote}
            </p>
          </div>
        )}
      </div>
      {!coarse && <span aria-hidden="true" className="mx-1 h-5 w-px shrink-0 bg-[var(--border)]" />}
      <fieldset
        aria-label={m.colors}
        className={`m-0 flex min-w-0 gap-0.5 border-0 p-0 ${coarse ? "order-last basis-full justify-between" : ""}`}
      >
        <InkButtons p={p} big={coarse} />
      </fieldset>
      {!coarse && (
        <>
          <span aria-hidden="true" className="mx-1 h-5 w-px shrink-0 bg-[var(--border)]" />
          <button
            type="button"
            aria-label={m.undo}
            title={m.undo}
            disabled={!p.canUndo}
            className={`${toolButtonClass(false)} disabled:opacity-40`}
            onClick={p.onUndo}
          >
            <Undo2 aria-hidden="true" size={16} />
          </button>
        </>
      )}
      {!p.phone && (
        <div className="relative" data-sketch-menu="">
          <button
            type="button"
            aria-haspopup="menu"
            aria-expanded={p.menu === "export"}
            onClick={() => p.onMenu(p.menu === "export" ? null : "export")}
            className={`flex h-8 shrink-0 items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--control-border)] bg-transparent px-2 text-[0.8125rem] text-[var(--fg)] pointer-coarse:h-11 pointer-coarse:px-3 ${p.menu === "export" ? "border-[var(--accent)]" : ""}`}
          >
            <Download aria-hidden="true" size={14} />
            {m.exportLabel}
            <ChevronDown aria-hidden="true" size={12} />
          </button>
          {p.menu === "export" && !coarse && (
            <div role="menu" aria-label={m.exportTitle} className={`${POPOVER} right-0 ${side}`}>
              {exportList}
            </div>
          )}
        </div>
      )}
      {!p.phone && (
        <button
          type="button"
          onClick={p.onDone}
          className="ml-0.5 h-8 shrink-0 rounded-[var(--radius-sm)] border-0 bg-[var(--primary)] px-3 text-[0.8125rem] font-medium text-[var(--primary-fg)] pointer-coarse:h-11 pointer-coarse:px-4"
        >
          {m.done}
        </button>
      )}
      <span
        role={p.full || p.status === "error" || p.exportFailed ? "alert" : "status"}
        className="px-1.5 text-[0.6875rem] text-[var(--fg-muted)]"
      >
        {p.exportFailed
          ? m.exportFailed
          : p.full
            ? m.full
            : p.status === "saving"
              ? m.saving
              : p.status === "saved"
                ? m.saved
                : p.status === "error"
                  ? m.saveFailed
                  : ""}
      </span>
    </div>
  );
  const sheet =
    coarse && p.menu === "export" && typeof document !== "undefined"
      ? createPortal(
          <div
            data-sketch-menu=""
            style={varsOf(p.sketchStyle)}
            className="fixed inset-0 z-[80] flex items-end"
          >
            <div
              aria-hidden="true"
              className="absolute inset-0 bg-black/60"
              onPointerDown={() => p.onMenu(null)}
            />
            <div
              role="menu"
              aria-label={m.exportTitle}
              className="relative w-full rounded-t-[var(--radius)] border border-[var(--border)] bg-[var(--surface)] p-4 pb-8 text-[var(--fg)]"
            >
              {exportList}
            </div>
          </div>,
          document.body,
        )
      : null;
  if (p.phone) {
    return (
      <>
        {bar}
        {sheet}
      </>
    );
  }
  return coarse && typeof document !== "undefined" ? (
    <>
      {createPortal(bar, document.body)}
      {sheet}
    </>
  ) : (
    bar
  );
}

/** The static card: the title, the strokes on paper and, when allowed, the way to start drawing. */
function SketchCard({
  node,
  sketch,
  selected,
}: {
  node: CanvasNode;
  sketch: SketchContent;
  selected?: boolean;
}) {
  const { messages, canDrawSketch, onEditSketch } = useCanvasUi();
  const m = messages.sketch;
  const canDraw = canDrawSketch && !node.proposal;
  // with a finger there is no hover or double-click habit: the way in is always on the card
  const coarse = useCoarsePointer();
  const theme = useHostTheme();
  const style = styleFor(sketch.style, theme);
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId="sketch-node"
      style={varsOf(style)}
      className="flex h-full w-full flex-col overflow-hidden"
    >
      <Header title={<PaperLabel text={sketch.title} />}>
        {canDraw && (selected || coarse) && (
          <button
            type="button"
            onClick={() => onEditSketch?.(node.id)}
            className="nodrag nopan ml-auto flex h-5 shrink-0 items-center gap-1 rounded-[var(--radius-sm)] border-0 bg-transparent px-1.5 text-[11px] font-medium text-[var(--accent)] hover:underline pointer-coarse:h-9 pointer-coarse:px-3"
          >
            <Pencil aria-hidden="true" size={12} />
            {m.draw}
          </button>
        )}
      </Header>
      <div
        role="img"
        aria-label={sketch.title || m.node}
        data-sketch-style={style}
        onDoubleClick={canDraw ? () => onEditSketch?.(node.id) : undefined}
        style={{ background: paperVar(sketch.paper) }}
        className="relative min-h-0 flex-1"
      >
        <svg
          viewBox={`0 0 ${SPACE_WIDTH} ${sketch.h}`}
          preserveAspectRatio="xMidYMid meet"
          className="absolute inset-0 size-full"
          aria-hidden="true"
        >
          <Drawing content={sketch} />
        </svg>
        {sketch.strokes.length === 0 && sketch.texts.length === 0 && (
          <span className="pointer-events-none absolute inset-0 flex items-center justify-center text-[11px] text-[var(--sketch-ink-fg)] opacity-40">
            {m.empty}
          </span>
        )}
      </div>
    </NodeShell>
  );
}

interface EditorProps {
  node: CanvasNode;
  initial: SketchContent;
  /** The drawing as the board has it now (it changes when someone else saves). */
  stored: SketchContent;
  /** Saves `content` (what changed since `base`) and gives back the drawing as stored now. */
  onSave: (nodeId: string, content: SketchContent, base: SketchContent) => Promise<SketchContent>;
  /** The drawing is saved and the editor can go. */
  onClose: (content: SketchContent) => void;
}

/** The point of a pointer event in sketch space, through the SVG's own matrix (zoom-proof). */
/** How far outside the selection box a press still grabs it, in space units. */
const GRAB = 12;

/** Flat x, y, pressure triples as an SVG polyline. */
const polyline = (pts: readonly number[]): string => {
  let d = "";
  for (let i = 0; i + 1 < pts.length; i += 3) d += `${i === 0 ? "M" : "L"}${pts[i]} ${pts[i + 1]}`;
  return d;
};
/** The lasso's triples as the x, y pairs of its polygon. */
const lassoPolygon = (pts: readonly number[]): number[] => pts.filter((_, i) => i % 3 !== 2);

function spaceOf(svg: SVGSVGElement, e: { clientX: number; clientY: number }, h: number) {
  const ctm = typeof svg.getScreenCTM === "function" ? svg.getScreenCTM() : null;
  if (ctm && typeof svg.createSVGPoint === "function") {
    const pt = svg.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    const q = pt.matrixTransform(ctm.inverse());
    return {
      x: Math.min(SPACE_WIDTH, Math.max(0, Math.round(q.x))),
      y: Math.min(h, Math.max(0, Math.round(q.y))),
    };
  }
  return toSpace(e.clientX, e.clientY, svg.getBoundingClientRect(), h);
}

/** The text being typed: `index` is null for a new one that is not in the drawing yet. */
interface TextEdit {
  index: number | null;
  /** The text being edited as it was when the box opened (found again by identity at commit). */
  orig?: SketchText;
  x: number;
  y: number;
  s: number;
  c: InkColor;
  value: string;
}

/** Where a sketch-space point lies in the wrapper, in layout pixels (zoom-proof: no screen maths). */
function layoutOf(svg: SVGSVGElement | null, h: number) {
  const cw = svg?.clientWidth || 360;
  const ch = svg?.clientHeight || (360 * h) / SPACE_WIDTH;
  const k = Math.min(cw / SPACE_WIDTH, ch / h);
  return { k, ox: (cw - SPACE_WIDTH * k) / 2, oy: (ch - h * k) / 2 };
}

/** What the pointer in contact is doing: drawing, erasing, a lasso, a shape, or moving a selection. */
type LiveMode = "draw" | "erase" | "lasso" | "shape" | "move";
interface Live {
  id: number;
  type: string;
  mode: LiveMode;
  /** The eraser cuts through strokes instead of removing them whole. */
  area: boolean;
  color: InkColor;
  w: number;
  t?: StrokeTool;
  pts: number[];
  erased: boolean;
  /** Where a shape started; for a move or the eraser, the last point it reached. */
  x0: number;
  y0: number;
}

/** The field a text is typed in, over the drawing, with the A-/A+ size chip above it (Pen E99a). */
function TextField({
  edit,
  h,
  svg,
  onChange,
  onSize,
  onCommit,
}: {
  edit: TextEdit;
  h: number;
  svg: SVGSVGElement | null;
  onChange: (value: string) => void;
  onSize: (delta: number) => void;
  onCommit: () => void;
}) {
  const { messages } = useCanvasUi();
  const m = messages.sketch;
  const { k, ox, oy } = layoutOf(svg, h);
  const left = ox + edit.x * k;
  const top = oy + edit.y * k;
  const font = textFontSize(edit) * k;
  const chipButton =
    "flex h-6 min-w-6 items-center justify-center rounded-[var(--radius-sm)] border-0 bg-transparent px-1 text-[11px] font-semibold text-[var(--fg)] hover:bg-[var(--surface-2)] disabled:opacity-40 pointer-coarse:h-9 pointer-coarse:min-w-9";
  return (
    <>
      <div
        data-testid="sketch-text-chip"
        role="group"
        aria-label={m.textSize}
        style={{ left, top: Math.max(0, top - 6), transform: "translateY(-100%)" }}
        className="nodrag nopan absolute z-10 flex items-center gap-0.5 rounded-[var(--radius-sm)] bg-[var(--surface)] p-0.5 text-[var(--fg)] shadow-[0_4px_14px_rgba(0,0,0,0.4)]"
        onPointerDown={(e) => e.stopPropagation()}
        onMouseDown={(e) => e.preventDefault()}
      >
        <button
          type="button"
          aria-label={m.textSmaller}
          title={m.textSmaller}
          disabled={edit.s <= MIN_TEXT_SIZE}
          className={chipButton}
          onClick={() => onSize(-TEXT_SIZE_STEP)}
        >
          A-
        </button>
        <span className="min-w-7 rounded-[var(--radius-sm)] bg-[var(--surface-2)] px-1 text-center font-[family-name:var(--font-mono)] text-[11px]">
          {edit.s}
        </span>
        <button
          type="button"
          aria-label={m.textBigger}
          title={m.textBigger}
          disabled={edit.s >= MAX_TEXT_SIZE}
          className={chipButton}
          onClick={() => onSize(TEXT_SIZE_STEP)}
        >
          A+
        </button>
      </div>
      <input
        autoFocus
        type="text"
        value={edit.value}
        maxLength={MAX_TEXT_CHARS}
        aria-label={m.textBox}
        placeholder={m.textPlaceholder}
        style={{
          left,
          top,
          fontSize: font,
          color: inkVar(edit.c),
          width: `${Math.max(6, edit.value.length + 1)}ch`,
          fontFamily: "var(--font-text), system-ui, sans-serif",
        }}
        className="nodrag nopan nowheel absolute m-0 max-w-full border border-dashed border-[var(--accent)] bg-transparent p-0 leading-[1.25] italic outline-none placeholder:text-[var(--fg-muted)] placeholder:opacity-60"
        onPointerDown={(e) => e.stopPropagation()}
        onChange={(e) => onChange(e.target.value)}
        onBlur={onCommit}
        onKeyDown={(e) => {
          // typing belongs to the box: the board's shortcuts (a, c, Delete...) never see it. Esc is
          // handled by the editor's own capture listener.
          if (e.key !== "Escape") e.stopPropagation();
          if (e.key === "Enter") {
            e.preventDefault();
            onCommit();
          }
        }}
      />
    </>
  );
}

function SketchEditor({ node, initial, stored, onSave, onClose }: EditorProps) {
  const { messages } = useCanvasUi();
  const m = messages.sketch;
  const [content, setContent] = useState(initial);
  const contentRef = useRef(initial);
  /** The drawing as the server last had it: what this editor's changes are measured from. */
  const baseRef = useRef(initial);
  const [history, setHistory] = useState<History>(emptyHistory);
  const historyRef = useRef(history);
  const [tool, setTool] = useState<Tool>("pen");
  const [color, setColor] = useState<InkColor>("fg");
  const [eraserMode, setEraserMode] = useState<EraserMode>("stroke");
  const [shape, setShape] = useState<ShapeKind>("line");
  const [width, setWidth] = useState<WidthStep>("medium");
  const [selection, setSelectionState] = useState<Selection>(emptySelection);
  const selectionRef = useRef(selection);
  const setSelection = useCallback((sel: Selection) => {
    selectionRef.current = sel;
    setSelectionState(sel);
  }, []);
  const settingsRef = useRef({ eraserMode, shape, width });
  settingsRef.current = { eraserMode, shape, width };
  const [menu, setMenu] = useState<Menu>(null);
  const menuRef = useRef<Menu>(null);
  menuRef.current = menu;
  const [exportFailed, setExportFailed] = useState(false);
  const [textEdit, setTextEdit] = useState<TextEdit | null>(null);
  const textEditRef = useRef<TextEdit | null>(null);
  const textSize = useRef(DEFAULT_TEXT_SIZE);
  const [full, setFull] = useState(false);
  const [status, setStatus] = useState<SaveState>("idle");

  const svgRef = useRef<SVGSVGElement>(null);
  const liveRef = useRef<SVGPathElement>(null);
  const lassoRef = useRef<SVGPathElement>(null);
  const live = useRef<Live | null>(null);
  const predicted = useRef<number[]>([]);
  const frame = useRef(0);
  const dirty = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const chain = useRef<Promise<boolean>>(Promise.resolve(true));
  const toolRef = useRef(tool);
  toolRef.current = tool;
  const colorRef = useRef(color);
  colorRef.current = color;
  const onSaveRef = useRef(onSave);
  onSaveRef.current = onSave;
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const flush = useCallback((): Promise<boolean> => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    chain.current = chain.current.then(async () => {
      if (!dirty.current) return true;
      const snapshot = contentRef.current;
      setStatus("saving");
      try {
        const merged = await onSaveRef.current(node.id, snapshot, baseRef.current);
        baseRef.current = merged;
        // Others' strokes come in; what was drawn here during the save is kept on top.
        const now = contentRef.current;
        let next = now === snapshot ? reuse(merged, now) : rebase(now, snapshot, merged);
        // the server trims the title; the field keeps what is being typed ("Pier " before "2")
        if (next.title !== now.title && next.title === now.title.trim()) {
          next = { ...next, title: now.title };
        }
        if (now === snapshot) dirty.current = false;
        if (next !== now) {
          contentRef.current = next;
          setContent(next);
        }
        setStatus("saved");
        return true;
      } catch {
        setStatus("error");
        return false;
      }
    });
    return chain.current;
  }, [node.id]);

  const scheduleSave = useCallback(() => {
    dirty.current = true;
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void flush(), SAVE_DEBOUNCE_MS);
  }, [flush]);

  /**
   * Every change to the drawing goes through here. `undoable` records it as an undo step; `extend`
   * makes it part of the last step (an eraser drag).
   */
  const apply = useCallback(
    (next: SketchContent, opts: { undoable?: boolean; extend?: boolean } = {}) => {
      if (opts.undoable) {
        historyRef.current = remember(historyRef.current, {
          before: snapshotOf(contentRef.current),
          after: snapshotOf(next),
        });
        setHistory(historyRef.current);
      } else if (opts.extend) {
        historyRef.current = extendLast(historyRef.current, snapshotOf(next));
        setHistory(historyRef.current);
      }
      contentRef.current = next;
      setContent(next);
      scheduleSave();
    },
    [scheduleSave],
  );

  // Someone else saved: their strokes join the page under the pen, and what was drawn here and not
  // saved yet stays on top. Not while a text is being edited (its index must not move under it); the
  // next save brings the rest.
  const seenStored = useRef(stored);
  useEffect(() => {
    if (stored === seenStored.current || textEditRef.current?.index != null) return;
    seenStored.current = stored;
    const now = contentRef.current;
    const next = rebase(now, baseRef.current, stored);
    baseRef.current = stored;
    if (next !== now) {
      // the indexes the lasso holds may have moved under it
      setSelection(emptySelection());
      contentRef.current = next;
      setContent(next);
    }
  }, [stored]);

  const changeEdit = (e: TextEdit | null) => {
    textEditRef.current = e;
    setTextEdit(e);
  };

  /** The text being typed joins the drawing (one undo step); a blank one removes or never exists. */
  const commitText = useCallback(() => {
    const e = textEditRef.current;
    if (!e) return;
    textEditRef.current = null;
    setTextEdit(null);
    const before = contentRef.current;
    if (e.index === null) {
      if (e.value.trim() === "") return;
      const next = addText(before, { x: e.x, y: e.y, s: e.s, c: e.c, t: e.value });
      if (!next) setFull(true);
      else {
        apply(next, { undoable: true });
        setFull(false);
      }
      return;
    }
    // A save may have reordered the texts while the box was open (an edit is stored as remove +
    // add): the text is found again by identity, never by its old position.
    const index = e.orig ? before.texts.indexOf(e.orig) : e.index;
    const old = before.texts[index];
    if (!old) {
      // it was erased elsewhere meanwhile: what was typed becomes a new text
      if (e.value.trim() !== "" && e.orig?.t !== e.value) {
        const next = addText(before, { x: e.x, y: e.y, s: e.s, c: e.c, t: e.value });
        if (next) apply(next, { undoable: true });
      }
      return;
    }
    if (old.t === e.value && old.s === e.s) return;
    apply(setText(before, index, { ...old, s: e.s, t: e.value }), { undoable: true });
  }, [apply]);

  const phone = usePhoneEditor();
  const theme = useHostTheme();
  const sketchStyle = styleFor(content.style, theme);
  const exit = useCallback(async () => {
    live.current = null;
    commitText();
    if (await flush()) onCloseRef.current(contentRef.current);
  }, [flush, commitText]);

  // Esc closes the open menu, else ends the text being typed, else leaves the editor (and nothing
  // else: the canvas never sees it).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      if (menuRef.current) setMenu(null);
      else if (textEditRef.current) commitText();
      else void exit();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [exit, commitText]);

  // A press outside the open menu closes it.
  useEffect(() => {
    if (!menu) return;
    const onDown = (e: PointerEvent) => {
      if (!(e.target as Element | null)?.closest?.("[data-sketch-menu]")) setMenu(null);
    };
    document.addEventListener("pointerdown", onDown, true);
    return () => document.removeEventListener("pointerdown", onDown, true);
  }, [menu]);

  // What the drawing is saved with if the editor is torn down (the board unmounts, the node goes).
  useEffect(
    () => () => {
      if (frame.current) cancelAnimationFrame(frame.current);
      if (dirty.current) void flush();
    },
    [flush],
  );

  // No scroll bounce while drawing.
  useEffect(() => {
    const el = document.documentElement;
    const before = el.style.overscrollBehavior;
    el.style.overscrollBehavior = "none";
    return () => {
      el.style.overscrollBehavior = before;
    };
  }, []);

  // Native listeners the surface needs. The canvas pans through mouse and touch events (d3-zoom),
  // which pointer events cannot stop: a mouse or a stroke in progress must not pan it, but with a
  // pen around, a touch must (one finger pans, two zoom). Safari's pinch gesture must not zoom the page.
  useEffect(() => {
    const el = svgRef.current;
    if (!el) return;
    // With the text tool the press must not move focus either: the board's node is focusable, and a
    // default mousedown would hand it the focus right after the text box took it (blur = commit of an
    // empty box = no box at all). React's own onMouseDown never runs here (this stops the event
    // before the root), so the default is prevented in this listener.
    const stop = (e: Event) => {
      e.stopPropagation();
      if (toolRef.current === "text") e.preventDefault();
    };
    const onTouch = (e: Event) => {
      if (!penSeen() || live.current) e.stopPropagation();
    };
    const noGesture = (e: Event) => e.preventDefault();
    el.addEventListener("mousedown", stop);
    el.addEventListener("touchstart", onTouch, { passive: true });
    el.addEventListener("gesturestart", noGesture);
    el.addEventListener("gesturechange", noGesture);
    return () => {
      el.removeEventListener("mousedown", stop);
      el.removeEventListener("touchstart", onTouch);
      el.removeEventListener("gesturestart", noGesture);
      el.removeEventListener("gesturechange", noGesture);
    };
  }, []);

  const paint = useCallback(() => {
    frame.current = 0;
    const l = live.current;
    const path = liveRef.current;
    const lasso = lassoRef.current;
    if (!path || !lasso) return;
    lasso.setAttribute("d", l?.mode === "lasso" && l.pts.length >= 6 ? `${polyline(l.pts)}Z` : "");
    if (!l || (l.mode !== "draw" && l.mode !== "shape") || l.pts.length === 0) {
      path.setAttribute("d", "");
      return;
    }
    const pts =
      l.mode === "draw" && predicted.current.length ? [...l.pts, ...predicted.current] : l.pts;
    const stroke: Stroke = { c: l.color, w: l.w, p: pts, ...(l.t ? { t: l.t } : {}) };
    path.setAttribute("fill", inkVar(l.color));
    path.setAttribute("fill-opacity", String(strokeOpacity(stroke)));
    path.setAttribute("d", strokePath(stroke, l.mode === "draw"));
  }, []);
  const schedulePaint = useCallback(() => {
    if (!frame.current) frame.current = requestAnimationFrame(paint);
  }, [paint]);

  const eraseOne = (l: Live, x: number, y: number): boolean => {
    const before = contentRef.current;
    const next = l.area ? eraseAreaAt(before, x, y) : eraseAt(before, x, y);
    if (next === null) {
      setFull(true);
      return false;
    }
    if (next === before) return true;
    // erasing renumbers the strokes: a selection would point at the wrong ones
    setSelection(emptySelection());
    apply(next, l.erased ? { extend: true } : { undoable: true });
    l.erased = true;
    setFull(false);
    return true;
  };

  /** Erases from the last point to this one: a fast swipe leaves gaps wider than the eraser. */
  const erase = (l: Live, x: number, y: number) => {
    const steps = Math.max(1, Math.ceil(Math.hypot(x - l.x0, y - l.y0) / ERASER_RADIUS));
    for (let i = 1; i <= steps; i++) {
      const ok = eraseOne(l, l.x0 + ((x - l.x0) * i) / steps, l.y0 + ((y - l.y0) * i) / steps);
      if (!ok) break;
    }
    l.x0 = x;
    l.y0 = y;
  };

  /** The live stroke becomes part of the drawing (one undo step). False when the sketch is full. */
  const commitLive = (l: Live): boolean => {
    if (l.pts.length < 3) return true;
    const next = addStroke(contentRef.current, {
      c: l.color,
      w: l.w,
      p: l.pts,
      ...(l.t ? { t: l.t } : {}),
    });
    if (!next) {
      setFull(true);
      return false;
    }
    apply(next, { undoable: true });
    setFull(false);
    return true;
  };

  const samples = (e: ReactPointerEvent<SVGSVGElement>): PointerEvent[] => {
    const native = e.nativeEvent;
    const list = typeof native.getCoalescedEvents === "function" ? native.getCoalescedEvents() : [];
    return list.length > 0 ? list : [native];
  };

  const onPointerDown = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (e.pointerType === "pen") markPenSeen();
    // Palm rejection: with a pen around a touch never draws; the canvas pans and zooms with it.
    if (e.pointerType === "touch" && penSeen()) return;
    if (e.pointerType === "mouse" && e.button !== 0 && e.button !== 5) return;
    if (toolRef.current === "text" && !live.current) {
      const svg = svgRef.current;
      if (!svg) return;
      const at = spaceOf(svg, e, contentRef.current.h);
      commitText();
      const hit = textAt(contentRef.current, at.x, at.y);
      const old = hit >= 0 ? contentRef.current.texts[hit] : undefined;
      changeEdit(
        old
          ? { index: hit, orig: old, x: old.x, y: old.y, s: old.s, c: old.c, value: old.t }
          : {
              index: null,
              x: at.x,
              y: Math.max(0, at.y - textSize.current * TEXT_SCALE * 0.6),
              s: textSize.current,
              c: colorRef.current,
              value: "",
            },
      );
      return;
    }
    // A stroke is on: a second finger (or a palm landing late) is ignored, the first one goes on.
    if (live.current) return;
    const svg = svgRef.current;
    if (!svg) return;
    // The pen's own eraser end or barrel button (where the browser reports it) erases as well.
    const penEraser = (e.buttons & 32) !== 0 || e.button === 5;
    const at = spaceOf(svg, e, contentRef.current.h);
    const t = toolRef.current;
    const set = settingsRef.current;
    const sel = selectionRef.current;
    const box = t === "lasso" ? selectionBox(contentRef.current, sel) : null;
    const mode: LiveMode = penEraser
      ? "erase"
      : t === "eraser"
        ? "erase"
        : t === "lasso"
          ? box &&
            at.x >= box.x - GRAB &&
            at.x <= box.x + box.w + GRAB &&
            at.y >= box.y - GRAB &&
            at.y <= box.y + box.h + GRAB
            ? "move"
            : "lasso"
          : t === "shape"
            ? "shape"
            : "draw";
    if (mode === "lasso") setSelection(emptySelection());
    const drawTool = isDrawTool(t) ? t : "pen";
    const l: Live = {
      id: e.pointerId,
      type: e.pointerType,
      mode,
      area: !penEraser && set.eraserMode === "area",
      color: colorRef.current,
      w: widthOf(mode === "shape" ? "shape" : drawTool, set.width),
      t: mode === "shape" ? "shape" : toolOf(drawTool),
      pts: [],
      erased: false,
      x0: at.x,
      y0: at.y,
    };
    live.current = l;
    predicted.current = [];
    try {
      svg.setPointerCapture(e.pointerId);
    } catch {
      /* a synthetic pointer has nothing to capture */
    }
    if (mode === "erase") erase(l, at.x, at.y);
    else if (mode === "draw" || mode === "lasso") {
      pushPoint(l.pts, at.x, at.y, pressureOf(e.pointerType, e.pressure));
      schedulePaint();
    }
  };

  const onPointerMove = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (e.pointerType === "pen") markPenSeen();
    const l = live.current;
    const svg = svgRef.current;
    if (!l || !svg || l.id !== e.pointerId) return;
    const h = contentRef.current.h;
    if (l.mode === "shape" || l.mode === "move") {
      const at = spaceOf(svg, e.nativeEvent, h);
      if (l.mode === "shape") {
        l.pts = shapePoints(settingsRef.current.shape, l.x0, l.y0, at.x, at.y, l.w);
        schedulePaint();
      } else {
        // by steps from the drawing as it is now: a save arriving mid-drag (its strokes rebased in,
        // the selection dropped) is never written over by an older copy
        const before = contentRef.current;
        const next = moveSelection(before, selectionRef.current, at.x - l.x0, at.y - l.y0);
        l.x0 = at.x;
        l.y0 = at.y;
        if (next !== before) {
          apply(next, l.erased ? { extend: true } : { undoable: true });
          l.erased = true;
        }
      }
      return;
    }
    for (const s of samples(e)) {
      const at = spaceOf(svg, s, h);
      if (l.mode === "erase") erase(l, at.x, at.y);
      else {
        const pressure = pressureOf(l.type, s.pressure);
        if (l.mode === "draw" && l.pts.length / 3 >= MAX_POINTS_PER_STROKE) {
          // The stroke is as long as one may be: it is kept as it is and the line goes on in a new
          // stroke from its last point, so nothing stops under the pen.
          const tail = l.pts.slice(-3);
          if (!commitLive(l)) continue;
          l.pts = tail;
        }
        pushPoint(l.pts, at.x, at.y, pressure);
      }
    }
    if (l.mode === "draw") {
      // Predicted samples only shorten the visible lag: they are never stored.
      const guess =
        typeof e.nativeEvent.getPredictedEvents === "function"
          ? e.nativeEvent.getPredictedEvents()
          : [];
      predicted.current = guess.flatMap((s) => {
        const at = spaceOf(svg, s, h);
        return [at.x, at.y, pressureOf(l.type, s.pressure)];
      });
    }
    if (l.mode === "draw" || l.mode === "lasso") schedulePaint();
  };

  const finish = (e: ReactPointerEvent<SVGSVGElement>, cancelled: boolean) => {
    const l = live.current;
    if (!l || l.id !== e.pointerId) return;
    live.current = null;
    predicted.current = [];
    try {
      svgRef.current?.releasePointerCapture(e.pointerId);
    } catch {
      /* already released */
    }
    if (!cancelled && (l.mode === "draw" || l.mode === "shape")) commitLive(l);
    if (!cancelled && l.mode === "lasso") {
      setSelection(lassoSelect(contentRef.current, lassoPolygon(l.pts)));
    }
    schedulePaint();
  };

  const sizeStep = (delta: number) => {
    const e = textEditRef.current;
    if (!e) return;
    const s = clampTextSize(e.s + delta);
    textSize.current = s;
    changeEdit({ ...e, s });
  };

  const exportAs = async (kind: "png" | "svg") => {
    commitText();
    setMenu(null);
    setExportFailed(false);
    const name = exportName(m.node, contentRef.current.title);
    try {
      if (kind === "svg") downloadSvg(contentRef.current, name, sketchStyle);
      else await downloadPng(contentRef.current, name, sketchStyle);
    } catch {
      setExportFailed(true);
    }
  };

  const onUndo = () => {
    commitText();
    // A step whose change is already gone (someone else erased that stroke) is used up silently:
    // the next one that changes something is undone, and the history never jams.
    let r = undo(historyRef.current, contentRef.current);
    while (r.content === contentRef.current && r.history.past.length > 0) {
      r = undo(r.history, contentRef.current);
    }
    historyRef.current = r.history;
    setHistory(r.history);
    setSelection(emptySelection());
    if (r.content === contentRef.current) return;
    contentRef.current = r.content;
    setContent(r.content);
    setFull(false);
    scheduleSave();
  };

  const selBox = tool === "lasso" ? selectionBox(content, selection) : null;
  const tools = (
    <SketchTools
      tool={tool}
      color={color}
      paper={content.paper}
      sketchStyle={sketchStyle}
      menu={menu}
      canUndo={history.past.length > 0}
      status={status}
      full={full}
      exportFailed={exportFailed}
      fileName={exportName(m.node, content.title)}
      eraserMode={eraserMode}
      shape={shape}
      width={width}
      hasSelection={!isEmptySelection(selection)}
      onEraserMode={setEraserMode}
      onShape={setShape}
      onWidth={setWidth}
      onDeleteSelection={() => {
        apply(deleteSelection(contentRef.current, selectionRef.current), { undoable: true });
        setSelection(emptySelection());
      }}
      onTool={(t) => {
        commitText();
        setSelection(emptySelection());
        setMenu(null);
        setTool(t);
      }}
      onColor={(c) => {
        setColor(c);
        // with the lasso holding something, an ink recolours it
        if (toolRef.current === "lasso" && !isEmptySelection(selectionRef.current)) {
          const next = recolorSelection(contentRef.current, selectionRef.current, c);
          if (
            next.strokes !== contentRef.current.strokes ||
            next.texts !== contentRef.current.texts
          ) {
            apply(next, { undoable: true });
          }
        }
      }}
      onPaper={(p) => {
        apply({ ...contentRef.current, paper: p });
        setMenu(null);
      }}
      onStyle={(st) => {
        // only the colours change: every stroke and text keeps its token
        apply({ ...contentRef.current, style: st });
        if (!PALETTES[st].inks.includes(colorRef.current)) setColor("fg");
      }}
      onMenu={(next) => {
        commitText();
        setExportFailed(false);
        setMenu(next);
      }}
      onExport={(kind) => void exportAs(kind)}
      onUndo={onUndo}
      onDone={() => void exit()}
      phone={phone}
    />
  );
  const surface = (
    <div
      style={{ background: paperVar(content.paper) }}
      data-sketch-style={sketchStyle}
      className={`relative min-h-0 flex-1 overflow-hidden ${phone ? "rounded-[var(--radius)]" : "rounded-b-[var(--radius)]"}`}
    >
      <svg
        ref={svgRef}
        data-testid="sketch-surface"
        viewBox={`0 0 ${SPACE_WIDTH} ${content.h}`}
        preserveAspectRatio="xMidYMid meet"
        role="group"
        aria-label={m.surface}
        className="rj-sketch-surface nodrag absolute inset-0 size-full"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={(e) => finish(e, false)}
        onPointerCancel={(e) => finish(e, true)}
        onContextMenu={(e) => e.preventDefault()}
        onDragStart={(e) => e.preventDefault()}
        style={
          {
            cursor:
              tool === "eraser"
                ? "cell"
                : tool === "text"
                  ? "text"
                  : tool === "lasso"
                    ? "default"
                    : "crosshair",
          } as CSSProperties
        }
      >
        <Drawing content={content} skipText={textEdit?.index ?? null} />
        <path ref={liveRef} d="" fill={inkVar(color)} data-testid="sketch-live" />
        <path
          ref={lassoRef}
          d=""
          fill="none"
          stroke="var(--accent)"
          strokeWidth={2}
          strokeDasharray="6 5"
          vectorEffect="non-scaling-stroke"
          data-testid="sketch-lasso"
        />
        {selBox && (
          <rect
            x={selBox.x - 6}
            y={selBox.y - 6}
            width={selBox.w + 12}
            height={selBox.h + 12}
            fill="var(--accent)"
            fillOpacity={0.06}
            stroke="var(--accent)"
            strokeWidth={1.5}
            strokeDasharray="5 4"
            vectorEffect="non-scaling-stroke"
            style={{ cursor: "move" }}
            data-testid="sketch-selection"
          />
        )}
      </svg>
      {textEdit && (
        <TextField
          edit={textEdit}
          h={content.h}
          svg={svgRef.current}
          onChange={(value) => changeEdit({ ...textEdit, value })}
          onSize={sizeStep}
          onCommit={commitText}
        />
      )}
    </div>
  );

  if (phone && typeof document !== "undefined") {
    // The whole screen is the page (Pen M99a-c): close, title and Export on top, the page, the bar.
    return (
      <>
        <div className="h-full w-full" />
        {createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label={m.node}
            data-testid="sketch-phone"
            data-sketch-menu=""
            style={{ touchAction: "none", ...varsOf(sketchStyle) }}
            className="fixed inset-0 z-[65] flex h-dvh flex-col bg-[var(--bg)] text-[var(--fg)]"
          >
            <div className="flex flex-none items-center gap-2 px-3 pt-[max(0.5rem,env(safe-area-inset-top))] pb-2">
              <button
                type="button"
                aria-label={m.done}
                onClick={() => void exit()}
                className="flex size-11 shrink-0 items-center justify-center rounded-[var(--radius-sm)] border-0 bg-transparent text-[var(--fg)]"
              >
                <X aria-hidden="true" size={22} />
              </button>
              <div className="flex min-w-0 flex-1 flex-col items-center">
                <MonoLabel>{m.node}</MonoLabel>
                <input
                  type="text"
                  value={content.title}
                  maxLength={MAX_TITLE}
                  aria-label={m.titleLabel}
                  placeholder={m.titlePlaceholder}
                  onChange={(e) => apply({ ...contentRef.current, title: e.target.value })}
                  className="w-full min-w-0 border-0 bg-transparent text-center text-[0.9375rem] font-medium text-[var(--fg)] outline-none placeholder:text-[var(--fg-muted)]"
                />
              </div>
              <button
                type="button"
                aria-haspopup="menu"
                aria-expanded={menu === "export"}
                onClick={() => {
                  commitText();
                  setExportFailed(false);
                  setMenu(menu === "export" ? null : "export");
                }}
                className="flex h-11 shrink-0 items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--control-border)] bg-transparent px-3 text-[0.8125rem] text-[var(--fg)]"
              >
                <Download aria-hidden="true" size={14} />
                {m.exportLabel}
              </button>
            </div>
            <div className="flex min-h-0 flex-1 flex-col px-3 pb-3">{surface}</div>
            {tools}
          </div>,
          document.body,
        )}
      </>
    );
  }

  return (
    <NodeShell
      proposal={null}
      selected
      testId="sketch-node"
      style={varsOf(sketchStyle)}
      className="relative flex h-full w-full flex-col !overflow-visible ring-2 ring-[var(--accent)]"
    >
      {tools}
      <Header
        title={
          <>
            <MonoLabel className="shrink-0">{m.node} ·</MonoLabel>
            <input
              type="text"
              value={content.title}
              maxLength={MAX_TITLE}
              aria-label={m.titleLabel}
              placeholder={m.titlePlaceholder}
              onChange={(e) => apply({ ...contentRef.current, title: e.target.value })}
              className="nodrag nopan nowheel min-w-0 flex-1 border-0 bg-transparent font-[family-name:var(--font-mono)] text-[10px] tracking-[1.5px] text-[var(--fg-muted)] uppercase outline-none placeholder:text-[var(--fg-muted)] placeholder:opacity-60 focus-visible:text-[var(--fg)]"
            />
          </>
        }
      />
      {surface}
    </NodeShell>
  );
}

/** What the node shows after its last save, until the board's own copy catches up. */
export function SketchBody({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { editingSketch, onEditSketch, onSaveSketch, canDrawSketch } = useCanvasUi();
  const stored = useMemo(() => parseSketch(node.content) ?? emptySketch(), [node.content]);
  const [saved, setSaved] = useState<SketchContent | null>(null);
  // The board's copy replaced the one saved here: it is the truth again.
  useEffect(() => setSaved(null), [node.content]);
  const editing = editingSketch === node.id && !node.proposal && !!canDrawSketch && !!onSaveSketch;
  const shown = saved ?? stored;

  return (
    <>
      {editing && onSaveSketch ? (
        <SketchEditor
          // a new editor session starts from what is shown now
          key={node.id}
          node={node}
          initial={shown}
          stored={stored}
          onSave={onSaveSketch}
          onClose={(content) => {
            setSaved(content);
            onEditSketch?.(null);
          }}
        />
      ) : (
        <SketchCard node={node} sketch={shown} selected={selected} />
      )}
    </>
  );
}

export function SketchNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <SketchBody node={data.node} selected={selected} />
      <Handles />
    </>
  );
}
