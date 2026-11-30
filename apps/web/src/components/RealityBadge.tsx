// SPDX-License-Identifier: AGPL-3.0-or-later
// Reality badge: icon + label + colour, never colour alone (DESIGN.md §6).
import { CircleAlert, CircleCheck, KeyRound, Repeat } from 'lucide-react';
import { REALITY_STYLE } from '../lib/reality.ts';
import type { RealityStatus } from '../lib/types.ts';
import { cn } from '../lib/utils.ts';

const ICONS = {
  'circle-check': CircleCheck,
  'key-round': KeyRound,
  'circle-alert': CircleAlert,
  repeat: Repeat,
} as const;

export function RealityBadge({
  status,
  label,
  className,
}: {
  status: RealityStatus;
  /** Translated label; the caller owns the catalogue. */
  label: string;
  className?: string;
}) {
  const style = REALITY_STYLE[status];
  const Icon = ICONS[style.icon];
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 font-mono text-[0.6875rem] uppercase tracking-[1.5px]',
        style.tone,
        className,
      )}
    >
      <Icon className="size-3.5" aria-hidden="true" />
      {label}
    </span>
  );
}
