// SPDX-License-Identifier: AGPL-3.0-or-later
// Underline tabs (DESIGN.md: same look as the Ajustes tabs): an accent 2 px line under the current
// tab and a rule under the whole row. Used by islands that switch views without navigating.
import type { ReactNode } from 'react';
import { cn } from '../../lib/utils.ts';

export interface UnderlineTab<T extends string> {
  id: T;
  label: string;
  /** A small mono figure after the label (the library's size, say). */
  count?: ReactNode;
}

export function UnderlineTabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
  className,
  trailing,
  tabClassName,
}: {
  tabs: UnderlineTab<T>[];
  value: T;
  onChange: (id: T) => void;
  /** Accessible name of the tab list. */
  label: string;
  className?: string;
  trailing?: ReactNode;
  tabClassName?: string;
}) {
  return (
    <div className={cn('flex items-stretch overflow-x-auto', className)}>
      <div
        role="tablist"
        aria-label={label}
        className="border-border flex w-full min-w-max items-stretch border-b"
      >
        {tabs.map((tab) => {
          const current = tab.id === value;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={current}
              onClick={() => onChange(tab.id)}
              className={cn(
                'focus-visible:ring-accent relative inline-flex h-11 items-center gap-2 px-3 text-sm font-medium whitespace-nowrap outline-none transition-colors focus-visible:ring-2 focus-visible:ring-inset',
                current
                  ? "text-fg after:bg-accent after:absolute after:inset-x-3 after:-bottom-px after:h-0.5 after:content-['']"
                  : 'text-fg-muted hover:text-fg',
                tabClassName,
              )}
            >
              {tab.label}
              {tab.count !== undefined ? (
                <span className="data-mono text-fg-muted text-xs">{tab.count}</span>
              ) : null}
            </button>
          );
        })}
      </div>
      {trailing}
    </div>
  );
}
