// SPDX-License-Identifier: AGPL-3.0-or-later
// The heading of a major section of a sheet (DESIGN.md §6): Space Grotesk 15/600 with its icon, so
// the sections stand apart from the mono labels of the fields inside them.
import type { LucideIcon } from 'lucide-react';
import type * as React from 'react';
import { cn } from '../../lib/utils.ts';

export function SectionHeading({
  icon: Icon,
  className,
  children,
  ...props
}: React.ComponentProps<'h2'> & { icon: LucideIcon }) {
  return (
    <h2
      className={cn(
        'flex min-w-0 items-center gap-2 font-display text-[0.9375rem] font-semibold',
        className,
      )}
      {...props}
    >
      <Icon className="size-4 shrink-0 text-fg-muted" aria-hidden="true" />
      {children}
    </h2>
  );
}
