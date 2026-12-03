// SPDX-License-Identifier: AGPL-3.0-or-later
import { useAgentTyping } from "../agentWrite";
import { useCanvasUi } from "../context";
import { FrameImage } from "../FrameImage";
import { formatRange, photoLine } from "../format";
import { REALITY_COLOR, RealityBadge } from "../RealityBadge";
import type { CanvasNode, ShotData } from "../types";
import { WrittenBy } from "../WrittenBy";
import { Handles, NodeShell, type RjNodeProps } from "./shell";

export function ShotCardView({ node, selected }: { node: CanvasNode; selected?: boolean }) {
  const { compact, getAssetUrl, messages, onOpenShot } = useCanvasUi();
  const shot = node.data as ShotData;
  const color = REALITY_COLOR[shot.reality];
  const what = useAgentTyping(shot.what, node);

  if (compact) {
    // Semantic zoom: code + reality colour stripe only.
    return (
      <NodeShell
        proposal={node.proposal}
        selected={selected}
        testId="shot-compact"
        className="flex h-[96px] w-full items-center overflow-hidden"
      >
        <span
          data-testid="reality-stripe"
          data-reality={shot.reality}
          className="h-full w-3 shrink-0"
          style={{ background: color }}
        />
        <span className="px-3 font-[family-name:var(--font-display)] text-[34px] font-semibold leading-none">
          {shot.code}
        </span>
      </NodeShell>
    );
  }

  const time = formatRange(shot.start_s, shot.end_s);
  const photo = photoLine(shot, messages.photo);
  return (
    <NodeShell
      proposal={node.proposal}
      selected={selected}
      testId="shot-card"
      className="flex h-full w-full flex-col overflow-hidden"
    >
      <div className="relative aspect-video shrink-0 w-full">
        <FrameImage
          src={shot.frame_asset ? getAssetUrl(shot.frame_asset, 640) : null}
          label={messages.node.noFrame}
          code={shot.code}
          draggable={false}
        />
        <button
          type="button"
          onClick={() => onOpenShot?.(shot.code)}
          className="absolute top-2 left-2 rounded-[var(--radius-sm)] bg-[#0A0A0ACC] px-1.5 py-0.5 font-[family-name:var(--font-mono)] text-[11px] text-[#FAFAFA]"
        >
          {shot.code}
        </button>
      </div>
      <p title={shot.what} className="line-clamp-2 shrink-0 px-3 pt-2 text-[12px] leading-snug">
        {what.shown}
      </p>
      <WrittenBy by={what.by} />
      <div className="mt-auto flex shrink-0 items-center justify-between gap-2 px-3 pt-2 pb-3">
        <RealityBadge reality={shot.reality} />
        {time && (
          <span className="font-[family-name:var(--font-mono)] text-[10px] tabular-nums text-[var(--fg-muted)]">
            {time}
          </span>
        )}
        {photo && (
          // a photo shot has no screen time: its own fields take that slot, on one line
          <span
            data-testid="photo-line"
            title={photo}
            className="min-w-0 truncate font-[family-name:var(--font-mono)] text-[10px] text-[var(--fg-muted)]"
          >
            {photo}
          </span>
        )}
      </div>
    </NodeShell>
  );
}

export function ShotNode({ data, selected }: RjNodeProps) {
  return (
    <>
      <ShotCardView node={data.node} selected={selected} />
      <Handles />
    </>
  );
}
