// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · The sun chart and the tide card of a site sheet show the same day: whichever one the
// reader moves tells the other through this event. Both are islands, so a window event is the
// whole bus.
export const SITE_DATE_EVENT = 'lightwake:site-date';

export function announceSiteDate(date: string): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent<string>(SITE_DATE_EVENT, { detail: date }));
}

/** Calls `onDate` for every announced day; returns the function that stops listening. */
export function onSiteDate(onDate: (date: string) => void): () => void {
  const listener = (event: Event) => {
    const date = (event as CustomEvent<unknown>).detail;
    if (typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date)) onDate(date);
  };
  window.addEventListener(SITE_DATE_EVENT, listener);
  return () => window.removeEventListener(SITE_DATE_EVENT, listener);
}
