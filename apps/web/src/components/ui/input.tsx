// SPDX-License-Identifier: AGPL-3.0-or-later
import type * as React from 'react';
import { cn } from '../../lib/utils.ts';

const field =
  'w-full rounded-md border border-control-border bg-transparent px-3 text-sm text-fg placeholder:text-fg-muted outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50';

export function Input({ className, ...props }: React.ComponentProps<'input'>) {
  return <input className={cn(field, 'h-10', className)} {...props} />;
}

export function Textarea({ className, ...props }: React.ComponentProps<'textarea'>) {
  return <textarea className={cn(field, 'min-h-20 py-2 leading-relaxed', className)} {...props} />;
}

/** The original native select, for the rare control that needs `multiple` or a DOM ref. */
export function NativeSelect({ className, children, ...props }: React.ComponentProps<'select'>) {
  return (
    <select className={cn(field, 'h-10 appearance-none pr-8', className)} {...props}>
      {children}
    </select>
  );
}

export { Select } from './select.tsx';

export function Label({ className, ...props }: React.ComponentProps<'label'>) {
  return <label className={cn('label-mono block pb-1.5', className)} {...props} />;
}
