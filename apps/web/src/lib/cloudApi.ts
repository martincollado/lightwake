// SPDX-License-Identifier: AGPL-3.0-or-later
// Calls to the Cloud service, which answers on the same public origin under /cloud and /billing and
// reads the session cookie. Several workspaces per person need the workspace header on every call.
import { CloudError, cloudHeaders, type Interval, safeRedirect } from './billing.ts';

type FetchFn = typeof fetch;

export async function cloudRequest<T>(
  path: string,
  workspaceId: string,
  init: { method?: 'GET' | 'POST'; body?: unknown; signal?: AbortSignal } = {},
  fetchFn: FetchFn = (input, options) => fetch(input, options),
): Promise<T> {
  const hasBody = init.body !== undefined;
  const response = await fetchFn(path, {
    method: init.method ?? 'GET',
    credentials: 'same-origin',
    headers: cloudHeaders(workspaceId, hasBody),
    ...(hasBody ? { body: JSON.stringify(init.body) } : {}),
    ...(init.signal ? { signal: init.signal } : {}),
  });
  if (!response.ok) throw new CloudError(response.status);
  return (await response.json()) as T;
}

/** A checkout or portal call: the address Stripe wants the browser sent to. */
export async function cloudUrl(
  path: string,
  workspaceId: string,
  body?: unknown,
  fetchFn?: FetchFn,
): Promise<string> {
  const out = await cloudRequest<{ url?: unknown }>(
    path,
    workspaceId,
    { method: 'POST', body },
    fetchFn,
  );
  const url = safeRedirect(out.url);
  if (!url) throw new CloudError(502);
  return url;
}

export const subscriptionCheckout = (workspaceId: string, plan: string, interval: Interval) =>
  cloudUrl('/billing/checkout/subscription', workspaceId, { plan, interval, seat_units: 0 });

export const creditsCheckout = (workspaceId: string, pack: string) =>
  cloudUrl('/billing/checkout/credits', workspaceId, { pack, quantity: 1 });

export const portalUrl = (workspaceId: string) => cloudUrl('/billing/portal', workspaceId);
