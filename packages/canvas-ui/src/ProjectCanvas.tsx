// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  getNodesBounds,
  MiniMap,
  type OnConnect,
  type OnNodesChange,
  ReactFlow,
  ReactFlowProvider,
  SelectionMode,
  useNodesInitialized,
  useNodesState,
  useReactFlow,
  type Viewport,
} from "@xyflow/react";
import {
  type CSSProperties,
  type DragEvent,
  type PointerEvent as ReactPointerEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  AgentActivityStrip,
  AgentCursors,
  AgentHalos,
  useActionLogs,
  useClock,
} from "./AgentLayer";
import { AnchoredWindow } from "./AnchoredWindow";
import { AskBar, type AskFailure, askFailureOf } from "./AskBar";
import { agentPeers, centroid, SLIDE_MS, targetIndex } from "./agents";
import type { AgentWrite } from "./agentWrite";
import type { CanvasApi } from "./api";
import { BatchBar } from "./BatchBar";
import {
  type CommentPin,
  CommentPins,
  NODE_ANCHOR_TYPES,
  type NodeAnchorType,
  type PinAnchor,
  type PinDraft,
  pinPoint,
} from "./CommentPins";
import { CanvasUiContext, type CanvasUiContextValue, COMPACT_ZOOM, type Tool } from "./context";
import { toRfEdge, toRfNode } from "./convert";
import { isImpliedSequence, parallelOffsets } from "./edges/geometry";
import { ConnectionLine, ShotEdge } from "./edges/ShotEdge";
import { FromSentence } from "./FromSentence";
import { asRecord } from "./format";
import {
  BATCH_BAR_OFFSET_PX,
  fitViewport,
  freeRect,
  normalizeInsets,
  TOOLBAR_GAP_PX,
  TOP_OVERLAY_PX,
} from "./freeArea";
import {
  addedEntry,
  applyOp,
  arrangeEntry,
  createHistory,
  groupKeyOf,
  type History,
  type HistoryEntry,
  moveEntry,
  refreshPlace,
  removedEntry,
  tagEntry,
} from "./history";
import { defaultMessages, format, type Locale, type Messages } from "./i18n";
import { createMoveBatcher, type MoveBatcher } from "./moveBatcher";
import { nodeTypes } from "./nodes";
import type { RjNode } from "./nodes/shell";
import {
  FollowBanner,
  FollowFrame,
  followKeyOf,
  PeerCursors,
  PeerMinimapViews,
  PeerMoves,
  PeerSelectionLabels,
  presenceColor,
  uniquePeers,
} from "./Presence";
import { ProposalPanel } from "./ProposalPanel";
import { type Box, spotBeside, spotNear } from "./placement";
import { REALITY_COLOR } from "./RealityBadge";
import {
  diffSketch,
  emptySketch,
  isEmptyChange,
  parseSketch,
  type SketchContent,
} from "./sketch/model";
import { boardTags, normalizeTag, SelectionBar, TagPopover, tagCounts } from "./TagBar";
import { isApplePlatform, Toolbar } from "./Toolbar";
import type {
  CanvasNode,
  CanvasPeer,
  CanvasView,
  LayoutMode,
  LayoutWithin,
  LocalPresence,
  NodeBox,
  PartData,
  Proposal,
  SentenceStep,
  ShotData,
} from "./types";

export interface ProjectCanvasProps {
  api: CanvasApi;
  locale: Locale;
  /** Custom catalogue. Defaults to the exported es/en catalogue for `locale`. */
  messages?: Messages;
  /** Optional canvas name (passed to `api.getCanvas`). */
  canvasName?: string;
  /** Resolves an asset id (frame, photo, map) to a URL. Defaults to the id itself. */
  getAssetUrl?: (assetId: string, w?: number) => string;
  /** Host dialog (with the cost confirmation) for generating frames. Never called without a user click. */
  onGenerateFrames?: (codes: string[]) => void;
  onDropFiles?: (files: File[], position: { x: number; y: number }) => void;
  /**
   * A visual reference dragged from the host's references panel (payload under
   * `REFERENCE_DRAG_MIME`) or added with its button. The host saves it (and notes it on the shot,
   * when given) and answers with the stored asset and its credit line; the canvas then places an
   * image node there and, over a shot, a REFERENCE edge to it. `null` means nothing to place.
   */
  onDropReference?: (
    payload: string,
    target: { shotCode: string | null },
  ) => Promise<{ asset: string; caption: string } | null>;
  /** Hands the host a way to add a reference at the centre of the view (linked to the one selected shot, if any). */
  onReady?: (handle: CanvasHandle) => void;
  /** Creates a shot row from a note (domain write, so it lives in the host). */
  onConvertNoteToShot?: (nodeId: string, text: string) => void;
  onNewShot?: (position: { x: number; y: number }) => void;
  onOpenShot?: (code: string) => void;
  onShowMap?: (shotCodes: string[]) => void;
  onOrderBySun?: (shotCodes: string[]) => void;
  onGuideWithThese?: (shotCodes: string[]) => void;
  /**
   * E25. The project has no parts, shots or places yet: an empty canvas offers «tell the project
   * in one sentence» (needs `api.fromSentence`). Decided by the host from the project, not from
   * the canvas, because a project can have rows and no nodes.
   */
  emptyProject?: boolean;
  /**
   * A sentence the person already wrote (in the new-project screen): it is sent as soon as the empty
   * canvas shows, once. Only meaningful together with `emptyProject`.
   */
  autoSentence?: string;
  /** Px of the canvas covered by host chrome floating over it. Fit, centred overlays and the minimap keep clear of it. */
  insets?: { top?: number; right?: number; bottom?: number; left?: number };
  /** Codes of the non-proposal shots currently selected (empty array when none). Called on every selection change. */
  onSelectionChange?: (shotCodes: string[]) => void;
  /** Shots to highlight (ring with the selection style, others not dimmed). When it changes to a non-empty list, the view fits those shots, keeping clear of insets. */
  highlightShots?: string[];
  /** Called with true when a proposal panel opens on the right and false when it closes. */
  onProposalChange?: (open: boolean) => void;
  /** Other people in this project (ADR-038), from the host's socket: cursors, selection rings, follow. */
  peers?: readonly CanvasPeer[];
  /** What the local person shows to others (cursor, selection, viewport). The host throttles it. */
  onPresence?: (patch: LocalPresence) => void;
  /** The latest data events agents caused (ADR-052): card text they change is revealed as typed. */
  agentWrites?: readonly AgentWrite[];
  /**
   * Who is followed: a person's `CanvasPeer.user`, or an agent's peer `id` (`followKeyOf`); controlled by the host so its header list can
   * start it («Seguir») and the canvas can end it (Esc, a pan, they leave). Omit for the canvas to
   * keep it on its own.
   */
  followingUser?: string | null;
  /** Whether the overview map starts open (default true); the person toggles it from the toolbar. */
  defaultMinimap?: boolean;
  onFollowChange?: (user: string | null) => void;
  /**
   * Comments (DESIGN.md §6g). The pins are fed by the host (a thread belongs to a row, not to the
   * canvas); the canvas draws them and reports the clicks. `commentMode` is the tool (key C):
   * a click on a shot or on empty space calls `onCommentAt`; the host opens its draft.
   */
  commentPins?: readonly CommentPin[];
  commentDraft?: PinDraft | null;
  selectedPinId?: string | null;
  showCommentPins?: boolean;
  commentMode?: boolean;
  onCommentModeChange?: (on: boolean) => void;
  onCommentAt?: (anchor: PinAnchor) => void;
  onPinOpen?: (threadId: string) => void;
  /**
   * The open thread's window (host content). The canvas places it at `anchor`, keeps it there while
   * the view pans and zooms, flips and clamps it inside the free area and hides it while the anchor
   * is off the screen. A null anchor (a row that is not on this canvas) docks it top-right.
   */
  threadWindow?: { anchor: PinAnchor | null; label: string; children: React.ReactNode } | null;
  /** Debounce for position updates, in ms. Default 400. */
  moveDebounceMs?: number;
  className?: string;
}

/** What the host can ask of a mounted canvas. */
export interface CanvasHandle {
  /** Same as dropping `payload` at the centre of the view, over the one selected shot if any. */
  addReference: (payload: string) => Promise<void>;
  /**
   * Where a comment pin is on the page right now (client px, the pin's tip), or null when its shot
   * is not on this canvas. The host anchors a thread window to it.
   */
  pinScreenPoint: (anchor: PinAnchor) => { x: number; y: number } | null;
}

/** Drag type of a reference from the host's panel: a JSON payload only the host reads. */
export const REFERENCE_DRAG_MIME = "application/x-lightwake-reference";

const NOTE_SIZE = { width: 220, height: 120 };
/** A new sketch: 28 px of header and a 4:3 page, the shape of the default drawing space. */
const SKETCH_SIZE = { width: 360, height: 298 };
/** A shot card: the size the layout stores for every shot. */
const SHOT_SIZE = { width: 220, height: 224 };
/** A dropped reference: about a shot card wide, a 3:2 frame plus its credit line. */
const REFERENCE_SIZE = { width: 240, height: 190 };
/** Room between a shot card and the reference dropped on it. */
const REFERENCE_GAP = 40;
/** After the board's nodes are measured, a beat for the proposal panel to take its width. */
const FIT_AFTER_BOARD_MS = 250;
/** React Flow's MiniMap default height: the zoom legend sits above it, never under. */
const MINIMAP_HEIGHT_PX = 150;
/** The strip of an agent sits above the ask bar (about 72 px high plus its padding). */
const ASK_CLEARANCE_PX = 96;
/** Height the floating ask bar takes at the bottom of the canvas. */
const BOTTOM_OVERLAY_PX = 150;
const edgeTypes = { rj: ShotEdge };
/** How long a node moved by someone else keeps `rj-glide` (a bit more than its 320 ms transition). */
const GLIDE_MS = 350;
/** How long the line after «by tags» / «by node type» stays. */
const ARRANGED_NOTE_MS = 6000;
/** Own viewport goes out at most this often while panning (the last one goes out when it stops). */
/** «Lucía se ha ido»: how long the banner stays before the follow ends. */
const FOLLOW_GONE_MS = 5000;
/** How long a card another person let go stays where they held it, waiting for its stored position. */
const HELD_MOVE_MS = 1500;
type HeldMove = {
  x: number;
  y: number;
  fromX: number;
  fromY: number;
  color: string;
  until: number;
};
const VIEWPORT_SEND_MS = 100;

