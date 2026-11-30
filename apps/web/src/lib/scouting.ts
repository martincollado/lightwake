// SPDX-License-Identifier: AGPL-3.0-or-later
// E12 · Scouting photos: pure helpers (no DOM, no fetch) so node:test can run them.
import type { FormatLocale } from './format.ts';
import type { ScoutingPhoto, ScoutingSunKind } from './types.ts';

const POINTS = ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'] as const;
export type CompassPoint = (typeof POINTS)[number];

/** The eight-point compass name of a heading in degrees (0 = north, clockwise). */
export function compassPoint(heading: number): CompassPoint {
  const index = Math.round((((heading % 360) + 360) % 360) / 45) % 8;
  return POINTS[index] ?? 'n';
}

/** `HH:MM` as written in an ISO string: the wall clock of the instant's own offset. */
export function clockOf(iso: string): string {
  return iso.length >= 16 ? iso.slice(11, 16) : iso;
}

/** `08:30 a 09:40`-style spans for the shoot day, joined by the caller's word for «and». */
export function spanLabels(spans: { start: string; end: string }[]): string[] {
  return spans.map((s) => `${clockOf(s.start)}–${clockOf(s.end)}`);
}

/**
 * The time on the camera's wall clock, as shown on the day. The value is naive (`taken_local`),
 * so it is formatted as UTC to keep the browser's own zone out of it.
 */
export function formatTaken(locale: FormatLocale, naive: string | null | undefined): string | null {
  if (!naive) return null;
  const date = new Date(`${naive}Z`);
  if (Number.isNaN(date.getTime())) return null;
  return new Intl.DateTimeFormat(locale, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'UTC',
  })
    .format(date)
    .replace(/\./g, '');
}

/** A long date for the sentence about the shoot day: «25 de noviembre» / «November 25». */
export function formatDay(locale: FormatLocale, day: string): string {
  const date = new Date(`${day}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return day;
  return new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'long', timeZone: 'UTC' }).format(
    date,
  );
}

export type PhotoState = 'noGps' | 'proposal' | 'placed' | 'near' | 'discarded' | 'gps';

/** What the card says about a photo. Never «placed» unless it is really attached to a site. */
export function photoState(photo: ScoutingPhoto): PhotoState {
  if (!photo.has_gps) return 'noGps';
  if (photo.location) return 'placed';
  if (photo.proposal?.status === 'pending') return 'proposal';
  if (photo.suggestion) return 'near';
  if (photo.proposal?.status === 'discarded') return 'discarded';
  return 'gps';
}

/** Light windows the glyph+text pair uses (the sun tokens of DESIGN.md). */
export const SUN_TOKEN: Record<ScoutingSunKind, string> = {
  night: 'text-sun-night',
  blue: 'text-sun-blue',
  golden: 'text-sun-golden',
  low: 'text-sun-raking',
  day: 'text-sun-day',
};

/** Files a drop may carry: images go to scouting, PDFs would need AI to read, the rest is ignored. */
export function sortDropped(files: { name: string; type: string }[]): {
  images: number[];
  pdfs: number[];
  other: number[];
} {
  const out = { images: [] as number[], pdfs: [] as number[], other: [] as number[] };
  files.forEach((file, i) => {
    const name = file.name.toLowerCase();
    if (file.type.startsWith('image/') || /\.(jpe?g|png|webp|heic|heif)$/.test(name)) {
      out.images.push(i);
    } else if (file.type === 'application/pdf' || name.endsWith('.pdf')) out.pdfs.push(i);
    else out.other.push(i);
  });
  return out;
}

/** Known server refusals, so the page shows them in the reader's language. */
export function refusalKind(
  error: string | null,
): 'heic' | 'notImage' | 'unreadable' | 'empty' | 'tooLarge' | 'other' {
  if (!error) return 'other';
  if (error === 'empty file') return 'empty';
  if (error === 'file too large') return 'tooLarge';
  if (error.includes('HEIC')) return 'heic';
  if (error.includes('must be JPEG') || error.includes('not allowed')) return 'notImage';
  if (error.includes('could not be read')) return 'unreadable';
  return 'other';
}

/** What a drop on the canvas left behind, read from the upload result (never assumed). */
export function dropOutcome(
  items: { duplicate: boolean; error: string | null; photo: ScoutingPhoto | null }[],
): { proposals: number; without: number; refused: number } {
  const proposals = new Set<string>();
  let without = 0;
  let refused = 0;
  for (const item of items) {
    if (item.error || !item.photo) {
      refused += 1;
    } else if (item.photo.proposal?.status === 'pending') {
      proposals.add(item.photo.proposal.id);
    } else {
      without += 1;
    }
  }
  return { proposals: proposals.size, without, refused };
}
