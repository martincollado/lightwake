// SPDX-License-Identifier: AGPL-3.0-or-later
// Issue #10 · Instagram posts as references. Pure logic of the web side: the link check (mirrors
// `lightwake_domain.references.instagram.parse_url`, which stays the authority), what a library
// reference says about its post, the embed address and how an on-demand embed is judged.
// Nothing here reaches Instagram: the address is only built, and only the detail view, after the
// person's click, ever puts it in an iframe.

export const INSTAGRAM_TAG = 'instagram';
export const AUTHOR_PREFIX = 'author:';
export const COLLECTION_PREFIX = 'collection:';

const HOSTS = new Set(['instagram.com', 'www.instagram.com', 'm.instagram.com', 'instagr.am']);
/** `/reels/<code>` is an old alias of `/reel/<code>`. */
const KINDS: Record<string, InstagramKind> = { p: 'p', reel: 'reel', reels: 'reel', tv: 'tv' };
const CODE = /^[A-Za-z0-9_-]{5,40}$/;
const HANDLE = /^[A-Za-z0-9._]{1,30}$/;
/** Path segments that are never an account name (`/explore/p/...` is not a post by «explore»). */
const RESERVED = new Set([
  'p',
  'reel',
  'reels',
  'tv',
  'explore',
  'accounts',
  'stories',
  'direct',
  'web',
  'about',
  's',
]);

export type InstagramKind = 'p' | 'reel' | 'tv';

export interface InstagramLink {
  shortcode: string;
  kind: InstagramKind;
  /** Only when the link itself carried `/<handle>/p/...`. */
  author: string | null;
  /** The normalised address of the post. */
  url: string;
}

/** `@Some.Name` becomes `some.name`; anything that is not an Instagram handle becomes null. */
export function cleanHandle(value: string | null | undefined): string | null {
  const handle = (value ?? '').trim().replace(/^@+/, '').toLowerCase();
  return HANDLE.test(handle) && !handle.endsWith('.') ? handle : null;
}

/** A post, reel or IGTV link in any of its usual spellings, or null (a profile, a story, another site). */
export function parseInstagramUrl(raw: string): InstagramLink | null {
  let text = (raw ?? '').trim();
  if (!text) return null;
  if (!text.includes('://')) text = `https://${text}`;
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return null;
  }
  if ((url.protocol !== 'http:' && url.protocol !== 'https:') || !HOSTS.has(url.hostname)) {
    return null;
  }
  let segments = url.pathname.split('/').filter(Boolean);
  let author: string | null = null;
  if (segments.length === 3 && !RESERVED.has((segments[0] ?? '').toLowerCase())) {
    author = cleanHandle(segments[0]);
    segments = segments.slice(1);
  }
  const kind = KINDS[(segments[0] ?? '').toLowerCase()];
  const shortcode = segments[1] ?? '';
  if (segments.length !== 2 || !kind || !CODE.test(shortcode)) return null;
  return {
    shortcode,
    kind,
    author,
    url: `https://www.instagram.com/${kind}/${shortcode}/`,
  };
}

/** What the library says about an Instagram reference (the API's `instagram` object). */
export interface InstagramInfo {
  url: string;
  shortcode: string;
  kind: InstagramKind;
  author: string | null;
  collections: string[];
  /** A stable image is attached (for the offline guide); the card is drawn from the link otherwise. */
  has_screenshot?: boolean;
}

/** The Instagram view of a library reference, or null for any other. Tags are the fallback when the API sent none. */
export function instagramOf(ref: {
  tags: string[];
  source: string | null;
  instagram?: InstagramInfo | null;
}): InstagramInfo | null {
  if (ref.instagram) return ref.instagram;
  if (!ref.tags.includes(INSTAGRAM_TAG) || !ref.source) return null;
  const link = parseInstagramUrl(ref.source);
  if (!link) return null;
  const withPrefix = (prefix: string) =>
    ref.tags.filter((t) => t.startsWith(prefix)).map((t) => t.slice(prefix.length));
  return {
    url: link.url,
    shortcode: link.shortcode,
    kind: link.kind,
    author: withPrefix(AUTHOR_PREFIX)[0] ?? null,
    collections: withPrefix(COLLECTION_PREFIX),
  };
}

/** `@handle`, or the short address when the person left the author out. */
export function authorLabel(info: Pick<InstagramInfo, 'author' | 'kind' | 'shortcode'>): string {
  return info.author ? `@${info.author}` : `instagram.com/${info.kind}/${info.shortcode}`;
}

// ── The on-demand embed ─────────────────────────────────────────────────────────────────────────
// Instagram's own embed page in an iframe (what `embed.js` would build), created only after the
// click. Without the script no third-party code runs in this origin.

