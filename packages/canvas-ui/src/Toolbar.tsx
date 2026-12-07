// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  Cable,
  ChevronDown,
  Hand,
  Map as MapIcon,
  Maximize,
  MessageSquarePlus,
  MousePointer2,
  Pencil,
  Plus,
  Redo2,
  StickyNote,
  Undo2,
} from "lucide-react";
import { DropdownMenu } from "radix-ui";
import type { ReactNode } from "react";
import type { Tool } from "./context";
import type { HistoryEntry } from "./history";
import { format, type Messages } from "./i18n";
import type { LayoutMode } from "./types";

export interface ToolbarProps {
  messages: Messages;
  tool: Tool;
  zoom: number;
  parts: { id: string; label: string }[];
  minimap: boolean;
  onTool: (tool: Tool) => void;
  onAddNote: () => void;
  /** Draws a new sketch node; absent where drawing is not offered (no save in the host). */
  onAddSketch?: () => void;
  /** A sketch is being drawn on. */
  sketching?: boolean;
  onNewShot?: () => void;
  onFit: () => void;
  onJump: (nodeId: string) => void;
  onLayout: (mode: LayoutMode) => void;
  /** «Arrange selection» needs at least one node selected. */
  canArrangeSelection: boolean;
  /** The last «Arrange» failed (the board did not change). */
  layoutError?: boolean;
  /** The step ⌘Z would take back, and the one ⇧⌘Z would put again (none: the button is off). */
  undoStep?: HistoryEntry;
  redoStep?: HistoryEntry;
  /** An undo or redo is being stored. */
  historyBusy?: boolean;
  /** The last undo or redo could not be stored (the stacks did not move). */
  historyError?: "undo" | "redo" | null;
  onUndo: () => void;
  onRedo: () => void;
  onToggleMinimap: () => void;
  /** The comment tool (key C); absent when the host has no comments. */
  commentMode?: boolean;
  onToggleComment?: () => void;
  /** Other people in the project (ADR-038). */
}

function Btn({
  label,
  title,
  active,
  disabled,
  onClick,
  children,
}: {
  label: string;
  /** Tooltip, when it says more than the name (the step and its shortcut). */
  title?: string;
  active?: boolean;
  disabled?: boolean;
  onClick?: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={title ?? label}
      aria-pressed={active}
      disabled={disabled}
      onClick={onClick}
      className={`flex size-8 items-center justify-center rounded-[var(--radius-sm)] disabled:opacity-40 ${
        active
          ? "bg-[var(--surface-2)] text-[var(--accent)]"
          : "text-[var(--fg-muted)] hover:text-[var(--fg)]"
      }`}
    >
      <span aria-hidden="true">{children}</span>
    </button>
  );
}

interface MenuItem {
  value: string;
  label: string;
  disabled?: boolean;
}

