// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";
import { CanvasUiContext, type CanvasUiContextValue } from "../src/context";
import { defaultMessages, type Locale } from "../src/i18n";
import type { CanvasNode, ShotData } from "../src/types";

export function Ctx({
  children,
  locale = "en",
  compact = false,
  agentWrites,
}: {
  children: ReactNode;
  locale?: Locale;
  compact?: boolean;
  agentWrites?: CanvasUiContextValue["agentWrites"];
}) {
  const value: CanvasUiContextValue = {
    locale,
    messages: defaultMessages(locale),
    compact,
    tool: "select",
    getAssetUrl: (id) => `/assets/${id}`,
    agentWrites,
  };
  return <CanvasUiContext.Provider value={value}>{children}</CanvasUiContext.Provider>;
}

export function shotNode(over: Partial<CanvasNode> = {}, data: Partial<ShotData> = {}): CanvasNode {
  return {
    id: "n1",
    kind: "shot",
    x: 0,
    y: 0,
    width: 220,
    height: 190,
    content: null,
    origin: "manual",
    proposal: null,
    data: {
      code: "1.1",
      what: "A boat leaves the quiet harbour",
      reality: "safe",
      start_s: 0,
      end_s: 12,
      frame_asset: null,
      essential: false,
      ...data,
    },
    ...over,
  };
}
