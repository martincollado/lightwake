// SPDX-License-Identifier: AGPL-3.0-or-later
// A switch (role="switch"): on is the accent colour, and the thumb moves, so the state is not
// colour alone. Callers write the visible Sí/No or the label next to it.
import type * as React from 'react';
import { cn } from '../../lib/utils.ts';

export function Switch({
  checked,
  onCheckedChange,
  className,
  ...props
}: Omit<React.ComponentProps<'button'>, 'onChange'> & {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      data-slot="switch"
      aria-checked={checked}
      onClick={() => onCheckedChange(!checked)}
      className={cn(
        'focus-visible:ring-accent relative inline-block h-6 w-11 shrink-0 rounded-full border outline-none transition-colors focus-visible:ring-2 disabled:opacity-50',
        checked ? 'border-accent bg-accent' : 'border-control-border bg-surface-2',
        className,
      )}
      {...props}
    >
      <span
        aria-hidden="true"
        className={cn(
          'absolute top-0.5 size-4 rounded-full transition-all',
          checked ? 'bg-accent-fg left-[1.5rem]' : 'bg-fg-muted left-0.5',
        )}
      />
    </button>
  );
}
