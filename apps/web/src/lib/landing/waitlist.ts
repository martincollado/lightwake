// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · waitlist: the pure parts of `/lista-de-espera`. The list itself (storage, rate limit,
// the confirmation mail) belongs to the Cloud service; the base only forwards and words the answer.
//
// Contract with the service (ADR-050):
//   POST {CLOUD_URL}/cloud/waitlist          {"email", "locale", "source"}
//     202 accepted (also for an address already on the list: nothing is revealed)
//     403 the human check failed · 422 not an address · 429 too many attempts · else: unavailable
//   With Turnstile on, the body also carries "turnstile_token" and the request CF-Connecting-IP.
//   The service verifies it: the token is single use and its route is public too.
//   POST {CLOUD_URL}/cloud/waitlist/confirm  {"token"}
//     200 confirmed (also when it already was) · 404/410 unknown, used or expired link

export type JoinOutcome = 'sent' | 'invalid' | 'unverified' | 'rate_limited' | 'unavailable';
export type ConfirmOutcome = 'confirmed' | 'expired' | 'unavailable';

const EMAIL = /^[^\s@<>()",;:\\]+@[^\s@<>()",;:\\]+\.[^\s@<>()",;:\\.]{2,}$/;

/** A trimmed address that looks like one (the service decides for good), or null. */
export function cleanEmail(raw: unknown): string | null {
  if (typeof raw !== 'string') return null;
  const email = raw.trim();
  return email.length <= 254 && EMAIL.test(email) ? email : null;
}

/** A confirmation token as the service mints them: URL-safe, bounded. */
export function cleanToken(raw: unknown): string | null {
  return typeof raw === 'string' && /^[A-Za-z0-9_-]{16,256}$/.test(raw) ? raw : null;
}

/** A Turnstile token as the widget gives it (the service verifies it), or null. */
export function cleanTurnstileToken(raw: unknown): string | null {
  return typeof raw === 'string' && raw.length > 0 && raw.length <= 2048 ? raw : null;
}

export function joinOutcome(status: number): JoinOutcome {
  if (status >= 200 && status < 300) return 'sent';
  if (status === 400 || status === 422) return 'invalid';
  if (status === 403) return 'unverified';
  if (status === 429) return 'rate_limited';
  return 'unavailable';
}

export function confirmOutcome(status: number): ConfirmOutcome {
  if (status >= 200 && status < 300) return 'confirmed';
  if (status === 400 || status === 404 || status === 410 || status === 422) return 'expired';
  return 'unavailable';
}

/** The HTTP status the landing answers a join with. */
export const JOIN_STATUS: Record<JoinOutcome, number> = {
  sent: 202,
  invalid: 422,
  unverified: 403,
  rate_limited: 429,
  unavailable: 503,
};

export const isJoinOutcome = (value: unknown): value is JoinOutcome =>
  typeof value === 'string' && Object.hasOwn(JOIN_STATUS, value);

/**
 * The body of a request as text, or null when it is longer than `max` bytes. It stops reading at
 * the limit, so a caller cannot make the server hold a body it will refuse anyway.
 */
export async function readCapped(request: Request, max: number): Promise<string | null> {
  if (Number(request.headers.get('content-length') ?? 0) > max) return null;
  const reader = request.body?.getReader();
  if (!reader) return '';
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > max) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return new TextDecoder().decode(bytes);
}
