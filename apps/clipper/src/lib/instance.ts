// SPDX-License-Identifier: AGPL-3.0-or-later

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]']);

/**
 * The origin of a Lightwake instance from what a person typed, or null. Only https, or http on a
 * loopback host (a development instance): a token must never travel in clear over a network.
 * A path, query, fragment or credentials are rejected rather than silently dropped, so the field
 * never shows one address and talks to another.
 */
export function normalizeInstance(input: string): string | null {
  let text = input.trim();
  if (!text) return null;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) text = `https://${text}`;
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return null;
  }
  if (url.username || url.password || url.search || url.hash) return null;
  if (url.pathname !== '/') return null;
  const local = LOCAL_HOSTS.has(url.hostname);
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && local)) return null;
  return url.origin;
}

/** `https://studio.lightwake.app` -> `studio.lightwake.app`, for display. */
export function instanceHost(origin: string): string {
  try {
    return new URL(origin).host;
  } catch {
    return origin;
  }
}

/**
 * The match pattern that `permissions.request` takes for an origin. Without the port: a match
 * pattern with no port covers every port, and Firefox refuses a pattern with one (`http://
 * localhost:8790/*` is "not declared in the manifest", which only lists port-less patterns).
 */
export function originPattern(origin: string): string {
  const url = new URL(origin);
  return `${url.protocol}//${url.hostname}/*`;
}