/** The fit after a layout glides, unless the person asked for less motion (or there is no media query API). */
const prefersMotion = () =>
  typeof window.matchMedia === "function" &&
  !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** False below 768 px (a phone): no agent cursors there, only the host's notice (ADR-052). */
function useWideScreen(): boolean {
  const query = "(min-width: 768px)";
  const get = () => typeof window.matchMedia !== "function" || window.matchMedia(query).matches;
  const [wide, setWide] = useState(get);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia(query);
    const on = () => setWide(mq.matches);
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  return wide;
}

function Inner(props: ProjectCanvasProps) {
  const { api, locale, canvasName, getAssetUrl = (id: string) => id, moveDebounceMs = 400 } = props;
  const messages = props.messages ?? defaultMessages(locale);
  const rf = useReactFlow<RjNode>();
  const wrapperRef = useRef<HTMLDivElement>(null);
  const flowAreaRef = useRef<HTMLDivElement>(null);
  const overlayRef = useRef<HTMLDivElement>(null);
  const fitBoardNext = useRef(false);
  const firstFitDone = useRef(false);
  const hasInsets = useRef(props.insets !== undefined);
  hasInsets.current = props.insets !== undefined;

  // When the free area changes (the assistant panel opens, closes or is resized, a side panel
  // opens), pan by half the change so what was in the middle of the visible area stays there
  // instead of sliding under the chrome.
  const freeCentre = (() => {
    const i = normalizeInsets(props.insets);
    return (i.left - i.right) / 2;
  })();
  const lastCentre = useRef<number | null>(null);
  useEffect(() => {
    const before = lastCentre.current;
    lastCentre.current = freeCentre;
    if (before === null || before === freeCentre || !firstFitDone.current) return;
    const vp = rf.getViewport();
    void rf.setViewport({ ...vp, x: vp.x + (freeCentre - before) });
  }, [freeCentre, rf]);

  // «C» toggles the comment tool (not while typing, not with a modifier)
  const commentModeRef = useRef(props.commentMode);
  commentModeRef.current = props.commentMode;
  const onCommentModeChange = props.onCommentModeChange;
  useEffect(() => {
    if (!onCommentModeChange) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.key.toLowerCase() !== "c") return;
      const el = e.target as HTMLElement | null;
      if (el && (/^(input|textarea|select)$/i.test(el.tagName) || el.isContentEditable)) return;
      e.preventDefault();
      onCommentModeChange(!commentModeRef.current);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCommentModeChange]);

  const [view, setView] = useState<CanvasView | null>(null);
  const [loadError, setLoadError] = useState(false);
  // Viewport of the first load: fit the view unless the server stored one.
  const [initial, setInitial] = useState<{ viewport: Viewport | null } | null>(null);
  // The first fit paints with no animation and the board stays hidden until it lands.
  const [awaitingFirstFit, setAwaitingFirstFit] = useState(false);
  const [accepting, setAccepting] = useState(false);
  const [nodes, setNodes] = useNodesState<RjNode>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [tool, setTool] = useState<Tool>("select");
  const [zoom, setZoom] = useState(1);
  const awaitingFirstFitRef = useRef(false);
  awaitingFirstFitRef.current = awaitingFirstFit;
  const [minimap, setMinimap] = useState(props.defaultMinimap ?? true);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<AskFailure | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [sentence, setSentence] = useState<{
    busy: boolean;
    steps: SentenceStep[];
    notice: { kind: "reply" | "error"; text?: string } | null;
    last: string;
  }>({ busy: false, steps: [], notice: null, last: "" });

  const [ownFollowing, setOwnFollowing] = useState<string | null>(null);
  const followingUser = props.followingUser !== undefined ? props.followingUser : ownFollowing;
  const onFollowChangeRef = useRef(props.onFollowChange);
  onFollowChangeRef.current = props.onFollowChange;
  const setFollowing = useCallback((user: string | null) => {
    setOwnFollowing(user);
    onFollowChangeRef.current?.(user);
  }, []);
  const [gliding, setGliding] = useState<ReadonlySet<string>>(() => new Set());
  const glideTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const draggingIds = useRef(new Set<string>());
  const dragFrom = useRef<{ x: number; y: number } | null>(null);
  const dragBefore = useRef<NodeBox[]>([]);
  const partAtRef = useRef<(v: { x: number; y: number; zoom: number }) => number | null>(
    () => null,
  );
  /** A node's place on the board (a shot inside a part holds a position relative to the part). */
  const absolutePosition = (node: { id: string; position: { x: number; y: number } }) =>
    rf.getInternalNode(node.id)?.internals.positionAbsolute ?? node.position;
  const nodesRef = useRef<RjNode[]>([]);
  nodesRef.current = nodes;
  const peers = useMemo(() => uniquePeers(props.peers ?? []), [props.peers]);
  const onPresenceRef = useRef(props.onPresence);
  onPresenceRef.current = props.onPresence;

  // One line of writes for drags and undo/redo: an undo must never overtake the drag it takes back.
  const writeChain = useRef<Promise<unknown>>(Promise.resolve());
  const enqueue = useCallback(<T,>(fn: () => Promise<T>): Promise<T> => {
    const next = writeChain.current.then(fn, fn);
    writeChain.current = next.catch(() => {});
    return next;
  }, []);
  const batcherRef = useRef<MoveBatcher | null>(null);
  if (batcherRef.current === null) {
    batcherRef.current = createMoveBatcher(
      (moves) => enqueue(() => api.moveNodes(moves)).catch(() => {}),
      moveDebounceMs,
    );
  }
  const batcher = batcherRef.current;
  useEffect(() => () => batcher.dispose(), [batcher]);
  useEffect(
    () => () => {
      if (glideTimer.current) clearTimeout(glideTimer.current);
    },
    [],
  );

  const refresh = useCallback(async (): Promise<CanvasView | null> => {
    try {
      const v = await api.getCanvas(canvasName);
      setView(v);
      // Canvas first: with host chrome floating over it, a saved viewport can leave the board under
      // the sidebar or the toolbar, so the board opens fitted to the free area instead.
      if (hasInsets.current && !firstFitDone.current) {
        firstFitDone.current = true;
        fitBoardNext.current = true;
        setAwaitingFirstFit(true);
      }
      setInitial((i) => i ?? { viewport: v.canvas.viewport });
      setLoadError(false);
      return v;
    } catch {
      setLoadError(true);
      return null;
    }
  }, [api, canvasName]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // A change that arrives while the person is dragging waits for the drop: replacing the nodes
  // mid-drag would drop the drag. Pending (unsent) moves are overlaid on every refresh anyway.
  const refreshAfterDrag = useRef(false);
  const refreshWhenIdle = useCallback(() => {
    if (draggingIds.current.size > 0) refreshAfterDrag.current = true;
    else void refresh();
  }, [refresh]);

  // Undo / redo (⌘Z, ⇧⌘Z): what the person did on this board in this page visit.
  const historyRef = useRef<History | null>(null);
  if (historyRef.current === null) historyRef.current = createHistory();
  const history = historyRef.current;
  const [, setHistoryTick] = useState(0);
  const [historyBusy, setHistoryBusy] = useState(false);
  const historyBusyRef = useRef(false);
  const [historyError, setHistoryError] = useState<"undo" | "redo" | null>(null);
  const record = useCallback(
    (entry: HistoryEntry | null) => {
      if (!entry) return;
      history.push(entry);
      setHistoryError(null);
      setHistoryTick((t) => t + 1);
    },
    [history],
  );
  const viewRef = useRef<CanvasView | null>(null);
  viewRef.current = view;

  // Server updates: the live socket and the audit stream.
  useEffect(
    () =>
      api.subscribe((event) => {
        if (event.type === "canvas_changed") refreshWhenIdle();
        else if (event.type === "proposal_ready") setProposal(event.proposal);
        else if (event.type === "proposal_closed") {
          setProposal((p) => (p?.id === event.id ? null : p));
          void refresh();
        }
      }),
    [api, refresh, refreshWhenIdle],
  );

  // View -> React Flow nodes, keeping selection and positions not sent yet.
  useEffect(() => {
    if (!view) return;
    // A node someone else moved (its stored place differs from the one on screen, which already
    // holds our own moves) glides there. Not on the first load, not while it is dragged or waiting
    // to be sent, not under reduced motion.
    const onScreen = new Map(nodesRef.current.map((n) => [n.id, n.position]));
    if (onScreen.size > 0 && prefersMotion()) {
      const pending = batcher.pending();
      const moved = view.nodes
        .filter((n) => {
          const at = onScreen.get(n.id);
          return (
            at !== undefined &&
            !pending.has(n.id) &&
            !draggingIds.current.has(n.id) &&
            (Math.abs(at.x - n.x) > 1 || Math.abs(at.y - n.y) > 1)
          );
        })
        .map((n) => n.id);
      if (moved.length > 0) {
        setGliding((cur) => new Set([...cur, ...moved]));
        if (glideTimer.current) clearTimeout(glideTimer.current);
        glideTimer.current = setTimeout(() => setGliding(new Set()), GLIDE_MS);
      }
    }
    setNodes((prev) => {
      const selected = new Set(prev.filter((n) => n.selected).map((n) => n.id));
      return view.nodes.map((n) => ({
        ...toRfNode(n, batcher.pending().get(n.id), n.id === editingSketchRef.current),
        selected: selected.has(n.id),
      }));
    });
  }, [view, setNodes, batcher]);

  const [hoverEdge, setHoverEdge] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null);

  const edges = useMemo(() => {
    if (!view) return [];
    const byId = new Map(view.nodes.map((n) => [n.id, n]));
    const selectedNodeIds = new Set(selectedIds);
    const visible = view.edges.filter((e) => {
      const a = byId.get(e.source);
      const b = byId.get(e.target);
      if (!a || !b || a.kind !== "shot" || b.kind !== "shot") return true;
      if (!isImpliedSequence(e.kind, a, b)) return true;
      return (
        selectedNodeIds.has(e.source) || selectedNodeIds.has(e.target) || e.id === selectedEdge
      );
    });
    const offsets = parallelOffsets(visible);
    return visible.map((e) => ({
      ...toRfEdge(e, { nodes: byId, offsets, selectedNodeIds }),
      selected: e.id === selectedEdge,
    }));
  }, [view, selectedIds, selectedEdge]);

  // Hovering an edge highlights both endpoints (CSS class on the node wrapper).
  const highlightKey = (props.highlightShots ?? []).join("\u0000");
  const highlightedIds = useMemo(() => {
    const codes = new Set(highlightKey === "" ? [] : highlightKey.split("\u0000"));
    return new Set(
      nodes
        .filter(
          (n) =>
            n.data.node.kind === "shot" &&
            !n.data.node.proposal &&
            codes.has((n.data.node.data as ShotData).code),
        )
        .map((n) => n.id),
    );
  }, [nodes, highlightKey]);
  // Rings of the people who selected a node, innermost first (concentric when several did).
  const peerRings = useMemo(() => {
    const rings = new Map<string, string[]>();
    for (const p of peers) {
      for (const id of new Set(p.selection))
        rings.set(id, [...(rings.get(id) ?? []), presenceColor(p)]);
    }
    return rings;
  }, [peers]);
  // Nodes other people are dragging right now: shown at the place they hold them (absolute flow
  // coordinates), with their border and a lifted shadow; the host overlay keeps the hole behind.
  /** A node's rectangle on the board (a shot inside a part holds a position relative to the part). */
  const nodeBox = (id: string) => {
    const n = nodes.find((q) => q.id === id);
    if (!n) return null;
    const parent = n.parentId ? nodes.find((q) => q.id === n.parentId) : undefined;
    const w = n.measured?.width ?? n.width ?? (Number.parseFloat(String(n.style?.width)) || 220);
    const h = n.measured?.height ?? n.height ?? (Number.parseFloat(String(n.style?.height)) || 120);
    return {
      x: n.position.x + (parent?.position.x ?? 0),
      y: n.position.y + (parent?.position.y ?? 0),
      w,
      h,
    };
  };
  // A person lets go: their card keeps the place they held it until the stored position arrives
  // (the move is saved a moment after the drop), or HELD_MOVE_MS passes; no snap back and glide.
  const [heldTick, setHeldTick] = useState(0);
  const lastMoves = useRef(new Map<string, HeldMove>());
  const heldMoves = useRef(new Map<string, HeldMove>());
  const peerMoves = useMemo(() => {
    void heldTick;
    const now = Date.now();
    const current = new Map<string, HeldMove>();
    for (const p of peers)
      if (p.moving) current.set(p.moving.id, { ...p.moving, color: presenceColor(p), until: 0 });
    for (const [id, m] of lastMoves.current)
      if (!current.has(id) && !heldMoves.current.has(id))
        heldMoves.current.set(id, { ...m, until: now + HELD_MOVE_MS });
    lastMoves.current = current;
    for (const [id, h] of heldMoves.current) {
      const stored = nodeBox(id);
      const moved =
        stored !== null &&
        (Math.abs(stored.x - h.fromX) > 0.5 || Math.abs(stored.y - h.fromY) > 0.5);
      if (current.has(id) || moved || now >= h.until) heldMoves.current.delete(id);
    }
    const all = new Map(heldMoves.current);
    for (const [id, m] of current) all.set(id, m);
    return all;
  }, [peers, nodes, heldTick]);
  useEffect(() => {
    if (heldMoves.current.size === 0) return;
    const t = setTimeout(() => setHeldTick((n) => n + 1), HELD_MOVE_MS + 50);
    return () => clearTimeout(t);
  }, [peerMoves]);
  const displayNodes = useMemo(() => {
    const hovered = hoverEdge ? view?.edges.find((e) => e.id === hoverEdge) : undefined;
    if (
      !hovered &&
      highlightedIds.size === 0 &&
      peerRings.size === 0 &&
      gliding.size === 0 &&
      peerMoves.size === 0
    )
      return nodes;
    return nodes.map((n0) => {
      let n = n0;
      const mv = peerMoves.get(n.id);
      if (mv && !draggingIds.current.has(n.id)) {
        const parent = n.parentId ? nodes.find((q) => q.id === n.parentId) : undefined;
        n = {
          ...n,
          position: { x: mv.x - (parent?.position.x ?? 0), y: mv.y - (parent?.position.y ?? 0) },
        };
      }
      const rings = peerRings.get(n.id) ?? (mv ? [mv.color] : undefined);
      const cls = [
        hovered && (n.id === hovered.source || n.id === hovered.target) ? "rj-edge-end" : "",
        highlightedIds.has(n.id) ? "rj-highlight" : "",
        rings ? "rj-peer-selected" : "",
        mv ? "rj-peer-moving" : "",
        gliding.has(n.id) ? "rj-glide" : "",
      ]
        .filter(Boolean)
        .join(" ");
      if (!cls) return n;
      const lift = mv ? ", 0 10px 30px rgb(0 0 0 / 0.45)" : "";
      const style = rings
        ? ({
            ...n.style,
            "--rj-peer-rings": `${rings.map((c, i) => `0 0 0 ${2 * (i + 1)}px ${c}`).join(", ")}${lift}`,
          } as CSSProperties)
        : n.style;
      return { ...n, className: [n.className, cls].filter(Boolean).join(" "), style };
    });
  }, [nodes, hoverEdge, view, highlightedIds, peerRings, peerMoves, gliding]);

  // Moves that are not a drag (arrow keys on a selected card) become one step after a short pause.
  const nudge = useRef<{
    before: Map<string, NodeBox>;
    after: Map<string, NodeBox>;
    timer: ReturnType<typeof setTimeout> | null;
  } | null>(null);
  const onNodesChange: OnNodesChange<RjNode> = useCallback(
    (changes) => {
      for (const c of changes) {
        if (c.type !== "position" || !c.position) continue;
        const at = { id: c.id, x: Math.round(c.position.x), y: Math.round(c.position.y) };
        if (!c.dragging && draggingIds.current.size === 0) {
          const was = nodesRef.current.find((n) => n.id === c.id);
          if (was) {
            const n = nudge.current ?? { before: new Map(), after: new Map(), timer: null };
            nudge.current = n;
            if (!n.before.has(c.id)) {
              n.before.set(c.id, {
                id: c.id,
                x: Math.round(was.position.x),
                y: Math.round(was.position.y),
              });
            }
            n.after.set(c.id, at);
            if (n.timer) clearTimeout(n.timer);
            n.timer = setTimeout(() => {
              nudge.current = null;
              record(moveEntry("move", [...n.before.values()], [...n.after.values()]));
            }, moveDebounceMs);
          }
        }
        batcher.queue(at);
      }
      setNodes((nds) => changes.applyTo(nds));
    },
    [setNodes, batcher, record, moveDebounceMs],
  );

  const onConnect: OnConnect = useCallback(
    (c) => {
      void (async () => {
        const ids = await api.addEdges([{ source: c.source, target: c.target, kind: "free" }]);
        const v = await refresh();
        if (v && Array.isArray(ids)) record(addedEntry(v, [], ids));
      })();
    },
    [api, refresh, record],
  );

  const selectedNodes = useMemo(
    () => nodes.filter((n) => selectedIds.includes(n.id)),
    [nodes, selectedIds],
  );
  const selectedShots = useMemo(
    () => selectedNodes.filter((n) => n.data.node.kind === "shot" && !n.data.node.proposal),
    [selectedNodes],
  );
  const shotCodes = selectedShots.map((n) => (n.data.node.data as ShotData).code);

  // The host hears about the selected shots (codes), not React Flow ids.
  const onProposalChangeRef = useRef(props.onProposalChange);
  onProposalChangeRef.current = props.onProposalChange;
  const proposalOpen = proposal !== null;
  useEffect(() => {
    onProposalChangeRef.current?.(proposalOpen);
  }, [proposalOpen]);
  const onSelectionChangeRef = useRef(props.onSelectionChange);
  onSelectionChangeRef.current = props.onSelectionChange;
  const emittedSelection = useRef("");
  const selectionKey = shotCodes.join("\u0000");
  useEffect(() => {
    if (emittedSelection.current === selectionKey) return;
    emittedSelection.current = selectionKey;
    onSelectionChangeRef.current?.(selectionKey === "" ? [] : selectionKey.split("\u0000"));
  }, [selectionKey]);

  // Our selection goes out whenever the selected ids change (nothing on mount when empty).
  const sentSelection = useRef("");
  useEffect(() => {
    const key = selectedIds.join("\u0000");
    if (sentSelection.current === key) return;
    sentSelection.current = key;
    onPresenceRef.current?.({ selection: selectedIds });
  }, [selectedIds]);

  // Following: the view of that person is ours until we move by hand, press Esc, or toggle. If they
  // leave, the banner says so and lets go by itself after FOLLOW_GONE_MS.
  const followed = followingUser
    ? (peers.find((p) => followKeyOf(p) === followingUser && p.viewport) ??
      peers.find((p) => followKeyOf(p) === followingUser))
    : undefined;
  const lastFollowed = useRef<CanvasPeer | null>(null);
  if (followed) lastFollowed.current = followed;
  if (!followingUser) lastFollowed.current = null;
  const followGone = followingUser !== null && followingUser !== undefined && !followed;
  useEffect(() => {
    if (!followGone) return;
    const t = setTimeout(() => setFollowing(null), FOLLOW_GONE_MS);
    return () => clearTimeout(t);
  }, [followGone, setFollowing]);
  useEffect(() => {
    if (!followingUser) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFollowing(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [followingUser, setFollowing]);
  const fvp = followed?.viewport;
  useEffect(() => {
    if (!fvp) return;
    void rf.setViewport(
      { x: fvp.x, y: fvp.y, zoom: fvp.zoom },
      { duration: prefersMotion() ? 200 : 0 },
    );
  }, [fvp?.x, fvp?.y, fvp?.zoom, rf]);

  // An agent's targets are node ids or the ids of the rows the nodes stand for (a shot's id).
  const agentTargets = useMemo(
    () => targetIndex(nodes.map((n) => ({ id: n.id, ref: n.data.node.ref }))),
    [nodes],
  );
  const agentBox = (id: string) => nodeBox(agentTargets.get(id) ?? id);
  // Following an agent: the view goes to the middle of what it touches (it has no view of its own).
  const agentPoint = followed?.agent
    ? centroid(followed.agent.activity?.targets ?? [], agentBox)
    : null;
  useEffect(() => {
    if (!agentPoint) return;
    void rf.setCenter(agentPoint.x, agentPoint.y, {
      zoom: rf.getZoom(),
      duration: prefersMotion() ? SLIDE_MS : 0,
    });
  }, [agentPoint?.x, agentPoint?.y, rf]);

  const lastViewportSent = useRef(0);
  const sendViewport = (vp: Viewport, force: boolean) => {
    const now = Date.now();
    if (!force && now - lastViewportSent.current < VIEWPORT_SEND_MS) return;
    lastViewportSent.current = now;
    onPresenceRef.current?.({
      viewport: { x: vp.x, y: vp.y, zoom: vp.zoom },
      part: partAtRef.current({ x: vp.x, y: vp.y, zoom: vp.zoom }),
    });
  };
  // A person who has not touched the view yet is still followable: the host gets the view as soon as
  // the board has settled (stored view, or the first fit), and again once React Flow's own fit of a
  // board it measured has run, without waiting for the first pan.
  const viewReady = initial !== null && !awaitingFirstFit;
  const nodesMeasured = useNodesInitialized();
  useEffect(() => {
    if (!viewReady) return;
    sendViewport(rf.getViewport(), true);
    if (!nodesMeasured) return;
    const t = setTimeout(() => sendViewport(rf.getViewport(), true), FIT_AFTER_BOARD_MS + 100);
    return () => clearTimeout(t);
  }, [viewReady, nodesMeasured]);
  const onPointerMove = (e: ReactPointerEvent) => {
    if (!onPresenceRef.current) return;
    const at = rf.screenToFlowPosition({ x: e.clientX || 0, y: e.clientY || 0 });
    onPresenceRef.current({ cursor: { x: Math.round(at.x), y: Math.round(at.y) } });
  };

  /** What a person's node is called in «Nora mueve V5»: the shot code, or the part's name. */
  const nodeLabel = (id: string) => {
    const d = nodes.find((n) => n.id === id)?.data.node;
    if (!d) return null;
    if (d.kind === "shot") return (d.data as ShotData).code;
    if (d.kind === "part") return (d.data as PartData | null)?.name ?? null;
    return null;
  };
  /** The name of the row a reference card stands for (a place's name, a permit's or document's title). */
  const rowLabel = (n: CanvasNode) => {
    const d = n.data as { name?: string; title?: string; code?: string } | null;
    return d?.name ?? d?.title ?? d?.code ?? null;
  };
  /** The part under the middle of a view (a person's, or ours), or null between parts. */
  const partAt = (v: { x: number; y: number; zoom: number }) => {
    if (v.zoom <= 0) return null;
    const rect = flowAreaRef.current?.getBoundingClientRect();
    const cx = (-v.x + (rect?.width ?? 0) / 2) / v.zoom;
    const cy = (-v.y + (rect?.height ?? 0) / 2) / v.zoom;
    const hit = nodesRef.current.find((n) => {
      if (n.data.node.kind !== "part") return false;
      const w = n.measured?.width ?? n.width ?? 0;
      const h = n.measured?.height ?? n.height ?? 0;
      return (
        cx >= n.position.x && cx <= n.position.x + w && cy >= n.position.y && cy <= n.position.y + h
      );
    });
    const order = hit ? (hit.data.node.data as PartData | null)?.order : undefined;
    return order ?? null;
  };
  partAtRef.current = partAt;
  /** «la Parte 2 al 82 %»: where the followed person's view is. */
  const followSees = (() => {
    if (followed?.agent) return followed.agent.activity?.label || null;
    const v = followed?.viewport;
    if (!v || v.zoom <= 0) return null;
    const pct = String(Math.round(v.zoom * 100));
    const order = partAt(v);
    return order !== null
      ? format(messages.presence.sees, { part: `${messages.node.part} ${order}`, zoom: pct })
      : format(messages.presence.seesBoard, { zoom: pct });
  })();

  const compact = zoom < COMPACT_ZOOM;
  // Live agents (ADR-052): their pointers and strip are for wide screens; a phone gets the host's notice.
  const agents = useMemo(() => agentPeers(peers), [peers]);
  const agentNow = useClock(agents.length > 0);
  const agentLogs = useActionLogs(agents);
  const agentCursorsOn = useWideScreen();
  // Sketches are drawn wherever the host can save them: desktops, tablets and phones.
  const canDrawSketch = !!api.saveSketch || !!api.mergeSketch;
  const [editingSketch, setEditingSketch] = useState<string | null>(null);
  const editingSketchRef = useRef<string | null>(null);
  editingSketchRef.current = editingSketch;
  const saveSketch = useCallback(
    async (id: string, content: SketchContent, base: SketchContent): Promise<SketchContent> => {
      let stored = content;
      if (api.mergeSketch) {
        // only what changed here travels; the server merges it with what others drew meanwhile
        const change = diffSketch(base, content);
        if (isEmptyChange(change)) return base;
        stored = parseSketch(await api.mergeSketch(id, change)) ?? content;
      } else if (api.saveSketch) {
        await api.saveSketch(id, content);
      } else return content;
      // what was stored is what the board shows, until the next fetch brings the stored copy
      setView((v) =>
        v
          ? {
              ...v,
              nodes: v.nodes.map((n) => (n.id === id ? { ...n, content: { ...stored } } : n)),
            }
          : v,
      );
      return stored;
    },
    [api],
  );
  // Cards per group frame, by the same rule the server lays them out with (first tag, or kind).
  const groupCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const n of view?.nodes ?? []) {
      if (n.proposal || n.kind === "part" || n.kind === "group") continue;
      const tag = n.tags?.[0];
      for (const key of [`kind:${n.kind}`, tag ? `tag:${tag}` : "untagged"]) {
        counts.set(key, (counts.get(key) ?? 0) + 1);
      }
    }
    return counts;
  }, [view]);
  const ctx = useMemo<CanvasUiContextValue>(
    () => ({
      locale,
      groupCounts,
      messages,
      compact,
      tool,
      getAssetUrl,
      editingSketch,
      onEditSketch: setEditingSketch,
      onSaveSketch: canDrawSketch ? saveSketch : undefined,
      canDrawSketch,
      onConvertNoteToShot: props.onConvertNoteToShot,
      onOpenShot: props.onOpenShot,
      agentWrites: props.agentWrites,
      onEdgeHover: setHoverEdge,
      onRemoveEdge: (id: string) => {
        setSelectedEdge(null);
        const entry = viewRef.current ? removedEntry(viewRef.current, [], [id]) : null;
        void api
          .removeEdge(id)
          .then(() => record(entry))
          .finally(() => void refresh());
      },
    }),
    // getAssetUrl is expected to be stable; callers wrap it in useCallback.
    [
      locale,
      messages,
      compact,
      tool,
      getAssetUrl,
      props.onConvertNoteToShot,
      props.onOpenShot,
      props.agentWrites,
      api,
      refresh,
      record,
      editingSketch,
      saveSketch,
      canDrawSketch,
      groupCounts,
    ],
  );

  const centerPosition = () => {
    const rect = wrapperRef.current?.getBoundingClientRect();
    return rf.screenToFlowPosition({
      x: (rect?.left ?? 0) + (rect?.width ?? 0) / 2,
      y: (rect?.top ?? 0) + (rect?.height ?? 0) / 2,
    });
  };

  // Stored boxes of the cards a new node must not land on (frames hold cards on purpose).
  const storedObstacles = (): Box[] =>
    (view?.nodes ?? [])
      .filter((n) => n.kind !== "part" && n.kind !== "group")
      .map((n) => ({
        x: n.x,
        y: n.y,
        // a node stored before sizes were kept has none: the default card box
        width: n.width || SHOT_SIZE.width,
        height: n.height || SHOT_SIZE.height,
      }));
  const freeSpotAtCenter = (size: { width: number; height: number }) => {
    const p = centerPosition();
    return spotNear({ x: p.x - size.width / 2, y: p.y - size.height / 2 }, size, storedObstacles());
  };

  /** The ids a place created: what the host answered, or what is new on the board. */
  const placedIds = (ids: string[] | void, before: Set<string>, v: CanvasView) =>
    Array.isArray(ids) ? ids : v.nodes.filter((n) => !before.has(n.id)).map((n) => n.id);
  const knownIds = () => new Set((viewRef.current?.nodes ?? []).map((n) => n.id));

  const addNote = async () => {
    const p = freeSpotAtCenter(NOTE_SIZE);
    const known = knownIds();
    const ids = await api.placeNodes([
      { kind: "note", x: p.x, y: p.y, ...NOTE_SIZE, content: messages.node.newNote, data: null },
    ]);
    const v = await refresh();
    if (v) record(addedEntry(v, placedIds(ids, known, v), []));
  };

  // A new sketch: a blank page in a free spot, and the pen is in the person's hand at once.
  const addSketch = async () => {
    const p = freeSpotAtCenter(SKETCH_SIZE);
    const known = new Set((view?.nodes ?? []).map((n) => n.id));
    const ids = await api.placeNodes([
      {
        kind: "sketch",
        x: p.x,
        y: p.y,
        ...SKETCH_SIZE,
        content: { ...emptySketch() },
        data: null,
      },
    ]);
    const v = await refresh();
    const made = v?.nodes.find((n) => n.kind === "sketch" && !known.has(n.id));
    if (v) record(addedEntry(v, placedIds(ids, known, v), []));
    if (made) setEditingSketch(made.id);
  };

  // Stored geometry in flow units (absolute for shots inside a part): what the layout says, not
  // what the current zoom happens to render (zoomed out, cards are compact).
  const boxOf = (n: RjNode): Box => {
    const at = rf.getInternalNode(n.id)?.internals.positionAbsolute ?? n.position;
    return { x: at.x, y: at.y, width: n.data.node.width, height: n.data.node.height };
  };
  const isFrame = (n: RjNode) => n.data.node.kind === "part" || n.data.node.kind === "group";
  const referenceSpot = (at: { x: number; y: number }, shotId: string | null) => {
    const all = rf.getNodes();
    const shot = shotId ? all.find((n) => n.id === shotId) : undefined;
    if (shot) {
      const parent = shot.parentId ? all.find((n) => n.id === shot.parentId) : undefined;
      const obstacles = all.filter((n) => n.id !== shot.id && n.id !== parent?.id).map(boxOf);
      return spotBeside(
        boxOf(shot),
        parent ? boxOf(parent) : null,
        REFERENCE_SIZE,
        obstacles,
        REFERENCE_GAP,
      );
    }
    const start = { x: at.x - REFERENCE_SIZE.width / 2, y: at.y - REFERENCE_SIZE.height / 2 };
    return spotNear(start, REFERENCE_SIZE, all.filter((n) => !isFrame(n)).map(boxOf));
  };

  // A reference lands as a plain image node (layout only, ADR-008); over a shot, the host has
  // already noted it on the shot and the canvas draws the REFERENCE edge between them.
  const placeReference = async (
    payload: string,
    at: { x: number; y: number },
    shot: { id: string; code: string } | null,
  ) => {
    const handler = props.onDropReference;
    if (!handler) return;
    const saved = await handler(payload, { shotCode: shot?.code ?? null });
    if (!saved) return;
    const before = new Set((view?.nodes ?? []).map((n) => n.id));
    // beside its shot, or near the drop point, never on top of other cards (zoom-independent)
    const { x, y } = referenceSpot(at, shot?.id ?? null);
    const ids = await api.placeNodes([
      {
        kind: "image",
        x,
        y,
        ...REFERENCE_SIZE,
        content: { asset: saved.asset, caption: saved.caption },
        data: null,
      },
    ]);
    let placedId = Array.isArray(ids) ? ids[0] : undefined;
    let edgeIds: string[] = [];
    if (shot) {
      if (!placedId) {
        const after = await api.getCanvas(canvasName);
        placedId = after.nodes.find(
          (n) =>
            !before.has(n.id) && n.kind === "image" && asRecord(n.content).asset === saved.asset,
        )?.id;
      }
      if (placedId) {
        const made = await api.addEdges([{ source: placedId, target: shot.id, kind: "reference" }]);
        if (Array.isArray(made)) edgeIds = made;
      }
    }
    const v = await refresh();
    // the card and its line to the shot are one step
    if (v) record(addedEntry(v, placedId ? [placedId] : placedIds(ids, before, v), edgeIds));
  };
  // Centre of what the host's chrome leaves free (sidebar, panels, inspector), not of the element:
  // an added reference must land where the person can see it.
  const freeCenter = () => {
    const box = flowAreaRef.current?.getBoundingClientRect();
    if (!box) return centerPosition();
    const area = freeRect(box, props.insets, { top: TOP_OVERLAY_PX, bottom: BOTTOM_OVERLAY_PX });
    return rf.screenToFlowPosition({
      x: box.left + area.x + area.width / 2,
      y: box.top + area.y + area.height / 2,
    });
  };
  // a shot card's rectangle by its code (where a comment pin sits); null when it is not here
  const shotBox = (code: string) => {
    const node = rf
      .getNodes()
      .find(
        (n) =>
          n.data.node.kind === "shot" &&
          (n.data.node.data as { code?: string } | null)?.code === code,
      );
    if (!node) return null;
    const at = boxOf(node);
    return { x: at.x, y: at.y, w: at.width, h: at.height };
  };
  // a reference card's rectangle by node kind and row id (where a comment pin on it sits)
  const refBox = (type: NodeAnchorType, ref: string) => {
    const node = rf.getNodes().find((n) => n.data.node.kind === type && n.data.node.ref === ref);
    if (!node) return null;
    const at = boxOf(node);
    return { x: at.x, y: at.y, w: at.width, h: at.height };
  };
  const refBoxRef = useRef(refBox);
  refBoxRef.current = refBox;
  const placeReferenceRef = useRef(placeReference);
  placeReferenceRef.current = placeReference;
  const freeCenterRef = useRef(freeCenter);
  freeCenterRef.current = freeCenter;
  const onReadyRef = useRef(props.onReady);
  onReadyRef.current = props.onReady;
  const selectedShotRef = useRef<{ id: string; code: string } | null>(null);
  selectedShotRef.current =
    selectedShots.length === 1 && selectedShots[0]
      ? { id: selectedShots[0].id, code: (selectedShots[0].data.node.data as ShotData).code }
      : null;
  const shotBoxRef = useRef(shotBox);
  shotBoxRef.current = shotBox;
  useEffect(() => {
    onReadyRef.current?.({
      addReference: (payload) =>
        placeReferenceRef.current(payload, freeCenterRef.current(), selectedShotRef.current),
      pinScreenPoint: (anchor) => {
        const at = pinPoint(anchor, shotBoxRef.current, refBoxRef.current);
        return at ? rf.flowToScreenPosition(at) : null;
      },
    });
  }, [rf]);

  const group = async () => {
    const b = getNodesBounds(selectedShots);
    const pad = 40;
    const known = knownIds();
    const ids = await api.placeNodes([
      {
        kind: "group",
        x: b.x - pad,
        y: b.y - pad - 16,
        width: b.width + pad * 2,
        height: b.height + pad * 2 + 16,
        content: "",
        data: null,
      },
    ]);
    const v = await refresh();
    if (v) record(addedEntry(v, placedIds(ids, known, v), []));
  };

  /** Removes nodes from the canvas only (shots are never deleted); one step puts them all back. */
  const removeNodes = (ids: string[]) => {
    if (ids.length === 0) return;
    const entry = viewRef.current ? removedEntry(viewRef.current, ids) : null;
    void Promise.all(ids.map((id) => api.removeNode(id)))
      .then(() => record(entry))
      .finally(() => void refresh());
  };
  const remove = () =>
    removeNodes(selectedNodes.filter((n) => !n.data.node.proposal).map((n) => n.id));

  const ask = (request: string) => {
    setAsking(true);
    setAskError(null);
    const ids = selectedNodes.map((n) => n.id);
    api
      .ask(request, ids.length > 0 ? { kind: "selection", ids } : { kind: "board" })
      .then((p) => {
        setProposal(p);
        return refresh();
      })
      .catch((e: unknown) => setAskError(askFailureOf(e)))
      .finally(() => setAsking(false));
  };

  const checkReality = () => {
    setAsking(true);
    api
      .ask(messages.batch.checkRealityRequest, {
        kind: "selection",
        ids: selectedShots.map((n) => n.id),
      })
      .then((p) => {
        setProposal(p);
        return refresh();
      })
      .catch((e: unknown) => setAskError(askFailureOf(e)))
      .finally(() => setAsking(false));
  };

  // Fits the given nodes in the free area: what the proposal panel, the host's insets and the
  // floating toolbar / ask bar leave. Measured from the element, not from React Flow's store,
  // which still holds the width the canvas had before the panel opened.
  const fitNodes = (
    nodeList: RjNode[],
    opts: { maxZoom?: number; padding?: number; duration?: number } = {},
  ) => {
    const box = flowAreaRef.current?.getBoundingClientRect();
    if (!box || nodeList.length === 0) return;
    fitBounds(getNodesBounds(nodeList), opts);
  };
  const fitBounds = (
    bounds: { x: number; y: number; width: number; height: number },
    opts: { maxZoom?: number; padding?: number; duration?: number } = {},
  ) => {
    const box = flowAreaRef.current?.getBoundingClientRect();
    if (!box || bounds.width === 0 || bounds.height === 0) return;
    // the ask bar floats over the bottom of the area: keep the board above it
    // measured now, not once: the bar's height changes with its chip/error row
    const overlay = overlayRef.current?.getBoundingClientRect();
    const overlayPx = overlay ? Math.max(0, box.bottom - overlay.top) : BOTTOM_OVERLAY_PX;
    const area = freeRect(box, props.insets, { top: TOP_OVERLAY_PX, bottom: overlayPx });
    const { duration = 300, ...fitOpts } = opts;
    void rf.setViewport(fitViewport(bounds, area, fitOpts), { duration });
  };
  // Drawing on a sketch seen from far away is no use: take the view to it (and only when it is
  // small on screen, so a view the person set up is left as it is).
  useEffect(() => {
    if (!editingSketch || rf.getViewport().zoom >= 0.8) return;
    const n = view?.nodes.find((x) => x.id === editingSketch);
    if (n)
      fitBounds(
        { x: n.x, y: n.y, width: n.width, height: n.height },
        { maxZoom: 1.5, padding: 0.3 },
      );
  }, [editingSketch]);
  // The sketch being drawn is not draggable: a draggable node carries React Flow's `nopan`, which
  // would stop a finger from panning (or two from zooming) over it while a pen is drawing.
  useEffect(() => {
    setNodes((prev) => {
      const next = prev.map((n) => {
        const node = n.data.node;
        const want = n.id !== editingSketch && node.proposal == null && node.kind !== "part";
        return n.draggable === want ? n : { ...n, draggable: want };
      });
      return next.some((n, i) => n !== prev[i]) ? next : prev;
    });
  }, [editingSketch, setNodes]);
  // The sketch being drawn was removed (by someone else, or a proposal): there is nothing to edit.
  useEffect(() => {
    if (editingSketch && view && !view.nodes.some((n) => n.id === editingSketch)) {
      setEditingSketch(null);
    }
  }, [view, editingSketch]);
  // Fits the board from what the layout stored (not from measured cards, which change with zoom).
  const fitView = (v: CanvasView) =>
    fitBoxes(
      v.nodes.filter((n) => n.proposal == null),
      prefersMotion() ? 400 : 0,
    );
  const fitBoxes = (
    list: { x: number; y: number; width: number; height: number }[],
    duration: number,
  ) => {
    if (list.length === 0) return;
    const x = Math.min(...list.map((n) => n.x));
    const y = Math.min(...list.map((n) => n.y));
    fitBounds(
      {
        x,
        y,
        width: Math.max(...list.map((n) => n.x + n.width)) - x,
        height: Math.max(...list.map((n) => n.y + n.height)) - y,
      },
      { duration },
    );
  };

  // «Ordenar»: one server-side layout, then the view fits the new board. The boxes it replaced
  // are one undo step (⌘Z or the toolbar), so a layout is always safe to try.
  const [layoutError, setLayoutError] = useState(false);
  // After «by tags» / «by node type», a line says what came out and that ⌘Z puts it back.
  const [arranged, setArranged] = useState<string | null>(null);
  useEffect(() => {
    if (!arranged) return;
    const t = setTimeout(() => setArranged(null), ARRANGED_NOTE_MS);
    return () => clearTimeout(t);
  }, [arranged]);
  const arrange = async (mode: LayoutMode, within?: LayoutWithin) => {
    batcher.flush(); // a drag still waiting to be sent must not land after the layout
    // the board as it is now, for the undo: boxes, and the group frames the layout adds or drops
    const before: CanvasView | null = view
      ? {
          ...view,
          nodes: view.nodes.map((n) => {
            const at = batcher.pending().get(n.id);
            return at ? { ...n, x: at.x, y: at.y } : n;
          }),
        }
      : null;
    setLayoutError(false);
    setArranged(null);
    try {
      await api.layout(mode, mode === "selection" ? selectedIds : undefined, within);
    } catch {
      setLayoutError(true);
      return;
    }
    const v = await refresh();
    if (!v) return;
    if (before) record(arrangeEntry(before, v));
    if (mode === "tags" || mode === "kinds") {
      const frames = v.nodes.filter((n) => !n.proposal && groupKeyOf(n) !== null).length;
      const cards = v.nodes.filter(
        (n) => !n.proposal && n.kind !== "part" && n.kind !== "group",
      ).length;
      setArranged(
        format(mode === "tags" ? messages.toolbar.arrangedTags : messages.toolbar.arrangedKinds, {
          groups: frames,
          n: cards,
          keys: isApplePlatform() ? "⌘Z" : "Ctrl+Z",
        }),
      );
    }
    fitView(v);
  };

  // «Etiquetar» (T): free tags on the selected cards; each change is one undo step.
  const canTag = api.setTags !== undefined;
  const [tagging, setTagging] = useState(false);
  const [tagError, setTagError] = useState(false);
  const taggable = selectedNodes.filter(
    (n) => !n.data.node.proposal && n.data.node.kind !== "part" && n.data.node.kind !== "group",
  );
  const taggableRef = useRef(taggable);
  taggableRef.current = taggable;
  useEffect(() => {
    if (taggable.length === 0) setTagging(false);
  }, [taggable.length]);
  // Writes set the exact tags, so a second click before the board reloads must start from what
  // the first one wrote: tags sent but not read back yet are kept here until every write is in.
  const sentTags = useRef(new Map<string, string[]>());
  const tagWrites = useRef(0);
  const changeTags = async (change: (tags: string[]) => string[]) => {
    const setTags = api.setTags;
    if (!setTags) return;
    const before = taggableRef.current.map((n) => ({
      id: n.id,
      tags: [...(sentTags.current.get(n.id) ?? n.data.node.tags ?? [])],
    }));
    const after = before.map((t) => ({ id: t.id, tags: change(t.tags) }));
    const entry = tagEntry(before, after);
    if (!entry || entry.redo.kind !== "tags") return;
    const items = entry.redo.tags;
    for (const t of items) sentTags.current.set(t.id, t.tags);
    tagWrites.current += 1;
    setTagError(false);
    try {
      await enqueue(() => setTags(items));
      record(entry);
    } catch {
      setTagError(true);
      for (const t of items) sentTags.current.delete(t.id);
    }
    await refresh();
    tagWrites.current -= 1;
    if (tagWrites.current === 0) sentTags.current.clear();
  };
  const addTag = (raw: string) => {
    const tag = normalizeTag(raw);
    if (tag) void changeTags((tags) => (tags.includes(tag) ? tags : [...tags, tag]));
  };
  const removeTag = (tag: string) => void changeTags((tags) => tags.filter((t) => t !== tag));
  const canTagRef = useRef(canTag);
  canTagRef.current = canTag;
  // «T» opens «Etiquetar» on the selection (not while typing, not with a modifier)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.key.toLowerCase() !== "t") return;
      const el = e.target as HTMLElement | null;
      if (
        el &&
        (/^(input|textarea|select)$/i.test(el.tagName) ||
          el.isContentEditable ||
          el.closest?.('[role="dialog"]'))
      )
        return;
      if (!canTagRef.current || taggableRef.current.length === 0) return;
      if (editingSketchRef.current) return;
      e.preventDefault();
      setTagging(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  /** Takes back (or puts again) the last step, stores it, and only then moves the stacks. */
  const step = async (dir: "undo" | "redo") => {
    if (historyBusyRef.current) return;
    const entry = dir === "undo" ? history.peekUndo() : history.peekRedo();
    if (!entry) return;
    historyBusyRef.current = true;
    setHistoryBusy(true);
    setHistoryError(null);
    batcher.flush(); // a drag still waiting goes first (same write line)
    let ok = false;
    try {
      await enqueue(async () => {
        const current = await api.getCanvas(canvasName);
        const op = dir === "undo" ? entry.undo : entry.redo;
        // what is removed now is what the step after puts back (a note's text typed since)
        if (op.kind === "remove") {
          if (dir === "undo") entry.redo = refreshPlace(entry.redo, history, current);
          else entry.undo = refreshPlace(entry.undo, history, current);
        }
        await applyOp(op, api, history, current);
      });
      if (dir === "undo") history.commitUndo();
      else history.commitRedo();
      ok = true;
    } catch {
      setHistoryError(dir);
    } finally {
      historyBusyRef.current = false;
      setHistoryBusy(false);
      setHistoryTick((t) => t + 1);
    }
    // what the server holds now is what the board shows, whether the step went through or not
    const v = await refresh();
    if (ok && v && entry.action === "arrange") fitView(v);
  };
  const stepRef = useRef(step);
  stepRef.current = step;
  // ⌘Z / Ctrl+Z undoes, ⇧⌘Z / Ctrl+Shift+Z / Ctrl+Y redoes. A text field keeps its own undo, and
  // nothing happens mid-drag, while a sketch is being drawn or over a dialog.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
      const k = e.key.toLowerCase();
      const undo = k === "z" && !e.shiftKey;
      const redo = (k === "z" && e.shiftKey) || (k === "y" && e.ctrlKey && !e.shiftKey);
      if (!undo && !redo) return;
      const el = e.target as HTMLElement | null;
      if (
        el &&
        (/^(input|textarea|select)$/i.test(el.tagName) ||
          el.isContentEditable ||
          el.closest?.('[role="dialog"]'))
      )
        return;
      if (editingSketchRef.current || draggingIds.current.size > 0) return;
      e.preventDefault();
      void stepRef.current(undo ? "undo" : "redo");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const fitBoard = () => {
    fitNodes(rf.getNodes(), { duration: awaitingFirstFitRef.current ? 0 : 300 });
    setAwaitingFirstFit(false);
  };

  // The board is fitted once its nodes are measured (React Flow's own fit-on-init runs then too,
  // so ours goes after it) and only once per board.
  const nodesReady = useNodesInitialized();
  useEffect(() => {
    if (!fitBoardNext.current || !nodesReady || nodes.length === 0) return;
    fitBoardNext.current = false;
    // no cleanup: a re-render in the beat must not drop the one fit this board gets
    setTimeout(fitBoard, FIT_AFTER_BOARD_MS);
  }, [nodesReady, nodes.length]);

  // Never leave the board hidden: an empty board has nothing to fit, and a slow one is fitted
  // (without animation) and shown after 4 s, so it never appears at the wrong framing first.
  useEffect(() => {
    if (!awaitingFirstFit) return;
    const empty = view !== null && view.nodes.length === 0;
    const t = setTimeout(
      () => {
        if (!empty) fitNodes(rf.getNodes(), { duration: 0 });
        setAwaitingFirstFit(false);
      },
      empty ? 0 : 4000,
    );
    return () => clearTimeout(t);
  }, [awaitingFirstFit, view]);

  // A new highlight list brings those shots into view, clear of the host's chrome.
  const fittedHighlight = useRef("");
  useEffect(() => {
    if (highlightKey === "") {
      fittedHighlight.current = "";
      return;
    }
    if (fittedHighlight.current === highlightKey || !nodesReady || highlightedIds.size === 0)
      return;
    fittedHighlight.current = highlightKey;
    fitNodes(
      rf.getNodes().filter((n) => highlightedIds.has(n.id)),
      { maxZoom: 1, padding: 0.12 },
    );
  }, [highlightKey, nodesReady, highlightedIds]);

  const proposeBoard = (text: string) => {
    if (!api.fromSentence) return;
    setSentence({ busy: true, steps: [], notice: null, last: text });
    api
      .fromSentence(text, {
        onStep: (step) =>
          setSentence((cur) => ({
            ...cur,
            steps: cur.steps.some((x) => x.id === step.id)
              ? cur.steps.map((x) => (x.id === step.id ? step : x))
              : [...cur.steps, step],
          })),
      })
      .then(async (result) => {
        if (result.proposal) setProposal(result.proposal);
        setSentence((cur) => ({
          ...cur,
          busy: false,
          notice: result.proposal ? null : { kind: "reply", text: result.reply },
        }));
        await refresh();
        // the board arrives out of view of the empty canvas: bring it all in
        fitBoardNext.current = result.proposal !== null;
      })
      .catch(() => setSentence((cur) => ({ ...cur, busy: false, notice: { kind: "error" } })));
  };

  const closeProposal = (action: Promise<void>) => {
    if (accepting) return;
    setAccepting(true);
    void action
      .then(() => {
        setProposal(null);
        return refresh();
      })
      .finally(() => setAccepting(false));
  };

  const isReferenceDrag = (e: DragEvent) =>
    Boolean(props.onDropReference && e.dataTransfer?.types.includes(REFERENCE_DRAG_MIME));
  // The shot card under the pointer, if any: a reference dropped on it is linked to it.
  const shotAt = (point: { x: number; y: number }) => {
    const hit = rf.getNodes().find((n) => {
      if (n.data.node.kind !== "shot" || n.data.node.proposal) return false;
      // a shot inside a part group has a position relative to it
      const at = rf.getInternalNode(n.id)?.internals.positionAbsolute ?? n.position;
      const w = n.measured?.width ?? n.width ?? n.data.node.width;
      const h = n.measured?.height ?? n.height ?? n.data.node.height;
      return point.x >= at.x && point.x <= at.x + w && point.y >= at.y && point.y <= at.y + h;
    });
    return hit ? { id: hit.id, code: (hit.data.node.data as ShotData).code } : null;
  };

  const onDrop = (e: DragEvent) => {
    setDragOver(false);
    if (isReferenceDrag(e)) {
      e.preventDefault();
      const payload = e.dataTransfer?.getData(REFERENCE_DRAG_MIME) ?? "";
      const at = rf.screenToFlowPosition({ x: e.clientX, y: e.clientY });
      // the host reports a failed save; nothing is placed then
      if (payload) void placeReference(payload, at, shotAt(at)).catch(() => undefined);
      return;
    }
    const files = Array.from(e.dataTransfer?.files ?? []);
    if (files.length === 0 || !props.onDropFiles) return;
    e.preventDefault();
    props.onDropFiles(files, rf.screenToFlowPosition({ x: e.clientX, y: e.clientY }));
  };
  const onDragOver = (e: DragEvent) => {
    if (isReferenceDrag(e)) {
      // no full-board hint: the drop lands where the pointer is, maybe on a shot
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
      return;
    }
    if (!props.onDropFiles || !e.dataTransfer?.types.includes("Files")) return;
    e.preventDefault();
    setDragOver(true);
  };

  const parts = useMemo(
    () =>
      (view?.nodes ?? [])
        .filter((n) => n.kind === "part")
        .map((n) => {
          const d = n.data as { order: number; name: string } | null;
          return { id: n.id, order: d?.order ?? 0, label: d ? `${d.order} · ${d.name}` : n.id };
        })
        .sort((a, b) => a.order - b.order),
    [view],
  );

  if (loadError && !view) {
    return (
      <div className="rj-canvas flex h-full w-full flex-col items-center justify-center gap-3 text-[14px]">
        <p>{messages.status.error}</p>
        <button
          type="button"
          onClick={() => void refresh()}
          className="rounded-[var(--radius-sm)] border border-[var(--control-border)] px-3 py-1.5"
        >
          {messages.status.retry}
        </button>
      </div>
    );
  }

  // «Etiquetar» opens under the bar of the selection (the batch bar of shots, or the plain one)
  const tagPopover =
    tagging && taggable.length > 0 ? (
      <TagPopover
        messages={messages}
        selection={taggable.map((n) => ({ id: n.id, tags: n.data.node.tags ?? [] }))}
        known={boardTags(view?.nodes ?? [])}
        counts={tagCounts(view?.nodes ?? [])}
        onAdd={addTag}
        onRemove={removeTag}
        onClose={() => setTagging(false)}
        error={tagError}
      />
    ) : null;

  const selecting = tool === "select";
  const inset = normalizeInsets(props.insets);
  const freeStyle = {
    top: inset.top,
    right: inset.right,
    bottom: inset.bottom,
    left: inset.left,
  };
  // The sentence box shows on an empty canvas of an empty project, until a board (even a proposed
  // one) is on it.
  const showSentence =
    props.emptyProject === true &&
    api.fromSentence !== undefined &&
    view !== null &&
    view.nodes.length === 0 &&
    proposal === null;
  const autoSent = useRef(false);
  useEffect(() => {
    if (!showSentence || autoSent.current || !props.autoSentence) return;
    autoSent.current = true;
    proposeBoard(props.autoSentence);
  });
  return (
    <CanvasUiContext.Provider value={ctx}>
      <div
        ref={wrapperRef}
        role="presentation"
        data-tool={tool}
        data-compact={compact ? "true" : "false"}
        data-connecting={connecting ? "true" : undefined}
        className={`rj-canvas relative flex h-full w-full overflow-hidden ${props.className ?? ""}`}
        onDrop={onDrop}
        onDragOver={onDragOver}
        onDragLeave={() => setDragOver(false)}
      >
        <div
          ref={flowAreaRef}
          className="relative min-w-0 flex-1"
          onPointerMove={onPointerMove}
          onPointerLeave={() => onPresenceRef.current?.({ cursor: null })}
        >
          {!view && (
            <p
              role="status"
              className="absolute inset-0 z-10 flex items-center justify-center text-[var(--fg-muted)]"
            >
              {messages.status.loading}
            </p>
          )}
          {initial && (
            <ReactFlow<RjNode>
              nodes={displayNodes}
              edges={edges}
              nodeTypes={nodeTypes}
              edgeTypes={edgeTypes}
              connectionLineComponent={ConnectionLine}
              elevateEdgesOnSelect={false}
              onEdgeClick={(_, edge) => setSelectedEdge(edge.id)}
              onPaneClick={(event) => {
                setSelectedEdge(null);
                if (props.commentMode && props.onCommentAt) {
                  const at = rf.screenToFlowPosition({ x: event.clientX, y: event.clientY });
                  props.onCommentAt({ kind: "canvas", x: Math.round(at.x), y: Math.round(at.y) });
                }
              }}
              onNodeClick={(_, node) => {
                setSelectedEdge(null);
                if (!props.commentMode || !props.onCommentAt) return;
                const n = node.data.node;
                if (n.kind === "shot") {
                  const code = (n.data as { code?: string } | null)?.code;
                  if (code) props.onCommentAt({ kind: "shot", code });
                } else if (
                  n.ref &&
                  n.kind !== "part" &&
                  NODE_ANCHOR_TYPES.includes(n.kind as NodeAnchorType)
                ) {
                  // a place, permit, document or voice block: the thread hangs from its row, not the spot
                  props.onCommentAt({
                    kind: "node",
                    type: n.kind as NodeAnchorType,
                    ref: n.ref,
                    ...(rowLabel(n) ? { label: rowLabel(n) as string } : {}),
                  });
                }
              }}
              onConnectStart={() => setConnecting(true)}
              onConnectEnd={() => setConnecting(false)}
              onNodesChange={onNodesChange}
              onConnect={onConnect}
              onSelectionChange={({ nodes: sel }) => {
                const ids = sel.map((n) => n.id);
                setSelectedIds((prev) =>
                  prev.length === ids.length && prev.every((id, i) => id === ids[i]) ? prev : ids,
                );
              }}
              onNodeDragStart={(_, node, dragged) => {
                for (const n of dragged) draggingIds.current.add(n.id);
                dragFrom.current = absolutePosition(node);
                dragBefore.current = dragged.map((n) => ({
                  id: n.id,
                  x: Math.round(n.position.x),
                  y: Math.round(n.position.y),
                }));
              }}
              onNodeDrag={(_, node) => {
                const at = absolutePosition(node);
                const from = dragFrom.current ?? at;
                onPresenceRef.current?.({
                  moving: {
                    id: node.id,
                    x: at.x,
                    y: at.y,
                    fromX: from.x,
                    fromY: from.y,
                    ...(nodeLabel(node.id) ? { label: nodeLabel(node.id) as string } : {}),
                  },
                });
              }}
              onNodeDragStop={(_, _node, dragged) => {
                // a drag of one or many cards is one step
                record(
                  moveEntry(
                    "move",
                    dragBefore.current,
                    dragged.map((n) => ({
                      id: n.id,
                      x: Math.round(n.position.x),
                      y: Math.round(n.position.y),
                    })),
                  ),
                );
                dragBefore.current = [];
                dragFrom.current = null;
                onPresenceRef.current?.({ moving: null });
                draggingIds.current.clear();
                if (refreshAfterDrag.current) {
                  refreshAfterDrag.current = false;
                  void refresh();
                }
              }}
              onMoveStart={(event) => {
                // a non-null event means the person moved the view, not code
                if (event) setFollowing(null);
              }}
              onMove={(_, vp) => {
                setZoom((z) => (Math.abs(z - vp.zoom) < 0.001 ? z : vp.zoom));
                sendViewport(vp, false);
              }}
              onMoveEnd={(_, vp) => sendViewport(vp, true)}
              onBeforeDelete={async ({ nodes: del }) => ({
                // never a ghost, and never the sketch being drawn on (Backspace must not delete it)
                nodes: del.filter(
                  (n) =>
                    !(n.data as RjNode["data"]).node.proposal && n.id !== editingSketchRef.current,
                ),
                edges: [],
              })}
              onNodesDelete={(deleted) => removeNodes(deleted.map((n) => n.id))}
              deleteKeyCode={["Backspace", "Delete"]}
              nodesDraggable={tool !== "hand"}
              nodesConnectable={tool === "connect"}
              panOnDrag={selecting ? [1, 2] : true}
              selectionOnDrag={selecting}
              selectionMode={SelectionMode.Partial}
              // The board is fitted once, by fitBoard, into the free area; React Flow's own fit would
              // paint a different framing first and then jump (QA 2026-11-23).
              style={awaitingFirstFit ? { opacity: 0 } : undefined}
              fitView={!initial?.viewport && !hasInsets.current}
              defaultViewport={initial?.viewport ?? undefined}
              minZoom={0.1}
              maxZoom={2}
              proOptions={{ hideAttribution: true }}
            >
              {peers.length > 0 && (
                <>
                  <PeerMoves peers={peers} messages={messages} labelOf={nodeLabel} box={nodeBox} />
                  <PeerSelectionLabels peers={peers} box={nodeBox} />
                  <PeerCursors peers={peers} messages={messages} animate={prefersMotion()} />
                  {agents.length > 0 && (
                    <>
                      <AgentHalos agents={agents} box={agentBox} now={agentNow} />
                      {agentCursorsOn && (
                        <AgentCursors
                          agents={agents}
                          box={agentBox}
                          rects={nodes.flatMap((n) => nodeBox(n.id) ?? [])}
                          messages={messages}
                          animate={prefersMotion()}
                          now={agentNow}
                        />
                      )}
                    </>
                  )}
                </>
              )}
              {(props.commentPins?.length || props.commentDraft) && (
                <CommentPins
                  pins={props.commentPins ?? []}
                  draft={props.commentDraft}
                  selectedId={props.selectedPinId}
                  visible={props.showCommentPins !== false}
                  shotBox={shotBox}
                  nodeBox={refBox}
                  messages={messages}
                  onOpen={(id) => props.onPinOpen?.(id)}
                />
              )}
              {props.threadWindow && (
                <AnchoredWindow
                  anchor={props.threadWindow.anchor}
                  shotBox={shotBox}
                  nodeBox={refBox}
                  insets={props.insets}
                  label={props.threadWindow.label}
                >
                  {props.threadWindow.children}
                </AnchoredWindow>
              )}
              {minimap && (
                <MiniMap
                  pannable
                  zoomable
                  position="bottom-right"
                  style={{ marginRight: inset.right + 15, marginBottom: inset.bottom + 15 }}
                  nodeColor={(n) => {
                    const d = (n.data as RjNode["data"] | undefined)?.node;
                    return d?.kind === "shot"
                      ? REALITY_COLOR[(d.data as ShotData).reality]
                      : "var(--control-border)";
                  }}
                />
              )}
              {minimap && peers.some((p) => p.viewport) && (
                <PeerMinimapViews
                  peers={peers}
                  rects={nodes.flatMap((n) => nodeBox(n.id) ?? [])}
                  style={{ marginRight: inset.right + 15, marginBottom: inset.bottom + 15 }}
                />
              )}
            </ReactFlow>
          )}

          {agentCursorsOn && agents.length > 0 && (
            <AgentActivityStrip
              agents={agents}
              logs={agentLogs}
              followKey={followingUser}
              messages={messages}
              now={agentNow}
              left={inset.left + 15}
              bottom={inset.bottom + 15 + ASK_CLEARANCE_PX}
            />
          )}

          {followingUser && lastFollowed.current && (
            <>
              <FollowFrame peer={lastFollowed.current} />
              <FollowBanner
                peer={lastFollowed.current}
                messages={messages}
                sees={followSees}
                gone={followGone}
                top={inset.top + TOOLBAR_GAP_PX + 56}
                left={inset.left}
                right={inset.right}
                onStop={() => setFollowing(null)}
              />
            </>
          )}

          {compact && (
            <div
              data-testid="semantic-zoom-legend"
              style={{
                right: inset.right + 15,
                bottom: inset.bottom + 15 + MINIMAP_HEIGHT_PX + 10,
              }}
              className="pointer-events-none absolute z-10 flex items-center gap-3 font-[family-name:var(--font-mono)] text-[10px] tracking-[1.5px] text-[var(--fg-muted)]"
            >
              {(["safe", "permit", "to_check", "changed"] as const).map((r) => (
                <span key={r} className="flex items-center gap-1">
                  <span className="h-3 w-[3px]" style={{ background: REALITY_COLOR[r] }} />
                  {messages.reality[r]}
                </span>
              ))}
              <span>{messages.toolbar.semanticZoom}</span>
            </div>
          )}

          {showSentence && (
            <div
              style={freeStyle}
              className="pointer-events-none absolute z-10 flex items-center justify-center"
            >
              <FromSentence
                messages={messages}
                initial={sentence.last}
                busy={sentence.busy}
                steps={sentence.steps}
                notice={sentence.notice}
                onSubmit={proposeBoard}
              />
            </div>
          )}

          {dragOver && (
            <div
              style={{
                top: inset.top + 12,
                right: inset.right + 12,
                bottom: inset.bottom + 12,
                left: inset.left + 12,
              }}
              className="pointer-events-none absolute z-10 flex items-center justify-center rounded-[var(--radius)] border-2 border-dashed border-[var(--accent)] bg-[var(--accent-soft)] text-[14px] text-[var(--accent)] opacity-90"
            >
              {messages.drop.hint}
            </div>
          )}

          {selectedShots.length >= 2 && (
            <div
              data-testid="batch-bar-slot"
              style={{ ...freeStyle, top: inset.top + TOOLBAR_GAP_PX + BATCH_BAR_OFFSET_PX }}
              className="pointer-events-none absolute z-20 flex flex-col items-center gap-2"
            >
              <BatchBar
                messages={messages}
                shotCount={selectedShots.length}
                onMap={props.onShowMap && (() => props.onShowMap?.(shotCodes))}
                onOrderBySun={props.onOrderBySun && (() => props.onOrderBySun?.(shotCodes))}
                onGroup={() => void group()}
                onTag={canTag ? () => setTagging((t) => !t) : undefined}
                onCheckReality={checkReality}
                onGenerateFrames={
                  props.onGenerateFrames && (() => props.onGenerateFrames?.(shotCodes))
                }
                onGuideWithThese={
                  props.onGuideWithThese && (() => props.onGuideWithThese?.(shotCodes))
                }
                onRemove={remove}
              />
              {tagPopover}
            </div>
          )}

          {selectedShots.length < 2 && (tagging || taggable.length >= 2) && (
            <div
              data-testid="selection-bar-slot"
              style={{ ...freeStyle, top: inset.top + TOOLBAR_GAP_PX + BATCH_BAR_OFFSET_PX }}
              className="pointer-events-none absolute z-20 flex flex-col items-center gap-2"
            >
              {selectedShots.length < 2 && taggable.length >= 2 && (
                <SelectionBar
                  messages={messages}
                  count={taggable.length}
                  tagging={tagging}
                  onTag={canTag ? () => setTagging((t) => !t) : undefined}
                  onArrange={() => void arrange("selection")}
                  onRemove={remove}
                />
              )}
              {tagPopover}
            </div>
          )}

          {arranged && (
            <div
              style={{ ...freeStyle, top: "auto" }}
              className="pointer-events-none absolute z-10 flex justify-center pb-24"
            >
              <p
                role="status"
                data-testid="arranged-note"
                className="rounded-[var(--radius)] border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-[0.75rem] text-[var(--fg)] shadow-[0_10px_30px_rgba(0,0,0,0.4)]"
              >
                {arranged}
              </p>
            </div>
          )}

          <div
            ref={overlayRef}
            style={{ ...freeStyle, top: "auto" }}
            className="pointer-events-none absolute z-10 flex flex-col items-center gap-2 pb-4"
          >
            <AskBar
              messages={messages}
              selectionCount={selectedIds.length}
              busy={asking}
              error={askError !== null}
              failure={askError}
              onSubmit={ask}
            />
          </div>

          <div
            style={{ ...freeStyle, top: inset.top + TOOLBAR_GAP_PX, bottom: "auto" }}
            className="pointer-events-none absolute z-10 flex justify-center"
          >
            <Toolbar
              messages={messages}
              tool={tool}
              zoom={zoom}
              parts={parts}
              minimap={minimap}
              onTool={setTool}
              onAddNote={() => void addNote()}
              onAddSketch={canDrawSketch ? () => void addSketch() : undefined}
              sketching={editingSketch !== null}
              onNewShot={props.onNewShot && (() => props.onNewShot?.(freeSpotAtCenter(SHOT_SIZE)))}
              onFit={fitBoard}
              onJump={(id) =>
                fitNodes(
                  rf.getNodes().filter((n) => n.id === id),
                  { maxZoom: 2, padding: 0.15 },
                )
              }
              onLayout={(mode, within) => void arrange(mode, within)}
              layoutError={layoutError}
              canArrangeSelection={selectedIds.length > 0}
              undoStep={history.peekUndo()}
              redoStep={history.peekRedo()}
              historyBusy={historyBusy}
              historyError={historyError}
              onUndo={() => void step("undo")}
              onRedo={() => void step("redo")}
              onToggleMinimap={() => setMinimap((v) => !v)}
              commentMode={props.commentMode}
              onToggleComment={
                props.onCommentModeChange
                  ? () => props.onCommentModeChange?.(!props.commentMode)
                  : undefined
              }
            />
          </div>
        </div>

        {proposal && (
          <ProposalPanel
            key={proposal.id}
            proposal={proposal}
            locale={locale}
            messages={messages}
            onAccept={(only) => closeProposal(api.acceptProposal(proposal.id, only))}
            onDiscard={() => closeProposal(api.discardProposal(proposal.id))}
            onAnother={
              sentence.last ? () => closeProposal(api.discardProposal(proposal.id)) : undefined
            }
            busy={accepting}
          />
        )}
      </div>
    </CanvasUiContext.Provider>
  );
}

export function ProjectCanvas(props: ProjectCanvasProps) {
  return (
    <ReactFlowProvider>
      <Inner {...props} />
    </ReactFlowProvider>
  );
}
