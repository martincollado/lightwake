// SPDX-License-Identifier: AGPL-3.0-or-later
// Covers through Sanity's image CDN: cropped 16:9, resized and re-encoded THERE (`auto=format`
// gives AVIF/WebP to whoever takes it). The pod never touches the bytes (no Sharp at runtime).
// Only an address on cdn.sanity.io is ever used; anything else is no image.

const WIDTHS = [480, 800, 1200, 1600, 2400];

/** The asset URL if it is Sanity's CDN, else null. */
export function cdnUrl(url: unknown): URL | null {
  if (typeof url !== 'string') return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' && parsed.hostname === 'cdn.sanity.io' ? parsed : null;
  } catch {
    return null;
  }
}

/** One 16:9 rendition of the cover, `width` pixels wide. */
export function coverSrc(url: unknown, width: number, quality = 75): string | null {
  const base = cdnUrl(url);
  if (!base) return null;
  base.search = '';
  base.searchParams.set('w', String(width));
  base.searchParams.set('h', String(Math.round((width * 9) / 16)));
  base.searchParams.set('fit', 'crop');
  base.searchParams.set('auto', 'format');
  base.searchParams.set('q', String(quality));
  return base.href;
}

/** `src`, `srcset` and the box of a 16:9 cover, or null when there is no usable image. */
export function coverSet(url: unknown, largest = 1600) {
  const src = coverSrc(url, Math.min(largest, 1600));
  if (!src) return null;
  const srcset = WIDTHS.filter((w) => w <= largest)
    .map((w) => `${coverSrc(url, w)} ${w}w`)
    .join(', ');
  return { src, srcset, width: 1600, height: 900 };
}

/** A small square portrait (the author's), or null. */
export function avatarSrc(url: unknown, size = 64): string | null {
  const base = cdnUrl(url);
  if (!base) return null;
  base.search = '';
  base.searchParams.set('w', String(size));
  base.searchParams.set('h', String(size));
  base.searchParams.set('fit', 'crop');
  base.searchParams.set('auto', 'format');
  return base.href;
}
