// SPDX-License-Identifier: AGPL-3.0-or-later
// ADR-026 · Visual reference search: API types, a thin client over `api.raw`, and the pure helpers
// the page uses (query from a shot, merged counts, which providers can be chosen).
import type { Api } from './api.ts';
import {
  AUTHOR_PREFIX,
  COLLECTION_PREFIX,
  INSTAGRAM_TAG,
  type InstagramInfo,
  instagramOf,
} from './instagram.ts';

export type ProviderId = 'library' | 'wikimedia' | 'pexels' | 'unsplash';
export const PROVIDER_IDS: ProviderId[] = ['library', 'wikimedia', 'pexels', 'unsplash'];
export type ProviderState = 'ok' | 'needs_key' | 'offline' | 'blocked';
export const ORIENTATIONS = ['landscape', 'portrait', 'square'] as const;
export const COLORS = [
  'red',
  'orange',
  'yellow',
  'green',
  'teal',
  'blue',
  'purple',
  'pink',
  'brown',
  'black',
  'white',
  'gray',
] as const;

export interface ProviderStatus {
  provider: ProviderId;
  needs_key: boolean;
  status: ProviderState;
}

export interface LicenseInfo {
  code: string;
  name: string;
  url: string | null;
}

export interface RefResult {
  provider: ProviderId;
  id: string;
  title: string;
  thumb_url: string | null;
  preview_url: string | null;
  width: number | null;
  height: number | null;
  author: string;
  author_url: string | null;
  license: LicenseInfo;
  source_url: string;
  attribution: string;
  color: string | null;
  store_policy: 'copy' | 'link' | 'existing';
  asset_id: string | null;
  tags: string[];
}

export interface SearchPage {
  provider: ProviderId;
  status: 'ok' | 'offline' | 'blocked';
  page: number;
  has_more: boolean;
  total: number | null;
  ignored_filters: string[];
  items: RefResult[];
}

export interface SavedReference {
  reference: LibraryReference;
  stored: 'copy' | 'link' | 'existing';
  created: boolean;
}

export interface LibraryReference {
  id: string;
  asset: string;
  title: string;
  source: string | null;
  tags: string[];
  note: string | null;
  /** The licence name of the image, when the reference was saved from a search. */
  license?: string | null;
  /** Set for an Instagram link: its post, author and collections. */
  instagram?: InstagramInfo | null;
}

/** A library reference came from a search provider, from an Instagram link, or was uploaded. */
export type LibrarySource = ProviderId | 'instagram';

export interface SearchQuery {
  q: string;
  provider: ProviderId;
  page?: number;
  orientation?: string;
  color?: string;
}

