// SPDX-License-Identifier: AGPL-3.0-or-later
//
// The capture contract of ADR-044: `GET /v1/captures/targets`, `POST /v1/captures`, `GET
// /v1/captures/me` (the name for the account button) and `DELETE /v1/captures/{reference}` (undo
// a capture just made), reached through the public origin as `/api/v1/captures`.

import { type Auth, NotConnectedError } from './auth';
import { API_PREFIX, LIMITS, UPLOAD_MIMES } from './config';
import type { FetchLike } from './oauth';

/** An error of the capture API. `code` is the stable `problem+json` code when there is one. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly retryAfter: number | null = null,
  ) {
    super(`${status} ${code}`);
    this.name = 'ApiError';
  }
}

export interface TargetProject {
  id: string;
  slug: string;
  title: string;
  kind: string;
}

export interface TargetShot {
  id: string;
  code: string;
  part: string;
  label: string;
}

export interface Targets {
  inbox: boolean;
  projects: TargetProject[];
  shots: TargetShot[];
}

export interface Me {
  name: string | null;
}

export interface CaptureInput {
  url?: string | null;
  title?: string | null;
  selection?: string | null;
  note?: string | null;
  image?: Blob | null;
  projectId?: string | null;
  shotId?: string | null;
  idempotencyKey: string;
}

export interface CaptureResult {
  outcome: 'created' | 'existing' | 'replayed';
  rerouted: boolean;
  destination: {
    kind: 'inbox' | 'project' | 'shot';
    project_id: string | null;
    shot_id: string | null;
  };
  reference: { id: string; title: string | null; mime: string };
  needs_review: string[];
}

const EXTENSIONS: Record<string, string> = {
  'image/jpeg': 'jpg',
  'image/png': 'png',
  'image/webp': 'webp',
};

function clamp(text: string | null | undefined, max: number): string | null {
  const value = (text ?? '').trim();
  return value ? value.slice(0, max) : null;
}

/** The multipart body for `POST /v1/captures`, with the ADR limits applied. */
export function buildCaptureForm(input: CaptureInput): FormData {
  const form = new FormData();
  form.set('client', 'extension');
  // A capture whose destination vanished must not silently land somewhere else.
  form.set('on_target_missing', 'fail');
  const url = (input.url ?? '').trim();
  if (url) {
    if (url.length > LIMITS.url) throw new ApiError(0, 'url_too_long');
    form.set('url', url);
  }
  const fields: [string, string | null][] = [
    ['title', clamp(input.title, LIMITS.title)],
    ['selection', clamp(input.selection, LIMITS.selection)],
    ['note', clamp(input.note, LIMITS.note)],
  ];
  for (const [name, value] of fields) if (value) form.set(name, value);
  if (input.projectId) form.set('project_id', input.projectId);
  if (input.shotId) form.set('shot_id', input.shotId);
  if (input.image) {
    if (input.image.size > LIMITS.imageBytes) throw new ApiError(413, 'too_large');
    const mime = input.image.type;
    if (!(UPLOAD_MIMES as readonly string[]).includes(mime)) {
      throw new ApiError(0, 'unsupported_image');
    }
    form.set('file', input.image, `capture.${EXTENSIONS[mime]}`);
  }
  return form;
}

/** Two attempts with the same fingerprint may share an Idempotency-Key; a changed payload may not
 * (the server answers 409 to the same key with another body). */
export function payloadFingerprint(input: Omit<CaptureInput, 'idempotencyKey'>): string {
  return JSON.stringify([
    input.url ?? '',
    input.title ?? '',
    input.selection ?? '',
    input.note ?? '',
    input.projectId ?? '',
    input.shotId ?? '',
    input.image ? [input.image.type, input.image.size] : null,
  ]);
}

export interface ApiDeps {
  auth: Pick<Auth, 'accessToken'>;
  fetch: FetchLike;
}

export class Api {
  constructor(private readonly deps: ApiDeps) {}

  targets(projectId?: string): Promise<Targets> {
    const query = projectId ? `?project=${encodeURIComponent(projectId)}` : '';
    return this.request<Targets>('GET', `/v1/captures/targets${query}`);
  }

  /** The person's display name. An instance older than the endpoint answers 404: no name. */
  async me(): Promise<Me> {
    try {
      return await this.request<Me>('GET', '/v1/captures/me');
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return { name: null };
      throw error;
    }
  }

  /**
   * Takes back a capture this person has just created. The service's own 404 (`not_found`: no
   * capture of theirs made it, so it is already gone) counts as undone; a bare 404 is an instance
   * without the route, and nothing was undone.
   */
  async undo(referenceId: string): Promise<null> {
    try {
      await this.request<null>('DELETE', `/v1/captures/${encodeURIComponent(referenceId)}`);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404 && error.code === 'not_found') {
        return null;
      }
      // 409: past the undo window, the reference has to be removed from the library
      if (error instanceof ApiError && error.status === 409)
        throw new ApiError(409, 'undo_expired');
      throw error;
    }
    return null;
  }

  capture(input: CaptureInput): Promise<CaptureResult> {
    return this.request<CaptureResult>('POST', '/v1/captures', buildCaptureForm(input), {
      'Idempotency-Key': input.idempotencyKey,
    });
  }

  /**
   * One 401 is answered by renewing the token once and repeating the request (ADR-044 section 5);
   * a second 401 means the grant is gone. Nothing else is retried here: 403, 409, 410, 413 and 422
   * do not change by asking again, and the person decides about network errors and 5xx (the same
   * Idempotency-Key makes pressing Save again safe).
   */
  private async request<T>(
    method: string,
    path: string,
    body?: FormData,
    headers: Record<string, string> = {},
  ): Promise<T> {
    let forced = false;
    for (;;) {
      const { token, instance } = await this.deps.auth.accessToken(forced);
      let res: Response;
      try {
        res = await this.deps.fetch(`${instance}${API_PREFIX}${path}`, {
          method,
          headers: { Authorization: `Bearer ${token}`, Accept: 'application/json', ...headers },
          body,
          cache: 'no-store',
        });
      } catch {
        throw new ApiError(0, 'network');
      }
      if (res.status === 401) {
        if (forced) throw new NotConnectedError();
        forced = true;
        continue;
      }
      if (res.status === 204) return null as T;
      if (res.ok) return (await res.json()) as T;
      throw await toApiError(res);
    }
  }
}

async function toApiError(res: Response): Promise<ApiError> {
  const body = (await res.json().catch(() => null)) as { code?: unknown } | null;
  const retry = Number.parseInt(res.headers.get('Retry-After') ?? '', 10);
  const code = typeof body?.code === 'string' ? body.code : `http_${res.status}`;
  return new ApiError(res.status, code, Number.isFinite(retry) ? retry : null);
}
