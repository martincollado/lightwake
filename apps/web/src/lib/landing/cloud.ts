// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · the Cloud service, called from the server (`CLOUD_URL`). The landing host serves no
// `/cloud/*` path of its own, so the page reads the public catalogue and forwards the waitlist here.
// With no `CLOUD_URL` there is no plans service: no prices, no waitlist (docs/configuration.md).
import { type ConfirmOutcome, confirmOutcome, type JoinOutcome, joinOutcome } from './waitlist.ts';

type FetchFn = typeof fetch;

const TIMEOUT_MS = 2500;
const FRESH_MS = 5 * 60_000;
const RETRY_MS = 30_000;

let cached: { base: string; at: number; body: unknown | null } | null = null;

/** The public catalogue (`GET /cloud/plans`) as sent, or null. Kept a few minutes; a failure, less. */
export async function fetchCatalogue(
  base: string | null,
  fetchFn: FetchFn = fetch,
  now: () => number = Date.now,
): Promise<unknown | null> {
  if (!base) return null;
  if (cached && cached.base === base) {
    const age = now() - cached.at;
    if (age < (cached.body === null ? RETRY_MS : FRESH_MS)) return cached.body;
  }
  let body: unknown | null = null;
  try {
    const response = await fetchFn(`${base}/cloud/plans`, {
      headers: { accept: 'application/json' },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (response.ok) body = await response.json();
  } catch {
    body = null;
  }
  cached = { base, at: now(), body };
  return body;
}

/** For tests. */
export function forgetCatalogue(): void {
  cached = null;
}

async function post(
  base: string,
  path: string,
  body: unknown,
  headers: Record<string, string>,
  fetchFn: FetchFn,
): Promise<number> {
  try {
    const response = await fetchFn(`${base}${path}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', accept: 'application/json', ...headers },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    return response.status;
  } catch {
    return 0;
  }
}

/** Asks the service to add an address. `forwardedFor` is the proxy chain, for its per-visitor limit. */
export async function joinWaitlist(
  base: string | null,
  input: { email: string; locale: string; forwardedFor?: string | null },
  fetchFn: FetchFn = fetch,
): Promise<JoinOutcome> {
  if (!base) return 'unavailable';
  const headers: Record<string, string> = input.forwardedFor
    ? { 'x-forwarded-for': input.forwardedFor }
    : {};
  return joinOutcome(
    await post(
      base,
      '/cloud/waitlist',
      { email: input.email, locale: input.locale, source: 'landing' },
      headers,
      fetchFn,
    ),
  );
}

export async function confirmWaitlist(
  base: string | null,
  token: string,
  fetchFn: FetchFn = fetch,
): Promise<ConfirmOutcome> {
  if (!base) return 'unavailable';
  return confirmOutcome(await post(base, '/cloud/waitlist/confirm', { token }, {}, fetchFn));
}
