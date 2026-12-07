// SPDX-License-Identifier: AGPL-3.0-or-later

import { useViewport } from "@xyflow/react";
import {
  ExternalLink,
  File as FileIcon,
  FileText,
  MapPin,
  Mic,
  Pin,
  ShieldCheck,
} from "lucide-react";
import { useAgentTyping } from "../agentWrite";
import { useCanvasUi } from "../context";
import { FrameImage } from "../FrameImage";
import { asRecord, asText, str } from "../format";
import { groupKeyOf } from "../history";
import type { Messages } from "../i18n";
import { RealityBadge } from "../RealityBadge";
import type {
  CanvasNode,
  InfoContent,
  LocationContent,
  NodeContent,
  PartData,
  Reality,
  VoiceBlockData,
} from "../types";
import { WrittenBy } from "../WrittenBy";
import { NoteMarkdown } from "./noteMarkdown";
import { Handles, MonoLabel, NodeShell, type RjNodeProps } from "./shell";

/** Part group: dashed frame (6/4) with the part label. Shots sit on top of it. */
/** The title of a group frame of «Arrange by kind / by tags»: its tag, «Untagged» or the kind. */
export function groupLabel(key: string, messages: Messages): string {
  if (key.startsWith("tag:")) return key.slice(4);
  if (key.startsWith("kind:")) {
    const kind = key.slice(5) as keyof Messages["group"]["kinds"];
    return messages.group.kinds[kind] ?? kind;
  }
  return messages.group.untagged;
}

export function PartGroupView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { messages, compact, groupCounts } = useCanvasUi();
  // On the overview the label is scaled up so it stays about 13px on screen (QA 2026-11-23).
  const { zoom } = useViewport();
  const part = node.data as PartData | null;
  const key = groupKeyOf(node);
  const label = key
    ? `${groupLabel(key, messages)} · ${groupCounts?.get(key) ?? 0}`
    : part
      ? `${part.order} · ${part.name}${part.subtitle ? ` · ${part.subtitle}` : ""}`
      : asText(node.content) || messages.node.part;
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      dashed
      testId={key ? "group-frame" : "part-group"}
      className="h-full w-full !bg-transparent"
    >
      {compact ? (
        // Above the frame, on one line and as wide as the column plus its gap: the 64px head inside
        // is too short for a legible title at this zoom. Scaled so it stays ~12px on screen.
        <span
          data-testid="part-label-overview"
          style={{
            fontSize: `${12 / Math.max(zoom, 0.1)}px`,
            maxWidth: "calc(100% + 60px)",
            bottom: "100%",
          }}
          className="pointer-events-none absolute left-0 mb-1 truncate font-[family-name:var(--font-display)] leading-tight font-semibold whitespace-nowrap text-[var(--fg)]"
        >
          {label}
        </span>
      ) : (
        <MonoLabel className="absolute top-2 left-3">{label}</MonoLabel>
      )}
    </NodeShell>
  );
}
export function PartGroupNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <PartGroupView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}

export function VoiceBlockView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { messages } = useCanvasUi();
  const voice = node.data as VoiceBlockData | null;
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId="voice-block"
      className="w-full p-3"
    >
      <div className="mb-1.5 flex items-center gap-1.5 text-[var(--info)]">
        <Mic aria-hidden="true" size={12} />
        <span className="font-[family-name:var(--font-mono)] text-[10px] tracking-[1.5px]">
          {voice?.code ?? messages.node.voice}
        </span>
      </div>
      <p className="line-clamp-8 font-[family-name:var(--font-display)] text-[13px] leading-snug">
        {voice?.text ?? asText(node.content)}
      </p>
      {voice?.author && <MonoLabel className="mt-2 block">{voice.author}</MonoLabel>}
    </NodeShell>
  );
}
export function VoiceBlockNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <VoiceBlockView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}

