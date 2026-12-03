// SPDX-License-Identifier: AGPL-3.0-or-later
// Small pure helpers the blog pages share: the date line, the reading time, the archive's links.
import type { PostCard } from './sanity.ts';

/** «12 de diciembre de 2026» / «December 12, 2026», in the frame's locale; '' when unreadable. */
export function postDate(iso: string, locale: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return new Intl.DateTimeFormat(locale, {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    timeZone: 'Europe/Madrid',
  }).format(date);
}

/** The minutes as the console wrote them; null when unset or not a positive whole number. */
export function readingMinutes(post: Pick<PostCard, 'readingMinutes'>): number | null {
  const n = post.readingMinutes;
  return typeof n === 'number' && Number.isInteger(n) && n > 0 && n < 600 ? n : null;
}

/** A page number from `?page=`: 1 for anything that is not a whole number from 1 to 999. */
export function pageParam(raw: string | null): number {
  if (!raw || !/^[1-9]\d{0,2}$/.test(raw)) return 1;
  return Number(raw);
}

/** `/blog` with the category and page kept; the language travels in its cookie, not here. */
export function archiveHref({
  category = '',
  page = 1,
}: {
  category?: string;
  page?: number;
}): string {
  const params = new URLSearchParams();
  if (category) params.set('categoria', category);
  if (page > 1) params.set('page', String(page));
  const query = params.toString();
  return query ? `/blog?${query}` : '/blog';
}
