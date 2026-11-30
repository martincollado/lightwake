// SPDX-License-Identifier: AGPL-3.0-or-later
// The hand-drawn sketch node (README §11, phase 7; Pen E95). Viewing paints the stored strokes as
// SVG paths (perfect-freehand). Editing is made for a tablet with a pen first: pointer events with
// pressure, coalesced and predicted samples, the live stroke on its own path updated once per
// animation frame, and a save only after the stroke ends (debounced, flushed on Done, Esc and
// unmount). While a pen is around, touch never draws: fingers pan and zoom the canvas.
import { Eraser, Pencil, Undo2 } from "lucide-react";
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
import {
  addStroke,
  cachedStrokePath,
  emptyHistory,
  emptySketch,
  eraseAt,
  type History,
  INK_COLORS,
  type InkColor,
  inkVar,
  MAX_POINTS_PER_STROKE,
  MAX_TITLE,
  PEN_WIDTH,
  parseSketch,
  pressureOf,
  pushPoint,
  remember,
  type SketchContent,
  SPACE_WIDTH,
  type Stroke,
  strokePath,
  toSpace,
  undo,
} from "../sketch/model";
import { markPenSeen, penSeen, useCoarsePointer } from "../sketch/pen";
import type { CanvasNode } from "../types";
import { Handles, MonoLabel, NodeShell, type RjNodeProps } from "./shell";

type Tool = "pen" | "eraser";
type SaveState = "idle" | "saving" | "saved" | "error";

/** Quiet period after a stroke before the drawing is saved. */
export const SAVE_DEBOUNCE_MS = 700;

