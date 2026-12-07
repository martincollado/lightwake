// SPDX-License-Identifier: AGPL-3.0-or-later

export type Reality = "safe" | "permit" | "to_check" | "changed";
export type ShootStatus = "pending" | "shot" | "discarded";
export type Origin = "manual" | "ai" | "mcp";

export type NodeKind =
  | "shot"
  | "part"
  | "location"
  | "voice_block"
  | "document"
  | "permit"
  | "note"
  | "image"
  | "file"
  | "link"
  | "sketch"
  | "group"
  | "heading"
  | "view";

export type EdgeKind = "free" | "sequence" | "inspires" | "alternative" | "reference";

export interface ShotData {
  code: string;
  what: string;
  reality: Reality;
  start_s: number | null;
  end_s: number | null;
  frame_asset: string | null;
  essential: boolean;
  /** Photo projects only (ADR-007); absent or null on video projects. */
  orientation?: "landscape" | "portrait" | "square" | null;
  takes_target?: number | null;
  delivery_target?: "web" | "print" | "instagram_feed" | "instagram_story" | "other" | null;
  delivery?: string | null;
}
export interface PartData {
  order: number;
  name: string;
  subtitle: string | null;
}
export interface VoiceBlockData {
  code: string;
  text: string;
  author: string | null;
}
export type NodeData = ShotData | PartData | VoiceBlockData | null;

/**
 * Free-form content. Text nodes (note, heading, link, image caption) carry a string;
 * location, document, permit, file and live-view nodes carry a JSON object (see
 * the `*Content` types below). Reference nodes never duplicate domain rows beyond
 * what is needed to paint the card.
 */
export type NodeContent = string | Record<string, unknown> | null;

export interface CanvasNode {
  id: string;
  kind: NodeKind;
  x: number;
  y: number;
  width: number;
  height: number;
  content: NodeContent;
  /**
   * The content exactly as the host stores it, when what the card paints is read from it (a note's
   * text out of its object, a place card painted from its row). Undo places this back; without it
   * `content` is used.
   */
  storedContent?: NodeContent;
  origin: Origin;
  /** Proposal id when the node is a ghost (not applied yet), otherwise null. */
  proposal: string | null;
  data: NodeData;
  /** Id of the domain row a reference node stands for (place, permit, document...); null on free nodes. */
  ref?: string | null;
  /**
   * Free tags the person put on the card (lowercase, in the order given). The first one decides
   * its column when the board is arranged by tags; the rest show as chips.
   */
  tags?: string[];
}

export interface CanvasEdge {
  id: string;
  source: string;
  target: string;
  kind: EdgeKind;
  label: string | null;
  proposal: string | null;
}

export interface CanvasView {
  canvas: { id: string; name: string; viewport: { x: number; y: number; zoom: number } | null };
  nodes: CanvasNode[];
  edges: CanvasEdge[];
}

export type NewNode = Omit<CanvasNode, "id" | "proposal" | "origin"> & {
  id?: string;
  origin?: Origin;
};
export type NewEdge = Pick<CanvasEdge, "source" | "target"> & {
  kind?: EdgeKind;
  label?: string | null;
};

export interface ProposalChange {
  op: string;
  data: Record<string, unknown>;
  why: string;
  /** Paid changes (e.g. frame generation) are never applied from this component. */
  paid: boolean;
  /** Display text for the change (the host/API may fill it); falls back to `op`. */
  title?: string;
  /** Estimated cost of this single change, in the proposal currency. */
  cost?: number | null;
  /** Decided already (card by card, elsewhere): not open to a new yes or no here. */
  state?: "applied" | "discarded";
}
export interface Proposal {
  id: string;
  summary: string;
  criteria: string[];
  changes: ProposalChange[];
  estimated_cost: number | null;
}

/** A step of the assistant's turn (fixed text from the server). */
export interface SentenceStep {
  id: string;
  text: string;
}
/** What «from one sentence» gives back: the board as a proposal, or only a reply (a question). */
export interface FromSentenceResult {
  proposal: Proposal | null;
  reply: string;
}

