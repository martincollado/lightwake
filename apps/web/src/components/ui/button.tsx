// SPDX-License-Identifier: AGPL-3.0-or-later
// Vendored shadcn button (radix-nova), adapted to the six buttons of DESIGN.md §6: primary (one per
// screen), secondary (filled, the support action next to a field), outline (navigation and bars),
// link (the action of a section heading), ghost (discreet) and destructive (danger).
import { cva, type VariantProps } from 'class-variance-authority';
import { Slot } from 'radix-ui';
import type * as React from 'react';
import { cn } from '../../lib/utils.ts';

export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap pointer-coarse:min-h-11 rounded-md text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg:not([class*='size-'])]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: 'bg-primary text-primary-fg hover:opacity-90',
        secondary: 'bg-secondary text-fg hover:bg-secondary-hover',
        outline: 'border border-control-border bg-transparent text-fg hover:bg-surface-2',
        link: 'text-fg underline-offset-4 hover:underline',
        ghost: 'text-fg-muted hover:bg-surface-2 hover:text-fg',
        destructive: 'border border-destructive bg-transparent text-destructive hover:bg-surface-2',
      },
      size: {
        default: 'h-10 px-4 py-2',
        sm: 'h-8 px-3 text-[0.8125rem]',
        icon: 'size-9 pointer-coarse:min-w-11',
      },
    },
    defaultVariants: { variant: 'default', size: 'default' },
  },
);

export function Button({
  className,
  variant,
  size,
  asChild = false,
  ...props
}: React.ComponentProps<'button'> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot.Root : 'button';
  return <Comp className={cn(buttonVariants({ variant, size, className }))} {...props} />;
}