/** An action menu in the toolbar (pick → act; the trigger keeps its label). Platform look, no OS popup. */
function ToolbarMenu({
  label,
  placeholder,
  items,
  onPick,
  className = "",
}: {
  label: string;
  placeholder: string;
  items: MenuItem[];
  onPick: (value: string) => void;
  className?: string;
}) {
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger
        aria-label={label}
        className={`flex h-8 items-center gap-1 rounded-[var(--radius-sm)] bg-[var(--surface)] px-1.5 text-[0.75rem] text-[var(--fg-muted)] outline-none hover:text-[var(--fg)] focus-visible:ring-2 focus-visible:ring-[var(--accent)] data-[state=open]:bg-[var(--surface-2)] data-[state=open]:text-[var(--fg)] ${className}`}
      >
        <span className="truncate">{placeholder}</span>
        <ChevronDown size={14} aria-hidden="true" className="shrink-0" />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="start"
          sideOffset={6}
          collisionPadding={8}
          className="z-[60] max-h-[min(20rem,var(--radix-dropdown-menu-content-available-height))] min-w-40 max-w-[calc(100vw-1rem)] overflow-y-auto rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--surface)] p-1 font-[family-name:var(--font-text)] text-[0.8125rem] text-[var(--fg)] shadow-[0_10px_30px_rgba(0,0,0,0.4)]"
        >
          {items.map((item) => (
            <DropdownMenu.Item
              key={item.value}
              disabled={item.disabled}
              onSelect={() => onPick(item.value)}
              className="flex min-h-9 cursor-pointer items-center rounded-[var(--radius-sm)] px-2.5 outline-none select-none data-[disabled]:pointer-events-none data-[disabled]:opacity-40 data-[highlighted]:bg-[var(--surface-2)]"
            >
              {item.label}
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

export function Toolbar(p: ToolbarProps) {
  const m = p.messages.toolbar;
  return (
    <div
      role="toolbar"
      aria-label={m.label}
      className="pointer-events-auto flex max-w-full flex-wrap items-center gap-0.5 rounded-[var(--radius)] border border-[var(--border)] bg-[var(--surface)] p-1 shadow-[0_10px_30px_rgba(0,0,0,0.4)]"
    >
      <Btn label={m.select} active={p.tool === "select"} onClick={() => p.onTool("select")}>
        <MousePointer2 size={16} />
      </Btn>
      <Btn label={m.hand} active={p.tool === "hand"} onClick={() => p.onTool("hand")}>
        <Hand size={16} />
      </Btn>
      <Btn label={m.note} onClick={p.onAddNote}>
        <StickyNote size={16} />
      </Btn>
      {p.onAddSketch ? (
        <Btn label={m.sketch} active={p.sketching} onClick={p.onAddSketch}>
          <Pencil size={16} />
        </Btn>
      ) : null}
      <Btn label={m.newShot} disabled={!p.onNewShot} onClick={p.onNewShot}>
        <Plus size={16} />
      </Btn>
      {p.onToggleComment ? (
        <Btn label={m.comment} active={p.commentMode} onClick={p.onToggleComment}>
          <MessageSquarePlus size={16} />
        </Btn>
      ) : null}
      <Btn label={m.connect} active={p.tool === "connect"} onClick={() => p.onTool("connect")}>
        <Cable size={16} />
      </Btn>
      <span className="mx-1 h-5 w-px bg-[var(--border)]" />
      <span
        title={m.zoom}
        data-testid="zoom-level"
        className="w-12 text-center font-[family-name:var(--font-mono)] text-[0.6875rem] tabular-nums text-[var(--fg-muted)]"
      >
        {Math.round(p.zoom * 100)} %
      </span>
      <Btn label={m.fit} onClick={p.onFit}>
        <Maximize size={16} />
      </Btn>
      <Btn label={m.minimap} active={p.minimap} onClick={p.onToggleMinimap}>
        <MapIcon size={16} />
      </Btn>
      <span className="mx-1 h-5 w-px bg-[var(--border)]" />
      <ToolbarMenu
        label={m.jumpToPart}
        placeholder={m.jumpPlaceholder}
        className="max-w-[8.75rem]"
        items={p.parts.map((part) => ({ value: part.id, label: part.label }))}
        onPick={p.onJump}
      />
      <ToolbarMenu
        label={m.layout}
        placeholder={m.layout}
        items={[
          { value: "parts", label: m.layoutParts },
          { value: "sites", label: m.layoutSites },
          { value: "time", label: m.layoutTime },
          { value: "grid", label: m.layoutGrid },
          { value: "selection", label: m.layoutSelection, disabled: !p.canArrangeSelection },
        ]}
        onPick={(value) => p.onLayout(value as LayoutMode)}
      />
      {p.layoutError && (
        <span role="alert" className="px-1.5 text-[0.75rem] text-[var(--warn)]">
          {m.layoutFailed}
        </span>
      )}
      <span className="mx-1 h-5 w-px bg-[var(--border)]" />
      <Btn
        label={m.undo}
        title={historyTitle(p.messages, "undo", p.undoStep)}
        disabled={!p.undoStep || p.historyBusy}
        onClick={p.onUndo}
      >
        <Undo2 size={16} />
      </Btn>
      <Btn
        label={m.redo}
        title={historyTitle(p.messages, "redo", p.redoStep)}
        disabled={!p.redoStep || p.historyBusy}
        onClick={p.onRedo}
      >
        <Redo2 size={16} />
      </Btn>
      {p.historyError && (
        <span role="alert" className="px-1.5 text-[0.75rem] text-[var(--warn)]">
          {p.historyError === "undo" ? m.undoFailed : m.redoFailed}
        </span>
      )}
    </div>
  );
}

/** Apple keyboards say ⌘ and ⇧; the rest, Ctrl. */
export function isApplePlatform(): boolean {
  if (typeof navigator === "undefined") return false;
  const nav = navigator as Navigator & { userAgentData?: { platform?: string } };
  return /mac|iphone|ipad/i.test(nav.userAgentData?.platform ?? nav.platform ?? nav.userAgent);
}

/** «Deshacer: mover 3 nodos (⌘Z)», or the bare name and shortcut when there is nothing to do. */
export function historyTitle(
  messages: Messages,
  dir: "undo" | "redo",
  entry: HistoryEntry | undefined,
  apple = isApplePlatform(),
): string {
  const m = messages.toolbar;
  const keys = dir === "undo" ? (apple ? "⌘Z" : "Ctrl+Z") : apple ? "⇧⌘Z" : "Ctrl+Y";
  if (!entry) return `${dir === "undo" ? m.undo : m.redo} (${keys})`;
  const h = messages.history;
  const what = format(entry.count === 1 ? h[entry.action].one : h[entry.action].many, {
    n: entry.count,
  });
  return `${format(dir === "undo" ? m.undoWhat : m.redoWhat, { what })} (${keys})`;
}
