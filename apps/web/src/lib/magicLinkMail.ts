// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The sign-in mail (Better Auth's magic link). The API renders it with the template every other
 * Lightwake mail uses (`/internal/mail/magic-link`, lightwake_domain.mail_templates), in the reader's
 * language; this app still sends it, behind its own guards. Signing in must never depend on the
 * template: if the API does not answer in time, the plain mail (the link and its lifetime) goes.
 */
import { apiUrl } from './config.ts';
import { LOCALE_COOKIE, SHARED_LOCALE_COOKIE } from './prefs.ts';

/** How long a link works (Better Auth's `expiresIn`, in seconds) and what the mail says. */
export const MAGIC_LINK_SECONDS = 5 * 60;

export interface Mail {
  subject: string;
  text: string;
  html?: string;
}

type Fetch = typeof fetch;

/** The language this browser chose (the shared cookie first), else its `Accept-Language`. */
export function mailLocale(headers: Headers | undefined | null): string {
  const cookies = headers?.get('cookie') ?? '';
  const read = (name: string) =>
    cookies
      .split(';')
      .map((part) => part.trim().split('='))
      .find(([key]) => key === name)?.[1];
  const chosen = read(SHARED_LOCALE_COOKIE) ?? read(LOCALE_COOKIE);
  if (chosen) return decodeURIComponent(chosen);
  return (headers?.get('accept-language') ?? '').split(',')[0]?.trim() ?? '';
}

/** The plain mail, for when the API cannot render the designed one. */
export function plainMail(url: string, minutes: number): Mail {
  return {
    subject: 'Lightwake',
    text: `${url}\n\n${minutes} min`,
  };
}

export async function magicLinkMail(
  url: string,
  locale: string,
  fetchImpl: Fetch = fetch,
  base: string = apiUrl(),
): Promise<Mail> {
  const minutes = Math.round(MAGIC_LINK_SECONDS / 60);
  try {
    const res = await fetchImpl(`${base}/internal/mail/magic-link`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ url, locale, minutes }),
      signal: AbortSignal.timeout(3000),
    });
    if (!res.ok) return plainMail(url, minutes);
    const body = (await res.json()) as Partial<Mail>;
    if (typeof body.subject !== 'string' || typeof body.text !== 'string') {
      return plainMail(url, minutes);
    }
    return {
      subject: body.subject,
      text: body.text,
      ...(typeof body.html === 'string' ? { html: body.html } : {}),
    };
  } catch {
    return plainMail(url, minutes);
  }
}
