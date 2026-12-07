// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  Group,
  Image as ImageIcon,
  Map as MapIcon,
  ShieldCheck,
  Smartphone,
  Sun,
  Tag,
  Trash2,
} from "lucide-react";
import type { ReactNode } from "react";
import { format, type Messages } from "./i18n";

export interface BatchBarProps {
  messages: Messages;
  shotCount: number;
  onMap?: () => void;
  onOrderBySun?: () => void;
  onGroup: () => void;
  /** «Etiquetar» (T); absent when the host cannot save tags. */
  onTag?: () => void;
  onCheckReality: () => void;
  onGenerateFrames?: () => void;
  onGuideWithThese?: () => void;
  onRemove: () => void;
}

function Action({
  icon,
  label,
  onClick,
  primary,
  danger,
}: {
  icon: ReactNode;
  label: string;
  onClick?: () => void;
  primary?: boolean;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      disabled={!onClick}
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[0.75rem] disabled:opacity-40 ${
        primary
          ? "border border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
          : danger
            ? "text-[var(--destructive)]"
            : "text-[var(--fg)] hover:bg-[var(--surface-2)]"
      }`}
    >
      <span aria-hidden="true">{icon}</span>
      {label}
    </button>
  );
}

/**
 * Actions for a selection of shots. Generating frames is paid: this bar only asks the
 * host (`onGenerateFrames`), whose cost-confirmation dialog does the approving.
 */
export function BatchBar(p: BatchBarProps) {
  const m = p.messages;
  return (
    <div
      role="toolbar"
      aria-label={m.batch.label}
      data-testid="batch-bar"
      className="pointer-events-auto flex flex-col items-center gap-1.5"
    >
      <div className="flex items-center gap-1 rounded-[var(--radius)] border border-[var(--control-border)] bg-[var(--surface)] px-2 py-1.5">
        <span className="px-2 font-[family-name:var(--font-mono)] text-[0.625rem] tracking-[1.5px] text-[var(--accent)]">
          {format(m.batch.selected, { n: p.shotCount })}
        </span>
        <Action icon={<MapIcon size={14} />} label={m.batch.map} onClick={p.onMap} />
        <Action icon={<Sun size={14} />} label={m.batch.orderBySun} onClick={p.onOrderBySun} />
        <Action icon={<Group size={14} />} label={m.batch.group} onClick={p.onGroup} />
        {p.onTag && <Action icon={<Tag size={14} />} label={m.tags.action} onClick={p.onTag} />}
        <Action
          icon={<ShieldCheck size={14} />}
          label={m.batch.checkReality}
          onClick={p.onCheckReality}
        />
        <Action
          primary
          icon={<ImageIcon size={14} />}
          label={format(m.batch.generateFrames, { n: p.shotCount })}
          onClick={p.onGenerateFrames}
        />
        <Action
          icon={<Smartphone size={14} />}
          label={m.batch.guideWithThese}
          onClick={p.onGuideWithThese}
        />
        <Action danger icon={<Trash2 size={14} />} label={m.batch.remove} onClick={p.onRemove} />
      </div>
      <p className="text-[0.6875rem] text-[var(--fg-muted)]">{m.batch.removeNote}</p>
    </div>
  );
}