/** The strokes as SVG, in sketch space. */
function Strokes({ strokes }: { strokes: readonly Stroke[] }) {
  return (
    <>
      {strokes.map((s, i) => (
        // strokes only ever append or disappear, and an undo restores the same objects
        <path key={i} d={cachedStrokePath(s)} fill={inkVar(s.c)} />
      ))}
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

interface ToolsProps {
  tool: Tool;
  color: InkColor;
  canUndo: boolean;
  status: SaveState;
  full: boolean;
  onTool: (t: Tool) => void;
  onColor: (c: InkColor) => void;
  onUndo: () => void;
  onDone: () => void;
}

/**
 * Pen, eraser, four inks, undo and Done. Buttons are 44 px where the pointer is coarse (a finger or
 * a Pencil on a tablet). On a tablet the bar sits at the bottom of the screen, where a thumb
 * reaches it in portrait and in landscape and whatever the zoom; with a mouse it floats above the
 * sketch as in the design.
 */
function SketchTools(p: ToolsProps) {
  const { messages } = useCanvasUi();
  const m = messages.sketch;
  const coarse = useCoarsePointer();
  const bar = (
    <div
      role="toolbar"
      aria-label={m.tools}
      data-testid="sketch-tools"
      className={`nodrag nopan nowheel pointer-events-auto flex w-max max-w-[calc(100vw-1rem)] flex-wrap items-center gap-0.5 rounded-[var(--radius)] border border-[var(--border)] bg-[var(--surface)] p-1 text-[var(--fg)] shadow-[0_10px_30px_rgba(0,0,0,0.4)] ${
        coarse
          ? "fixed bottom-4 left-1/2 z-[70] -translate-x-1/2"
          : "absolute bottom-full left-0 mb-2"
      }`}
    >
      <button
        type="button"
        aria-label={m.pen}
        title={m.pen}
        aria-pressed={p.tool === "pen"}
        className={toolButtonClass(p.tool === "pen")}
        onClick={() => p.onTool("pen")}
      >
        <Pencil aria-hidden="true" size={16} />
      </button>
      <button
        type="button"
        aria-label={m.eraser}
        title={m.eraser}
        aria-pressed={p.tool === "eraser"}
        className={toolButtonClass(p.tool === "eraser")}
        onClick={() => p.onTool("eraser")}
      >
        <Eraser aria-hidden="true" size={16} />
      </button>
      <span aria-hidden="true" className="mx-1 h-5 w-px shrink-0 bg-[var(--border)]" />
      <fieldset aria-label={m.colors} className="m-0 flex min-w-0 gap-0.5 border-0 p-0">
        {INK_COLORS.map((c) => (
          <button
            key={c}
            type="button"
            aria-label={m[c]}
            title={m[c]}
            aria-pressed={p.tool === "pen" && p.color === c}
            className={toolButtonClass(p.tool === "pen" && p.color === c)}
            onClick={() => {
              p.onTool("pen");
              p.onColor(c);
            }}
          >
            <span
              aria-hidden="true"
              style={{ background: inkVar(c) }}
              className="size-4 rounded-full border border-[var(--control-border)] pointer-coarse:size-5"
            />
          </button>
        ))}
      </fieldset>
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
      <button
        type="button"
        onClick={p.onDone}
        className="ml-0.5 h-8 shrink-0 rounded-[var(--radius-sm)] border-0 bg-[var(--primary)] px-3 text-[0.8125rem] font-medium text-[var(--primary-fg)] pointer-coarse:h-11 pointer-coarse:px-4"
      >
        {m.done}
      </button>
      <span
        role={p.full || p.status === "error" ? "alert" : "status"}
        className="px-1.5 text-[0.6875rem] text-[var(--fg-muted)]"
      >
        {p.full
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
  return coarse && typeof document !== "undefined" ? createPortal(bar, document.body) : bar;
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
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId="sketch-node"
      className="flex h-full w-full flex-col overflow-hidden"
    >
      <Header title={<PaperLabel text={sketch.title} />}>
        {canDraw && selected && (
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
        onDoubleClick={canDraw ? () => onEditSketch?.(node.id) : undefined}
        className="relative min-h-0 flex-1 bg-[var(--sketch-paper)]"
      >
        <svg
          viewBox={`0 0 ${SPACE_WIDTH} ${sketch.h}`}
          preserveAspectRatio="xMidYMid meet"
          className="absolute inset-0 size-full"
          aria-hidden="true"
        >
          <Strokes strokes={sketch.strokes} />
        </svg>
        {sketch.strokes.length === 0 && (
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
  onSave: (nodeId: string, content: SketchContent) => Promise<void>;
  /** The drawing is saved and the editor can go. */
  onClose: (content: SketchContent) => void;
}

/** The point of a pointer event in sketch space, through the SVG's own matrix (zoom-proof). */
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

interface Live {
  id: number;
  type: string;
  erase: boolean;
  color: InkColor;
  pts: number[];
  erased: boolean;
}

function SketchEditor({ node, initial, onSave, onClose }: EditorProps) {
  const { messages } = useCanvasUi();
  const m = messages.sketch;
  const [content, setContent] = useState(initial);
  const contentRef = useRef(initial);
  const [history, setHistory] = useState<History>(emptyHistory);
  const historyRef = useRef(history);
  const [tool, setTool] = useState<Tool>("pen");
  const [color, setColor] = useState<InkColor>("fg");
  const [full, setFull] = useState(false);
  const [status, setStatus] = useState<SaveState>("idle");

  const svgRef = useRef<SVGSVGElement>(null);
  const liveRef = useRef<SVGPathElement>(null);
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
        await onSaveRef.current(node.id, snapshot);
        if (contentRef.current === snapshot) dirty.current = false;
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

  /** Every change to the drawing goes through here. `keepUndo` records the strokes before it. */
  const apply = useCallback(
    (next: SketchContent, opts: { undoable?: boolean; before?: Stroke[] } = {}) => {
      if (opts.undoable) {
        historyRef.current = remember(
          historyRef.current,
          opts.before ?? contentRef.current.strokes,
        );
        setHistory(historyRef.current);
      }
      contentRef.current = next;
      setContent(next);
      scheduleSave();
    },
    [scheduleSave],
  );

  const exit = useCallback(async () => {
    live.current = null;
    if (await flush()) onCloseRef.current(contentRef.current);
  }, [flush]);

  // Esc leaves the editor (and nothing else: the canvas never sees it).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      void exit();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [exit]);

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
    const stop = (e: Event) => e.stopPropagation();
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
    if (!path) return;
    if (!l || l.erase || l.pts.length === 0) {
      path.setAttribute("d", "");
      return;
    }
    const pts = predicted.current.length ? [...l.pts, ...predicted.current] : l.pts;
    path.setAttribute("d", strokePath({ c: l.color, w: PEN_WIDTH, p: pts }, true));
  }, []);
  const schedulePaint = useCallback(() => {
    if (!frame.current) frame.current = requestAnimationFrame(paint);
  }, [paint]);

  const erase = (l: Live, x: number, y: number) => {
    const before = contentRef.current;
    const next = eraseAt(before, x, y);
    if (next === before) return;
    apply(next, { undoable: !l.erased, before: l.erased ? undefined : before.strokes });
    l.erased = true;
    setFull(false);
  };

  /** The live stroke becomes part of the drawing (one undo step). False when the sketch is full. */
  const commitLive = (l: Live): boolean => {
    if (l.pts.length < 3) return true;
    const next = addStroke(contentRef.current, { c: l.color, w: PEN_WIDTH, p: l.pts });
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
    if (live.current) {
      // a second finger: it is a gesture, not a drawing
      if (e.pointerType === "touch") {
        live.current = null;
        schedulePaint();
      }
      return;
    }
    const svg = svgRef.current;
    if (!svg) return;
    // The pen's own eraser end or barrel button (where the browser reports it) erases as well.
    const penEraser = (e.buttons & 32) !== 0 || e.button === 5;
    const l: Live = {
      id: e.pointerId,
      type: e.pointerType,
      erase: toolRef.current === "eraser" || penEraser,
      color: colorRef.current,
      pts: [],
      erased: false,
    };
    live.current = l;
    predicted.current = [];
    try {
      svg.setPointerCapture(e.pointerId);
    } catch {
      /* a synthetic pointer has nothing to capture */
    }
    const at = spaceOf(svg, e, contentRef.current.h);
    if (l.erase) erase(l, at.x, at.y);
    else {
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
    for (const s of samples(e)) {
      const at = spaceOf(svg, s, h);
      if (l.erase) erase(l, at.x, at.y);
      else {
        const pressure = pressureOf(l.type, s.pressure);
        if (l.pts.length / 3 >= MAX_POINTS_PER_STROKE) {
          // The stroke is as long as one may be: it is kept as it is and the line goes on in a new
          // stroke from its last point, so nothing stops under the pen.
          const tail = l.pts.slice(-3);
          if (!commitLive(l)) continue;
          l.pts = tail;
        }
        pushPoint(l.pts, at.x, at.y, pressure);
      }
    }
    if (!l.erase) {
      // Predicted samples only shorten the visible lag: they are never stored.
      const guess =
        typeof e.nativeEvent.getPredictedEvents === "function"
          ? e.nativeEvent.getPredictedEvents()
          : [];
      predicted.current = guess.flatMap((s) => {
        const at = spaceOf(svg, s, h);
        return [at.x, at.y, pressureOf(l.type, s.pressure)];
      });
      schedulePaint();
    }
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
    if (!l.erase && !cancelled) commitLive(l);
    schedulePaint();
  };

  const onUndo = () => {
    const r = undo(historyRef.current, contentRef.current);
    if (r.content === contentRef.current) return;
    historyRef.current = r.history;
    setHistory(r.history);
    contentRef.current = r.content;
    setContent(r.content);
    setFull(false);
    scheduleSave();
  };

  return (
    <NodeShell
      proposal={null}
      selected
      testId="sketch-node"
      className="relative flex h-full w-full flex-col !overflow-visible ring-2 ring-[var(--accent)]"
    >
      <SketchTools
        tool={tool}
        color={color}
        canUndo={history.past.length > 0}
        status={status}
        full={full}
        onTool={setTool}
        onColor={setColor}
        onUndo={onUndo}
        onDone={() => void exit()}
      />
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
      <div className="relative min-h-0 flex-1 overflow-hidden rounded-b-[var(--radius)] bg-[var(--sketch-paper)]">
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
          style={{ cursor: tool === "eraser" ? "cell" : "crosshair" } as CSSProperties}
        >
          <Strokes strokes={content.strokes} />
          <path ref={liveRef} d="" fill={inkVar(color)} data-testid="sketch-live" />
        </svg>
      </div>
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
