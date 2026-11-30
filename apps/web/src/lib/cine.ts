// SPDX-License-Identifier: AGPL-3.0-or-later
// Cinematography knowledge: API types and a thin client over `api.raw` for `/v1/cine/search`.
import type { Api } from './api.ts';

export const MIN_QUERY = 2;
export const MAX_QUERY = 300;

export interface CineSource {
  id: string;
  /** Absent on corpus documents; `note` for a hit from the user's private notes. */
  kind?: 'document' | 'note';
  title: string;
  author: string | null;
  license: string | null;
  license_url: string | null;
  url: string | null;
  language: 'es' | 'en';
  published: string | null;
}

export interface CineResult {
  chunk_id: string;
  section: string | null;
  text: string;
  score: number;
  source: CineSource;
}

export interface CineSearch {
  query: string;
  mode: 'hybrid' | 'lexical';
  results: CineResult[];
  /** English glossary translation used for the third search leg, if any. */
  translated?: string | null;
}

export interface CineNote {
  id: string;
  title: string;
  body: string;
  language: 'es' | 'en';
  topics: string[];
  indexed: boolean;
  created_at: string;
  updated_at: string;
}

export interface CineNoteInput {
  title: string;
  body: string;
  language: 'es' | 'en';
  topics: string[];
}

export type CineTab = 'search' | 'notes';

export const NOTES_POLL_MS = 3000;

/** A query the API accepts (2..300 characters once trimmed), or null. */
export function cleanQuery(raw: string): string | null {
  const q = raw.replace(/\s+/g, ' ').trim();
  return q.length >= MIN_QUERY ? q.slice(0, MAX_QUERY) : null;
}

export function cineClient(api: Api) {
  return {
    search: async (q: string, limit = 8): Promise<CineSearch> => {
      const params = new URLSearchParams({ q, limit: String(limit) });
      return (await (await api.raw(`/v1/cine/search?${params.toString()}`)).json()) as CineSearch;
    },
    listNotes: async (): Promise<CineNote[]> =>
      (await (await api.raw('/v1/cine/notes')).json()) as CineNote[],
    getNote: async (id: string): Promise<CineNote> =>
      (await (await api.raw(`/v1/cine/notes/${encodeURIComponent(id)}`)).json()) as CineNote,
    createNote: async (body: CineNoteInput): Promise<CineNote> =>
      (await (
        await api.raw('/v1/cine/notes', { method: 'POST', body: JSON.stringify(body) })
      ).json()) as CineNote,
    updateNote: async (id: string, body: CineNoteInput): Promise<CineNote> =>
      (await (
        await api.raw(`/v1/cine/notes/${encodeURIComponent(id)}`, {
          method: 'PUT',
          body: JSON.stringify(body),
        })
      ).json()) as CineNote,
    deleteNote: async (id: string): Promise<void> => {
      await api.raw(`/v1/cine/notes/${encodeURIComponent(id)}`, { method: 'DELETE' });
    },
  };
}

/** Only http(s) links are rendered as links. */
export const safeUrl = (url: string | null): string | null =>
  url && /^https?:\/\//i.test(url) ? url : null;

/** A hit that comes from the user's private notes rather than the open-licence corpus. */
export const isNoteSource = (source: Pick<CineSource, 'kind'>): boolean => source.kind === 'note';

/** Comma-separated topics to a clean list: trimmed, single-spaced, no empties, no repeats. */
export function parseTopics(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of raw.split(/[,;\n]/)) {
    const topic = part.replace(/\s+/g, ' ').trim();
    const key = topic.toLowerCase();
    if (topic && !seen.has(key)) {
      seen.add(key);
      out.push(topic);
    }
  }
  return out;
}

export const formatTopics = (topics: string[]): string => topics.join(', ');

/** Tab and open note from a query string such as `?tab=notes&note=<id>`. */
export function parseTabState(search: string): { tab: CineTab; note: string | null } {
  const params = new URLSearchParams(search);
  const note = params.get('note')?.trim() || null;
  const tab: CineTab = params.get('tab') === 'notes' || note ? 'notes' : 'search';
  return { tab, note: tab === 'notes' ? note : null };
}

/** Query string for a tab state; the search tab is the bare page. */
export function tabQuery(tab: CineTab, note: string | null = null): string {
  if (tab === 'search') return '';
  const params = new URLSearchParams({ tab: 'notes' });
  if (note) params.set('note', note);
  return `?${params.toString()}`;
}

/** True while any note still waits for the worker to index it (drives the gentle polling). */
export const hasPendingIndex = (notes: readonly Pick<CineNote, 'indexed'>[]): boolean =>
  notes.some((n) => !n.indexed);

/** The request body for a note form, or null when the title or body is empty. */
export function noteInput(form: {
  title: string;
  body: string;
  language: 'es' | 'en';
  topics: string;
}): CineNoteInput | null {
  const title = form.title.trim();
  const body = form.body.trim();
  if (!title || !body) return null;
  return { title, body, language: form.language, topics: parseTopics(form.topics) };
}