export function referencesClient(api: Api) {
  const json = async <T>(path: string, init?: RequestInit) =>
    (await (await api.raw(path, init)).json()) as T;
  return {
    providers: () => json<ProviderStatus[]>('/v1/references/search/providers'),
    library: () => json<LibraryReference[]>('/v1/references'),
    /** Multipart upload of an image into the library (the browser sets the boundary). */
    upload: (file: File, title: string, tags: string[]) => {
      const body = new FormData();
      body.set('file', file);
      body.set('title', title);
      body.set('tags', tags.join(','));
      return json<LibraryReference>('/v1/references/upload', { method: 'POST', body });
    },
    search: (query: SearchQuery) => {
      const params = new URLSearchParams({ q: query.q, provider: query.provider });
      if (query.page && query.page > 1) params.set('page', String(query.page));
      if (query.orientation) params.set('orientation', query.orientation);
      if (query.color) params.set('color', query.color);
      return json<SearchPage>(`/v1/references/search?${params.toString()}`);
    },
    /** Keeps an Instagram link (no contact with Instagram): the author is the one the person typed. */
    saveInstagram: (body: {
      url: string;
      author?: string;
      notes?: string;
      project?: string;
      shot?: string;
      tags?: string[];
    }) =>
      json<{ reference: LibraryReference; created: boolean; has_screenshot: boolean }>(
        '/v1/references/instagram',
        { method: 'POST', body: JSON.stringify(body) },
      ),
    save: (body: {
      provider: ProviderId;
      id: string;
      shot?: string;
      project?: string;
      tags?: string[];
    }) =>
      json<SavedReference>('/v1/references/search/save', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
  };
}

/** Tags typed as `a, b ,c`: trimmed, lower-cased (the API stores them so), no empties, no repeats. */
export function parseTagInput(text: string): string[] {
  return [
    ...new Set(
      text
        .split(',')
        .map((t) => t.trim().toLowerCase())
        .filter(Boolean),
    ),
  ];
}

/** What the shot says it needs, as a first query: what + light, trimmed; the site as fallback. */
export function shotQuery(shot: {
  what?: string | null;
  light?: string | null;
  site?: string | null;
}) {
  const text = [shot.what, shot.light]
    .map((p) => (p ?? '').replace(/\s+/g, ' ').trim())
    .filter(Boolean)
    .join(' ');
  if (text) return text.length > 120 ? text.slice(0, 120).replace(/\s+\S*$/, '') : text;
  return (shot.site ?? '').trim();
}

/**
 * The canvas panel's first query from a shot: only the first clause of what is seen, at most five
 * words. Sources answer short queries; the full what + light sentence mostly finds nothing.
 */
export function panelQuery(what: string | null | undefined): string {
  const clause = (what ?? '').split(/[;,.:(]/)[0] ?? '';
  return clause.replace(/\s+/g, ' ').trim().split(' ').filter(Boolean).slice(0, 5).join(' ');
}

/** Link from the shot sheet to the search tab, prefilled. */
export function searchLink(project: string, code: string, query: string): string {
  const params = new URLSearchParams({ tab: 'buscar', q: query, shot: code, project });
  return `/referencias?${params.toString()}`;
}

/** The providers the person may tick: reachable now. Library is always searchable. */
export function selectable(status: ProviderStatus[]): ProviderId[] {
  return status.filter((s) => s.status === 'ok').map((s) => s.provider);
}

/** Providers whose search came back blocked (an anti-bot wall): a notice, never an error. */
export function blockedProviders(pages: SearchPage[]): ProviderId[] {
  return pages.filter((p) => p.status === 'blocked').map((p) => p.provider);
}

export interface ResultCounts {
  total: number;
  perProvider: Partial<Record<ProviderId, number>>;
}

export function countResults(pages: SearchPage[]): ResultCounts {
  const perProvider: Partial<Record<ProviderId, number>> = {};
  let total = 0;
  for (const page of pages) {
    perProvider[page.provider] = (perProvider[page.provider] ?? 0) + page.items.length;
    total += page.items.length;
  }
  return { total, perProvider };
}

/** Licences that restrict use (non-commercial, no derivatives): worth a visible warning. */
export const isRestricted = (code: string) => /^cc-by-(nc|nd)/.test(code);

// ── Canvas ──────────────────────────────────────────────────────────────────────────────────────
// A result dragged from the canvas panel carries only what the server needs to fetch it again
// (provider + id, ADR-026 §4) and the credit line the image node shows. Never a URL.

export interface ReferenceDrag {
  provider: ProviderId;
  id: string;
  caption: string;
}

/** The credit line under a reference on the canvas: the provider's attribution, else its title. */
export function captionFor(r: RefResult, untitled: string): string {
  // links stay in the panel and on the library page; the node shows only the words
  const text = (r.attribution || r.title || untitled)
    .replace(/\s*[—–-]?\s*https?:\/\/[^\s)]+/g, '')
    .replace(/\(\s*\)/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  return text.length > 140 ? `${text.slice(0, 139)}…` : text;
}

export function encodeReferenceDrag(r: RefResult, untitled: string): string {
  const drag: ReferenceDrag = { provider: r.provider, id: r.id, caption: captionFor(r, untitled) };
  return JSON.stringify(drag);
}

/** Reads a drag payload; anything that is not one of ours comes back as null. */
export function decodeReferenceDrag(payload: string): ReferenceDrag | null {
  try {
    const raw = JSON.parse(payload) as Record<string, unknown>;
    const provider = raw.provider;
    if (typeof provider !== 'string' || !PROVIDER_IDS.includes(provider as ProviderId)) return null;
    if (typeof raw.id !== 'string' || raw.id === '' || raw.id.length > 200) return null;
    const caption = typeof raw.caption === 'string' ? raw.caption.slice(0, 140) : '';
    return { provider: provider as ProviderId, id: raw.id, caption };
  } catch {
    return null;
  }
}

// ── Library view ────────────────────────────────────────────────────────────────────────────────
// A library reference carries `project:<slug>` and `shot:<code>` as plain tags (the save-to-shot
// flow adds them, lower-cased) plus a provider tag when it came from a search. The page never shows
// those raw: they are resolved to a project title and a shot code, and left out of the tag chips.

/** What the library needs of a project to name it. */
export interface ProjectRef {
  id: string;
  slug: string;
  title: string;
}

export const LIBRARY_PAGE_SIZE = 12;
/** A shot code is short (`2.1`, `V4`); anything longer is an id that must not reach the screen. */
const MAX_SHOT_CODE = 12;

function tagValue(tags: string[], prefix: string): string[] {
  return tags
    .filter((t) => t.startsWith(prefix))
    .map((t) => t.slice(prefix.length).trim())
    .filter(Boolean);
}

/** True for the tags that carry structure (project, shot, provider) and not a person's words. */
export function isSystemTag(tag: string): boolean {
  return (
    /^(project|shot):/.test(tag) ||
    tag === INSTAGRAM_TAG ||
    tag.startsWith(AUTHOR_PREFIX) ||
    tag.startsWith(COLLECTION_PREFIX) ||
    PROVIDER_IDS.includes(tag as ProviderId)
  );
}

/** The tags worth a chip: everything but `project:`, `shot:` and the provider names. */
export function userTags(tags: string[]): string[] {
  return tags.filter((t) => !isSystemTag(t));
}

/** Display form of a tag (`transición` shows as `Transición`). */
export function tagLabel(tag: string): string {
  return tag ? tag.charAt(0).toUpperCase() + tag.slice(1) : tag;
}

export interface ReferenceChips {
  /** The project it was saved for, by its real title; `null` when none or not visible to you. */
  project: { slug: string; title: string } | null;
  /** The shot code, with a link to the shot sheet when its project is known. */
  shot: { code: string; href: string | null } | null;
}

const sameRef = (value: string, p: ProjectRef) =>
  value.toLowerCase() === p.slug.toLowerCase() || value.toLowerCase() === p.id.toLowerCase();

/** The project that a reference's `project:` tags name, if any of them is a project you can see. */
export function projectOf(tags: string[], projects: ProjectRef[]): ProjectRef | null {
  for (const value of tagValue(tags, 'project:')) {
    const found = projects.find((p) => sameRef(value, p));
    if (found) return found;
  }
  return null;
}

export const shotHref = (projectSlug: string, code: string) =>
  `/p/${encodeURIComponent(projectSlug)}/planos/${encodeURIComponent(code)}`;

/** Resolves the structural tags to what the card shows. Unknown projects degrade to nothing. */
export function referenceChips(
  ref: Pick<LibraryReference, 'tags'>,
  projects: ProjectRef[],
): ReferenceChips {
  const project = projectOf(ref.tags, projects);
  const code = tagValue(ref.tags, 'shot:').find((c) => c.length <= MAX_SHOT_CODE) ?? null;
  return {
    project: project ? { slug: project.slug, title: project.title } : null,
    shot: code ? { code, href: project ? shotHref(project.slug, code) : null } : null,
  };
}

/** Tag chips of the filter bar: free tags with how many references carry each, most used first. */
export function tagCounts(
  refs: Pick<LibraryReference, 'tags'>[],
): { tag: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const ref of refs)
    for (const tag of new Set(userTags(ref.tags))) counts.set(tag, (counts.get(tag) ?? 0) + 1);
  return [...counts]
    .map(([tag, count]) => ({ tag, count }))
    .sort((a, b) => b.count - a.count || a.tag.localeCompare(b.tag));
}

const HOSTS: [RegExp, ProviderId][] = [
  [/(^|\.)unsplash\.com$/, 'unsplash'],
  [/(^|\.)pexels\.com$/, 'pexels'],
  [/(^|\.)(wikimedia|wikipedia)\.org$/, 'wikimedia'],
];

/** The host of a reference's source page without `www.`; `null` when it is not a web link. */
export function sourceHost(source: string | null): string | null {
  if (!source) return null;
  try {
    const url = new URL(source);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
    return url.hostname.replace(/^www\./, '');
  } catch {
    return null;
  }
}

/** Where a library reference came from: its provider tag, else its source page, else the library. */
export function sourceOf(
  ref: Pick<LibraryReference, 'tags' | 'source' | 'instagram'>,
): LibrarySource {
  if (instagramOf(ref)) return 'instagram';
  const tagged = ref.tags.find((t) => t !== 'library' && PROVIDER_IDS.includes(t as ProviderId));
  if (tagged) return tagged as ProviderId;
  const host = sourceHost(ref.source);
  const hit = host ? HOSTS.find(([re]) => re.test(host)) : undefined;
  return hit ? hit[1] : 'library';
}

export type LibrarySort = 'recent' | 'oldest' | 'title';
export interface LibraryFilter {
  text: string;
  source: LibrarySource | '';
  /** Project slug. */
  project: string;
  shot: string;
  tag: string;
  sort: LibrarySort;
}
export const EMPTY_FILTER: LibraryFilter = {
  text: '',
  source: '',
  project: '',
  shot: '',
  tag: '',
  sort: 'recent',
};

/** True when something narrows the list (the sort alone does not). */
export const isFiltered = (f: LibraryFilter) =>
  Boolean(f.text.trim() || f.source || f.project || f.shot || f.tag);

/** Filters and sorts the loaded library (the API lists newest first, so `recent` keeps its order). */
export function filterLibrary(
  refs: LibraryReference[],
  projects: ProjectRef[],
  f: LibraryFilter,
): LibraryReference[] {
  const needle = f.text.trim().toLowerCase();
  const out = refs.filter((r) => {
    if (f.source && sourceOf(r) !== f.source) return false;
    if (f.tag && !r.tags.includes(f.tag)) return false;
    if (f.project && projectOf(r.tags, projects)?.slug !== f.project) return false;
    if (f.shot && !tagValue(r.tags, 'shot:').includes(f.shot)) return false;
    if (!needle) return true;
    const haystack = [
      r.title,
      r.note ?? '',
      sourceHost(r.source) ?? '',
      instagramOf(r)?.author ?? '',
      projectOf(r.tags, projects)?.title ?? '',
      ...userTags(r.tags),
    ];
    return haystack.some((h) => h.toLowerCase().includes(needle));
  });
  if (f.sort === 'oldest') return out.reverse();
  if (f.sort === 'title') return out.sort((a, b) => a.title.localeCompare(b.title));
  return out;
}

/** Projects that some reference is saved for, by title: the options of the Project select. */
export function libraryProjects(refs: LibraryReference[], projects: ProjectRef[]): ProjectRef[] {
  const used = new Set<string>();
  for (const r of refs) {
    const p = projectOf(r.tags, projects);
    if (p) used.add(p.slug);
  }
  return projects.filter((p) => used.has(p.slug)).sort((a, b) => a.title.localeCompare(b.title));
}

/** Shot codes that some reference is saved for, in natural order (`1.2` before `1.10`). */
export function libraryShots(refs: Pick<LibraryReference, 'tags'>[]): string[] {
  const codes = new Set<string>();
  for (const r of refs)
    for (const c of tagValue(r.tags, 'shot:')) if (c.length <= MAX_SHOT_CODE) codes.add(c);
  return [...codes].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
}
