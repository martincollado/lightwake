// SPDX-License-Identifier: AGPL-3.0-or-later
// The card every Ajustes block sits in (E90): surface, border, 10 px radius, a title row.
import type { ReactNode } from 'react';
import { cn } from '../../lib/utils.ts';

export function Panel({
  title,
  aside,
  children,
  className,
  tone = 'default',
  as: Tag = 'section',
}: {
  title?: ReactNode;
  /** Right of the title (a count, a badge, a link). */
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
  tone?: 'default' | 'accent' | 'danger' | 'warn' | 'info';
  as?: 'section' | 'div';
}) {
  const border = {
    default: 'border-border',
    accent: 'border-accent',
    danger: 'border-destructive',
    warn: 'border-warn',
    info: 'border-info',
  }[tone];
  return (
    <Tag className={cn('bg-surface rounded-[var(--radius)] border p-5', border, className)}>
      {title || aside ? (
        <div className="mb-3 flex items-start justify-between gap-3">
          {title ? <h3 className="font-display text-base font-medium">{title}</h3> : <span />}
          {aside}
        </div>
      ) : null}
      {children}
    </Tag>
  );
}

/** A side card with a title and plain paragraphs (how a section is used). */
export function InfoCard({ title, paragraphs }: { title: string; paragraphs: string[] }) {
  return (
    <Panel title={title}>
      <div className="text-fg-muted flex flex-col gap-3 text-[0.8125rem] leading-snug">
        {paragraphs.map((text) => (
          <p key={text}>{text}</p>
        ))}
      </div>
    </Panel>
  );
}