export function LocationView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { messages, getAssetUrl } = useCanvasUi();
  const c = asRecord(node.content) as Partial<LocationContent>;
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId="location-node"
      className="w-full overflow-hidden"
    >
      {c.map_asset ? (
        <img
          src={getAssetUrl(c.map_asset, 320)}
          alt=""
          draggable={false}
          className="h-20 w-full object-cover"
        />
      ) : (
        <div className="flex h-20 items-center justify-center bg-[var(--surface-2)] text-[var(--fg-muted)]">
          <MapPin aria-hidden="true" size={18} />
        </div>
      )}
      <div className="space-y-2 p-3">
        <div className="line-clamp-2 text-[13px] font-medium">
          {c.name ?? messages.node.location}
        </div>
        <div className="flex items-center justify-between gap-2">
          {c.reality && <RealityBadge reality={c.reality as Reality} />}
          {c.sun && (
            <span className="font-[family-name:var(--font-mono)] text-[10px] text-[var(--fg-muted)]">
              {c.sun}
            </span>
          )}
        </div>
      </div>
    </NodeShell>
  );
}
export function LocationNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <LocationView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}

/** Document and permit nodes: a title and a short excerpt/status, never the full row. */
export function InfoView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { messages } = useCanvasUi();
  const c = asRecord(node.content) as Partial<InfoContent>;
  const isPermit = node.kind === "permit";
  const Icon = isPermit ? ShieldCheck : FileText;
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId={`${node.kind}-node`}
      className="w-full p-3"
    >
      <div className="mb-1.5 flex items-center gap-1.5 text-[var(--fg-muted)]">
        <Icon aria-hidden="true" size={12} />
        <MonoLabel>{isPermit ? messages.node.permit : messages.node.document}</MonoLabel>
      </div>
      <div className="line-clamp-2 text-[13px] font-medium">{c.title ?? asText(node.content)}</div>
      {c.status && <MonoLabel className="mt-1 block">{c.status}</MonoLabel>}
      {c.excerpt && (
        <p className="mt-1.5 line-clamp-3 text-[12px] leading-snug text-[var(--fg-muted)]">
          {c.excerpt}
        </p>
      )}
    </NodeShell>
  );
}
export function InfoNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <InfoView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}

/** What a note's content holds: the text (a Markdown subset), the pin, the tags and whether it has
 * photos. The canvas hands over a plain string when there is only text. */
export function noteParts(content: NodeContent): {
  text: string;
  pinned: boolean;
  tags: string[];
  hasPhoto: boolean;
} {
  const rec = asRecord(content);
  const tags = Array.isArray(rec.tags)
    ? rec.tags.filter((t): t is string => typeof t === "string" && t !== "")
    : [];
  const assets = Array.isArray(rec.assets) ? rec.assets.length : 0;
  return {
    text: asText(content) || str(rec.text) || "",
    pinned: rec.pinned === true,
    tags,
    hasPhoto: assets > 0 || Boolean(str(rec.asset)),
  };
}

/** Free note (surface-2) with the accent «Convert to shot» action. */
export function NoteView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { messages, onConvertNoteToShot } = useCanvasUi();
  const { text, pinned, tags, hasPhoto } = noteParts(node.content);
  const typed = useAgentTyping(text, node);
  // a note the mobile app made with only a photo (ADR-049) has no text to show
  const placeholder = hasPhoto ? messages.node.photoNote : messages.node.empty;
  return (
    <div
      data-testid="note-node"
      data-ghost={node.proposal ? "true" : undefined}
      className={`relative w-full rounded-[var(--radius)] border p-3 ${
        node.proposal
          ? "border-dashed border-[var(--accent)] bg-[color-mix(in_srgb,var(--accent-soft)_55%,transparent)]"
          : selected
            ? "border-[var(--accent)] bg-[var(--surface-2)] ring-1 ring-[var(--accent)]"
            : "border-[var(--border)] bg-[var(--surface-2)]"
      }`}
    >
      {node.proposal && (
        <span className="absolute -top-2.5 left-2 rounded-[var(--radius-sm)] bg-[var(--accent)] px-1.5 py-0.5 font-[family-name:var(--font-mono)] text-[9px] leading-none tracking-[1.5px] text-[var(--bg)]">
          {messages.node.proposal}
        </span>
      )}
      {pinned && (
        <Pin
          aria-label={messages.node.pinned}
          data-testid="note-pin"
          size={12}
          className="absolute top-2 right-2 text-[var(--accent)]"
        />
      )}
      {text ? (
        <div
          data-testid="note-body"
          className={`max-h-[12lh] overflow-hidden text-[12px] leading-snug ${pinned ? "pr-4" : ""}`}
        >
          <NoteMarkdown text={typed.shown} labels={{ image: messages.node.imageChip }} />
        </div>
      ) : (
        <p className="text-[12px] leading-snug">{placeholder}</p>
      )}
      {tags.length > 0 && (
        <ul data-testid="note-tags" className="mt-2 flex flex-wrap gap-1">
          {tags.map((tag) => (
            <li
              key={tag}
              className="rounded-full border border-[var(--border)] px-1.5 py-px text-[10px] leading-snug text-[var(--fg-muted)]"
            >
              {tag}
            </li>
          ))}
        </ul>
      )}
      <WrittenBy by={typed.by} />
      {onConvertNoteToShot && !node.proposal && (
        <button
          type="button"
          onClick={() => onConvertNoteToShot(node.id, text)}
          className="nodrag mt-2 text-[11px] font-medium text-[var(--accent)] underline-offset-2 hover:underline"
        >
          {messages.node.convertToShot}
        </button>
      )}
    </div>
  );
}
export function NoteNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <NoteView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}