export type AskContext = { kind: "board" } | { kind: "selection"; ids: string[] };
export type LayoutMode = "parts" | "time" | "sites" | "grid" | "kinds" | "tags" | "selection";
/** The order inside each group when the board is arranged by kind or by tags. */
export type LayoutWithin = "code" | "time" | "as_is";
/** The tags one node has, exactly (what «Etiquetar» writes). */
export interface NodeTags {
  id: string;
  tags: string[];
}

/** Where a node was and how big it was: what «undo order» puts back. */
export interface NodeBox {
  id: string;
  x: number;
  y: number;
  width?: number;
  height?: number;
}

/** Content shapes for the live-view nodes (kind "view"). */
export interface ShotSummary {
  code: string;
  what: string;
  reality: Reality;
  start_s?: number | null;
  end_s?: number | null;
  frame_asset?: string | null;
  shoot_status?: ShootStatus;
}
export type ViewContent =
  | { view: "storyboard"; title?: string; shots: ShotSummary[] }
  | { view: "board"; title?: string; shots: (ShotSummary & { shoot_status: ShootStatus })[] }
  | {
      view: "compare";
      title?: string;
      locations: { name: string; reality: Reality; sun?: string; photo_asset?: string | null }[];
    }
  | {
      view: "callsheet";
      title?: string;
      date?: string;
      rows: { time: string; code: string; place: string; sun?: string; permit?: string }[];
    }
  | {
      /** The project's brief, filled in by the host from the live brief (never stored here). */
      view: "brief";
      title?: string;
      client?: string | null;
      self_initiated?: boolean;
      objective?: string;
      key_points?: string[];
      deliverables?: string[];
      /** Where «Open the brief» goes. */
      href?: string;
      /** Already formatted, in the person's language. */
      edited?: string | null;
      /** Nothing is written yet. */
      empty?: boolean;
    };

export interface LocationContent {
  name: string;
  reality?: Reality;
  sun?: string;
  map_asset?: string | null;
}
export interface InfoContent {
  title: string;
  excerpt?: string;
  status?: string;
}

/** What a live agent says it is doing (ADR-052): a ready-made sentence and the node ids it touches. */
export interface AgentActivity {
  status: "working" | "idle";
  tool: string;
  label: string;
  /** Canvas node ids (at most 20). */
  targets: string[];
}

/** The agent half of a peer (ADR-052): who it acts for and what it is doing. Plain text only. */
export interface CanvasAgent {
  /** Full name of the person it acts for (shown as a first name); null when the server did not say. */
  behalf: string | null;
  activity: AgentActivity | null;
  /** Wall clock (ms) of the last beacon, for «en espera» after 30 s of silence. */
  updatedAt: number;
}

/** One socket of someone else in the same project (two tabs of one person are two peers). ADR-038. */
export interface CanvasPeer {
  id: string;
  /** The person (two tabs of one person share it); following is keyed by it, not by `id`. */
  user: string;
  name: string;
  /** Photo URL; the initials are the fallback. */
  image: string | null;
  /** 0..7 -> `var(--presence-<n+1>)` (DESIGN.md §6f; defined by the host, also in tokens.css). */
  color: number;
  /** Present on an agent (ADR-052); people have none. */
  agent?: CanvasAgent | null;
  /** Flow coordinates. */
  cursor: { x: number; y: number } | null;
  /** Canvas node ids. */
  selection: string[];
  viewport: { x: number; y: number; zoom: number } | null;
  /** A node this person is dragging right now (absolute flow coordinates, plus where it came from). */
  moving?: {
    id: string;
    x: number;
    y: number;
    fromX: number;
    fromY: number;
    label?: string;
  } | null;
}

/** A partial update of what the local person shows to others: keys present replace, absent keep. */
export interface LocalPresence {
  /** Order of the part under the middle of the view, for «Lienzo · Parte 1» in the host's list. */
  part?: number | null;
  cursor?: { x: number; y: number } | null;
  selection?: string[];
  viewport?: { x: number; y: number; zoom: number } | null;
  moving?: {
    id: string;
    x: number;
    y: number;
    fromX: number;
    fromY: number;
    label?: string;
  } | null;
}
