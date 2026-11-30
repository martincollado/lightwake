// SPDX-License-Identifier: AGPL-3.0-or-later
// §9.4 · Client delivery: API calls for the dossier PDF and the share links, the public client
// calls (no session) and the pure view helpers. Only imports types so node:test can run it.
import type { Api } from './api.ts';
import { deliveryEn } from './i18n/delivery.en.ts';
import { deliveryEs } from './i18n/delivery.es.ts';

export type DeliveryCopy = typeof deliveryEs;
export const DELIVERY: Record<'es' | 'en', DeliveryCopy> = { es: deliveryEs, en: deliveryEn };

export const deliveryCopy = (locale: 'es' | 'en'): DeliveryCopy => DELIVERY[locale];

export const MAX_COMMENT = 500;
export const MAX_REFERENCES = 12;
export const EXPIRY_CHOICES = [7, 14, 30, 90] as const;
export const DEFAULT_EXPIRY = 14;

export type DeliveryStatus = 'pending' | 'running' | 'done' | 'failed';

export interface DossierRow {
  id: string;
  kind: string;
  status: DeliveryStatus;
  asset_id: string | null;
  error: string | null;
  created_at: string | null;
}

export interface ShareRow {
  id: string;
  label: string;
  status: 'active' | 'expired' | 'revoked';
  created_at: string;
  expires_at: string;
  revoked_at: string | null;
  last_viewed_at: string | null;
  favorites: number;
  comments: number;
}

export interface ShareCreated extends ShareRow {
  token: string;
}

export interface ShareFeedbackRow {
  code: string;
  what: string;
  favorite: boolean;
  comment: string | null;
  updated_at: string;
}

export interface ReferenceItem {
  id: string;
  title: string;
}

const seg = encodeURIComponent;
const JSON_HEADERS = { 'content-type': 'application/json' };

async function read<T>(api: Api, path: string, init?: RequestInit): Promise<T> {
  return (await (await api.raw(path, init)).json()) as T;
}

// ── Editors ──────────────────────────────────────────────────────────────────

export const listDossiers = (api: Api, slug: string) =>
  read<DossierRow[]>(api, `/v1/projects/${seg(slug)}/dossier`);

export const requestDossier = (
  api: Api,
  slug: string,
  options: { dates: string[]; references: string[] },
) =>
  read<DossierRow>(api, `/v1/projects/${seg(slug)}/dossier`, {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(options),
  });

/** Same-origin URL of a finished PDF; the API answers it as an attachment. */
export const dossierUrl = (slug: string, id: string) =>
  `/api/v1/projects/${seg(slug)}/dossier/${seg(id)}/download`;

export const listLibraryReferences = async (api: Api): Promise<ReferenceItem[]> =>
  (await read<{ id: string; title: string }[]>(api, '/v1/references')).map((r) => ({
    id: r.id,
    title: r.title,
  }));

export const listShares = (api: Api, slug: string) =>
  read<ShareRow[]>(api, `/v1/projects/${seg(slug)}/shares`);

export const createShare = (
  api: Api,
  slug: string,
  options: { label: string; expires_in_days: number },
) =>
  read<ShareCreated>(api, `/v1/projects/${seg(slug)}/shares`, {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(options),
  });

export const revokeShare = (api: Api, slug: string, id: string) =>
  read<ShareRow>(api, `/v1/projects/${seg(slug)}/shares/${seg(id)}`, { method: 'DELETE' });

export const shareFeedback = (api: Api, slug: string, id: string) =>
  read<ShareFeedbackRow[]>(api, `/v1/projects/${seg(slug)}/shares/${seg(id)}/feedback`);

// ── The client (no session) ──────────────────────────────────────────────────

export interface PublicShot {
  code: string;
  part: { order: number; name: string };
  what: string;
  site: string | null;
  has_frame: boolean;
  favorite: boolean;
  comment: string | null;
}

export interface PublicView {
  project: { title: string; subtitle: string | null; language: string };
  expires_at: string;
  shots: PublicShot[];
}

export type ShareErrorKind = 'not_found' | 'gone' | 'busy' | 'invalid' | 'failed';

export class ShareError extends Error {
  readonly kind: ShareErrorKind;
  constructor(kind: ShareErrorKind) {
    super(kind);
    this.name = 'ShareError';
    this.kind = kind;
  }
}

export function shareErrorKind(status: number): ShareErrorKind {
  if (status === 404) return 'not_found';
  if (status === 410) return 'gone';
  if (status === 429) return 'busy';
  if (status === 400 || status === 422) return 'invalid';
  return 'failed';
}

const publicBase = (token: string) => `/api/v1/share/${seg(token)}`;

async function publicCall<T>(
  token: string,
  path: string,
  init: RequestInit | undefined,
  doFetch: typeof fetch,
): Promise<T> {
  let response: Response;
  try {
    // No credentials: the token is the only thing that identifies the client.
    response = await doFetch(`${publicBase(token)}${path}`, {
      ...init,
      credentials: 'omit',
      referrerPolicy: 'no-referrer',
      headers: { accept: 'application/json', ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ShareError('failed');
  }
  if (!response.ok) throw new ShareError(shareErrorKind(response.status));
  return (await response.json()) as T;
}

export const fetchPublicView = (token: string, doFetch: typeof fetch = fetch) =>
  publicCall<PublicView>(token, '', undefined, doFetch);

export const markShot = (
  token: string,
  code: string,
  patch: { favorite?: boolean; comment?: string },
  doFetch: typeof fetch = fetch,
) =>
  publicCall<{ code: string; favorite: boolean; comment: string | null }>(
    token,
    `/shots/${seg(code)}`,
    { method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(patch) },
    doFetch,
  );

export const frameUrl = (token: string, code: string) => `${publicBase(token)}/frames/${seg(code)}`;

// ── Pure helpers ─────────────────────────────────────────────────────────────

/** The link the client opens, built in the browser from its own origin: no env var needed. */
export const shareLink = (origin: string, token: string) =>
  `${origin.replace(/\/+$/, '')}/c/${token}`;

export const isPendingExport = (status: string): boolean =>
  status === 'pending' || status === 'running';

export const shouldPollDossiers = (rows: DossierRow[]): boolean =>
  rows.some((row) => isPendingExport(row.status));

export const newestFirst = <T extends { created_at: string | null }>(rows: T[]): T[] =>
  [...rows].sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''));

/** Shots in order, grouped by part: [{part, shots}]. */
export function groupByPart(
  shots: PublicShot[],
): { part: PublicShot['part']; shots: PublicShot[] }[] {
  const groups: { part: PublicShot['part']; shots: PublicShot[] }[] = [];
  for (const shot of shots) {
    const last = groups.at(-1);
    if (last && last.part.order === shot.part.order) last.shots.push(shot);
    else groups.push({ part: shot.part, shots: [shot] });
  }
  return groups;
}

export const countFavorites = (shots: PublicShot[]): number =>
  shots.filter((shot) => shot.favorite).length;

/** Returns the shots with `patch` applied to one of them (the optimistic update). */
export function withMark(
  shots: PublicShot[],
  code: string,
  patch: { favorite?: boolean; comment?: string | null },
): PublicShot[] {
  return shots.map((shot) => (shot.code === code ? { ...shot, ...patch } : shot));
}

export const commentTooLong = (comment: string): boolean => comment.trim().length > MAX_COMMENT;
