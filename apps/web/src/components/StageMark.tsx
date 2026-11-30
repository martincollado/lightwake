// SPDX-License-Identifier: AGPL-3.0-or-later
// Stage status mark: icon + (hidden) label, never colour alone (DESIGN.md §6).
import { Check, Circle, CircleDot } from 'lucide-react';
import type { StageStatus } from '../lib/chain.ts';
import { cn } from '../lib/utils.ts';

const MARKS = {
  done: { Icon: Check, tone: 'text-ok' },
  in_progress: { Icon: CircleDot, tone: 'text-accent' },
  not_started: { Icon: Circle, tone: 'text-fg-muted' },
} as const;

export function StageMark({
  status,
  label,
  className,
}: {
  status: StageStatus;
  /** Translated status label, read by screen readers. */
  label: string;
  className?: string;
}) {
  const { Icon, tone } = MARKS[status];
  return (
    <span className={cn('inline-flex shrink-0', tone, className)}>
      <Icon className="size-[1.125rem]" aria-hidden="true" />
      <span className="sr-only">{label}</span>
    </span>
  );
}