export function ImageView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { getAssetUrl, messages } = useCanvasUi();
  const c = node.content;
  const src = typeof c === "string" ? c : str(asRecord(c).asset);
  const caption = str(asRecord(c).caption);
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId="image-node"
      className="flex h-full w-full flex-col overflow-hidden"
    >
      <div className="min-h-0 w-full flex-1">
        <FrameImage
          src={src ? getAssetUrl(src, 640) : null}
          alt={caption ?? ""}
          label={messages.node.noImage}
          draggable={false}
        />
      </div>
      {caption && (
        <p
          title={caption}
          className="mx-2 my-1.5 line-clamp-2 shrink-0 text-[11px] text-[var(--fg-muted)]"
        >
          {caption}
        </p>
      )}
    </NodeShell>
  );
}
export function ImageNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <ImageView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}

export function FileView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const c = asRecord(node.content);
  const name = str(c.name) ?? asText(node.content);
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId="file-node"
      className="flex w-full items-center gap-2 p-3"
    >
      <FileIcon aria-hidden="true" size={18} className="shrink-0 text-[var(--fg-muted)]" />
      <div className="min-w-0">
        <div className="truncate text-[12px] font-medium">{name}</div>
        {str(c.mime) && <MonoLabel>{str(c.mime)}</MonoLabel>}
      </div>
    </NodeShell>
  );
}
export function FileNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <FileView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}

export function LinkView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { messages } = useCanvasUi();
  const c = asRecord(node.content);
  const url = str(c.url) ?? asText(node.content);
  const safe = /^https?:\/\//i.test(url) ? url : undefined;
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId="link-node"
      className="w-full p-3"
    >
      <div className="line-clamp-2 text-[12px] font-medium">{str(c.title) ?? url}</div>
      {safe && (
        <a
          href={safe}
          target="_blank"
          rel="noreferrer noopener"
          className="nodrag mt-1 inline-flex items-center gap-1 text-[11px] text-[var(--accent)]"
        >
          <ExternalLink aria-hidden="true" size={11} />
          {messages.node.openLink}
        </a>
      )}
    </NodeShell>
  );
}
export function LinkNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <LinkView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}

export function HeadingView({ node }: { node: CanvasNode }) {
  return (
    <div
      data-testid="heading-node"
      className="font-[family-name:var(--font-display)] text-[40px] font-semibold leading-none tracking-tight text-[var(--fg-muted)] opacity-60"
    >
      {asText(node.content)}
    </div>
  );
}
export function HeadingNode({ data }: RjNodeProps) {
  return <HeadingView node={data.node} />;
}

export function UnknownNode({ data }: RjNodeProps) {
  const { messages } = useCanvasUi();
  return (
    <NodeShell proposal={data.node.proposal} className="w-full p-3">
      <MonoLabel>{messages.node.unknownKind}</MonoLabel>
    </NodeShell>
  );
}
