// SPDX-License-Identifier: AGPL-3.0-or-later
import "./styles.css";

export { AnchoredWindow, placeWindow, WINDOW_WIDTH, type WindowPlacement } from "./AnchoredWindow";
export { AskBar, type AskBarProps, type AskFailure, askFailureOf } from "./AskBar";
export {
  ACTIVITY_LOG_MAX,
  type ActionEntry,
  AGENT_IDLE_MS,
  type AgentPeer,
  agentPeers,
  centroid,
  isAgentIdle,
  isAgentPeer,
  pushAction,
} from "./agents";
export type { AgentWrite } from "./agentWrite";
export type { CanvasApi, CanvasEvent } from "./api";
export { BatchBar, type BatchBarProps } from "./BatchBar";
export { type BoardOverview, boardOverview, isBoardProposal } from "./board";
export {
  type CommentPin,
  CommentPins,
  groupPins,
  NODE_ANCHOR_TYPES,
  type NodeAnchorType,
  type PinAnchor,
  type PinDraft,
  type PinItem,
  pinPoint,
  type RefBox,
  rowKey,
  type ShotBox,
} from "./CommentPins";
export { CanvasUiContext, type CanvasUiContextValue, COMPACT_ZOOM, useCanvasUi } from "./context";
export { FromSentence, type FromSentenceProps } from "./FromSentence";
export { fitViewport, freeRect, type Insets, normalizeInsets } from "./freeArea";
export {
  applyOp,
  arrangeEntry,
  createHistory,
  type EdgeSpec,
  groupKeyOf,
  HISTORY_LIMIT,
  type History,
  type HistoryAction,
  type HistoryEntry,
  type HistoryOp,
  type NodeSpec,
  tagEntry,
} from "./history";
export {
  catalogues,
  defaultMessages,
  en,
  es,
  flattenKeys,
  format,
  type Locale,
  type Messages,
} from "./i18n";
export { createMoveBatcher, type Move, type MoveBatcher } from "./moveBatcher";
export * from "./nodes";
export { FollowBanner, followKeyOf, initials, presenceColor, uniquePeers } from "./Presence";
export {
  type CanvasHandle,
  ProjectCanvas,
  type ProjectCanvasProps,
  REFERENCE_DRAG_MIME,
} from "./ProjectCanvas";
export { ProposalPanel, type ProposalPanelProps } from "./ProposalPanel";
export { REALITY_COLOR, RealityBadge } from "./RealityBadge";
export type { InkColor, SketchChange, SketchContent, SketchStyle, Stroke } from "./sketch/model";
export * from "./types";
