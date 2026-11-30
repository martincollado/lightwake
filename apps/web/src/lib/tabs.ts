// SPDX-License-Identifier: AGPL-3.0-or-later
// Segmented tabs, one look for every screen (DESIGN.md: actions must stand out). A surface-2
// track, 36 px pills, the current one raised and in full-strength text. Plain strings so both
// React islands and Astro pages use the same classes.

/** The track that holds the tabs. */
export const tabListClass = 'bg-surface-2 inline-flex max-w-full gap-1 rounded-lg p-1';

const tabBase =
  'focus-visible:ring-accent inline-flex h-9 shrink-0 items-center gap-2 rounded-md border px-4 text-sm font-medium whitespace-nowrap outline-none transition-colors focus-visible:ring-2';

/** One tab. `active` raises it onto a filled pill. */
export function tabClass(active: boolean): string {
  return `${tabBase} ${
    active
      ? 'border-border bg-bg text-fg shadow-sm'
      : 'text-fg-muted hover:text-fg hover:bg-bg/60 border-transparent'
  }`;
}