export const INSTAGRAM_ORIGIN = 'https://www.instagram.com';
/** How long a loaded post may stay silent before it is judged unavailable (a valid one answers in ~1 s). */
export const EMBED_TIMEOUT_MS = 12_000;
export const EMBED_MIN_HEIGHT = 200;
export const EMBED_MAX_HEIGHT = 1400;
/** Until the frame reports its height (`MOUNTED` can come before `MEASURE`). */
export const EMBED_FALLBACK_HEIGHT = 560;

export const embedUrl = (info: Pick<InstagramInfo, 'kind' | 'shortcode'>): string =>
  `${INSTAGRAM_ORIGIN}/${info.kind}/${encodeURIComponent(info.shortcode)}/embed/`;

export type EmbedSignal =
  | { type: 'loading' }
  | { type: 'ready'; height: number | null }
  | { type: 'other' };

/**
 * Reads one `message` event of the embed frame. Verified against the live embed page: a post that
 * exists answers `LOADING`, then `MEASURE` (its height) and `MOUNTED`; one that is private,
 * removed or never existed answers `LOADING` and nothing else. Anything from another origin is
 * ignored, so the page cannot be fooled by other frames.
 */
export function embedSignal(origin: string, data: unknown): EmbedSignal {
  if (origin !== INSTAGRAM_ORIGIN) return { type: 'other' };
  let message: unknown = data;
  if (typeof data === 'string') {
    try {
      message = JSON.parse(data);
    } catch {
      return { type: 'other' };
    }
  }
  if (typeof message !== 'object' || message === null) return { type: 'other' };
  const { type, details } = message as { type?: unknown; details?: { height?: unknown } };
  if (type === 'LOADING') return { type: 'loading' };
  if (type === 'MOUNTED') return { type: 'ready', height: null };
  if (type === 'MEASURE') {
    const height = details?.height;
    return {
      type: 'ready',
      height: typeof height === 'number' && Number.isFinite(height) ? clampHeight(height) : null,
    };
  }
  return { type: 'other' };
}

export const clampHeight = (height: number): number =>
  Math.min(EMBED_MAX_HEIGHT, Math.max(EMBED_MIN_HEIGHT, Math.round(height)));

export type EmbedState = 'idle' | 'loading' | 'loaded' | 'unavailable';

/**
 * `idle` shows nothing from Instagram; the click moves to `loading`; the frame decides the rest.
 * `timeout` is a frame that said `LOADING` and then nothing (a post that is not there);
 * `silent` is a frame that said nothing at all (blocked, offline): back to `idle`, not a verdict.
 */
export function nextEmbedState(
  state: EmbedState,
  event: 'load' | 'ready' | 'timeout' | 'silent' | 'hide' | 'retry',
): EmbedState {
  switch (event) {
    case 'load':
      return state === 'idle' ? 'loading' : state;
    case 'ready':
      return state === 'loading' ? 'loaded' : state;
    case 'timeout':
      return state === 'loading' ? 'unavailable' : state;
    case 'silent':
      return state === 'loading' ? 'idle' : state;
    case 'hide':
      return state === 'loaded' || state === 'loading' ? 'idle' : state;
    case 'retry':
      return state === 'unavailable' ? 'loading' : state;
  }
}

// ── What the browser remembers ──────────────────────────────────────────────────────────────────
// «Privada o eliminada» is only learned in the browser, after a click, so it is kept there
// (per reference id, with the time of the check). It is cleared by «Reintentar» when the post loads.

export const UNAVAILABLE_KEY = 'lightwake:instagram-unavailable';
export type UnavailableMap = Record<string, string>;

export function parseUnavailable(raw: string | null): UnavailableMap {
  if (!raw) return {};
  try {
    const value = JSON.parse(raw) as unknown;
    if (typeof value !== 'object' || value === null || Array.isArray(value)) return {};
    return Object.fromEntries(
      Object.entries(value).filter(
        (e): e is [string, string] => typeof e[1] === 'string' && !Number.isNaN(Date.parse(e[1])),
      ),
    );
  } catch {
    return {};
  }
}

export function markUnavailable(map: UnavailableMap, id: string, at: Date): UnavailableMap {
  return { ...map, [id]: at.toISOString() };
}

export function clearUnavailable(map: UnavailableMap, id: string): UnavailableMap {
  const { [id]: _gone, ...rest } = map;
  return rest;
}

export function loadUnavailable(storage: Pick<Storage, 'getItem'> | null): UnavailableMap {
  try {
    return parseUnavailable(storage?.getItem(UNAVAILABLE_KEY) ?? null);
  } catch {
    return {};
  }
}

export function saveUnavailable(storage: Pick<Storage, 'setItem'> | null, map: UnavailableMap) {
  try {
    storage?.setItem(UNAVAILABLE_KEY, JSON.stringify(map));
  } catch {
    // Storage full or blocked: the mark lasts until the page is closed.
  }
}

/** Problem codes of the API for a link it refuses, mapped to the catalogue key. */
export function saveErrorKey(code: string | null): 'invalidLink' | null {
  return code === 'invalid_instagram_url' ? 'invalidLink' : null;
}
