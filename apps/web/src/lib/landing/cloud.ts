// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · the Cloud service, called from the server (`CLOUD_URL`). The landing host serves no
// `/cloud/*` path of its own, so the page reads the public catalogue and forwards the waitlist here.
// With no `CLOUD_URL` there is no plans service: no prices, no waitlist (docs/configuration.md).
import { type ConfirmOutcome, confirmOutcome, type JoinOutcome, joinOutcome } from './waitlist.ts';

type FetchFn = typeof fetch;

const TIMEOUT_MS = 2500;
// A join with a Turnstile token waits for the service to ask Cloudflare first.
const CHECKED_TIMEOUT_MS = 6000;
const FRESH_MS = 5 * 60_000;
const RETRY_MS = 30_000;

let cached: { base: string; at: number; body: unknown | null } | null = null;
let loading: { base: string; request: Promise<unknown | null> } | null = null;

/** One line in the server log: the path and what went wrong, never a body or an address. */
function warn(path: string, what: string | number): void {
  console.warn(`[landing] plans service ${path}: ${what}`);
}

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
  // One refresh at a time: requests that arrive meanwhile share it, so answers cannot cross.
  if (loading && loading.base === base) return loading.request;
  const request = (async () => {
    let body: unknown | null = null;
    try {
      const response = await fetchFn(`${base}/cloud/plans`, {
        headers: { accept: 'application/json' },
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
      if (response.ok) body = await response.json();
      else warn('/cloud/plans', response.status);
    } catch (error) {
      warn('/cloud/plans', error instanceof Error ? error.name : 'unreachable');
      body = null;
    }
    cached = { base, at: now(), body };
    return body;
  })();
  loading = { base, request };
  try {
    return await request;
  } finally {
    if (loading?.request === request) loading = null;
  }
}

/** For tests. */
export function forgetCatalogue(): void {
  cached = null;
  loading = null;
}

async function post(
  base: string,
  path: string,
  body: unknown,
  headers: Record<string, string>,
  fetchFn: FetchFn,
  timeoutMs = TIMEOUT_MS,
): Promise<number> {
  try {
    const response = await fetchFn(`${base}${path}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', accept: 'application/json', ...headers },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (response.status >= 500 || response.status === 404) warn(path, response.status);
    return response.status;
  } catch (error) {
    warn(path, error instanceof Error ? error.name : 'unreachable');
    return 0;
  }
}

/**
 * Asks the service to add an address. `forwardedFor` is the proxy chain, for its per-visitor limit;
 * `turnstileToken` and `connectingIp` are what the service needs to verify the human check.
 */
export async function joinWaitlist(
  base: string | null,
  input: {
    email: string;
    locale: string;
    forwardedFor?: string | null;
    turnstileToken?: string | null;
    connectingIp?: string | null;
  },
  fetchFn: FetchFn = fetch,
): Promise<JoinOutcome> {
  if (!base) return 'unavailable';
  const headers: Record<string, string> = {
    ...(input.forwardedFor ? { 'x-forwarded-for': input.forwardedFor } : {}),
    ...(input.connectingIp ? { 'cf-connecting-ip': input.connectingIp } : {}),
  };
  const token = input.turnstileToken;
  return joinOutcome(
    await post(
      base,
      '/cloud/waitlist',
      {
        email: input.email,
        locale: input.locale,
        source: 'landing',
        ...(token ? { turnstile_token: token } : {}),
      },
      headers,
      fetchFn,
      token ? CHECKED_TIMEOUT_MS : TIMEOUT_MS,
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
