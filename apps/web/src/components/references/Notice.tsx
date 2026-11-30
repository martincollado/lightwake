// SPDX-License-Identifier: AGPL-3.0-or-later
// E91e · A bordered notice: icon, title, body and an optional action. The state is always the icon
// and the words, never the border colour alone.
import type { LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';
import { cn } from '../../lib/utils.ts';

export type NoticeTone = 'info' | 'warn' | 'error' | 'neutral';

const TONES: Record<NoticeTone, { box: string; icon: string }> = {
  info: { box: 'border-info', icon: 'text-info' },
  warn: { box: 'border-warn', icon: 'text-warn' },
  error: { box: 'border-destructive', icon: 'text-destructive' },
  neutral: { box: 'border-border', icon: 'text-fg-muted' },
};

export function Notice({
  tone,
  icon: Icon,
  title,
  children,
  action,
  className,
}: {
  tone: NoticeTone;
  icon: LucideIcon;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  const style = TONES[tone];
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={cn('bg-surface rounded-[var(--radius)] border p-4', style.box, className)}
    >
      <div className="flex items-start gap-2.5">
        <Icon className={cn('mt-0.5 size-4 shrink-0', style.icon)} aria-hidden="true" />
        <div className="min-w-0">
          <p className="text-sm font-medium">{title}</p>
          {children ? <p className="text-fg-muted mt-1.5 text-sm">{children}</p> : null}
          {action ? <div className="mt-3">{action}</div> : null}
        </div>
      </div>
    </div>
  );
}
