// SPDX-License-Identifier: AGPL-3.0-or-later
import { createContext, useContext } from "react";
import type { AgentWrite } from "./agentWrite";
import { defaultMessages, type Locale, type Messages } from "./i18n";
import type { SketchContent } from "./sketch/model";

export type Tool = "select" | "hand" | "connect";

export interface CanvasUiContextValue {
  locale: Locale;
  messages: Messages;
  /** Semantic zoom: true below the compact threshold (zoom < 0.45). */
  compact: boolean;
  tool: Tool;
  getAssetUrl: (assetId: string, w?: number) => string;
  onConvertNoteToShot?: (nodeId: string, text: string) => void;
  onOpenShot?: (code: string) => void;
  /** Edge hover, so the canvas can highlight both endpoints. */
  onEdgeHover?: (edgeId: string | null) => void;
  /** Removes an edge only (never its nodes). */
  onRemoveEdge?: (edgeId: string) => void;
  /** The sketch node being drawn on (one at a time), or null. */
  editingSketch?: string | null;
  onEditSketch?: (nodeId: string | null) => void;
  /**
   * Saves a drawing (what changed since `base`) and gives back the drawing as stored now.
   * Absent: sketches are shown, never edited.
   */
  onSaveSketch?: (
    nodeId: string,
    content: SketchContent,
    base: SketchContent,
  ) => Promise<SketchContent>;
  /** The latest data events agents caused (ADR-052), for the typing reveal of card text. */
  agentWrites?: readonly AgentWrite[];
  /** False without `onSaveSketch` (the host cannot save a drawing). */
  canDrawSketch?: boolean;
  /** How many cards each group frame of «Arrange by kind / by tags» holds, by its key. */
  groupCounts?: ReadonlyMap<string, number>;
}

export const COMPACT_ZOOM = 0.45;

export const CanvasUiContext = createContext<CanvasUiContextValue>({
  locale: "en",
  messages: defaultMessages("en"),
  compact: false,
  tool: "select",
  getAssetUrl: (id) => id,
});

export function useCanvasUi(): CanvasUiContextValue {
  return useContext(CanvasUiContext);
}
