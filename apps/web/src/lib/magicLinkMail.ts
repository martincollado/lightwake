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

const MAIL_LANGUAGES = ['es', 'en'];

/** A language the mails are written in, from a tag like `en-GB`; otherwise undefined. */
function supported(tag: string | undefined): string | undefined {
  const code = (tag ?? '').trim().toLowerCase().split(/[-;]/, 1)[0];
  return code && MAIL_LANGUAGES.includes(code) ? code : undefined;
}

/** The language this browser chose (the shared cookie first), else the first supported one in its
 * `Accept-Language`; "" when none is (the API then writes in the instance's default). */
export function mailLocale(headers: Headers | undefined | null): string {
  const cookies = headers?.get('cookie') ?? '';
  const read = (name: string) => {
    const raw = cookies
      .split(';')
      .map((part) => part.trim().split('='))
      .find(([key]) => key === name)?.[1];
    try {
      return raw === undefined ? undefined : decodeURIComponent(raw);
    } catch {
      return undefined;
    }
  };
  const chosen = supported(read(SHARED_LOCALE_COOKIE)) ?? supported(read(LOCALE_COOKIE));
  if (chosen) return chosen;
  for (const tag of (headers?.get('accept-language') ?? '').split(',')) {
    const code = supported(tag);
    if (code) return code;
  }
  return '';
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
  email: string,
  fetchImpl: Fetch = fetch,
  base: string = apiUrl(),
): Promise<Mail> {
  const minutes = Math.round(MAGIC_LINK_SECONDS / 60);
  try {
    const res = await fetchImpl(`${base}/internal/mail/magic-link`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ url, locale, minutes, email }),
      signal: AbortSignal.timeout(3000),
    });
    if (!res.ok) return fallback(url, minutes, `status ${res.status}`);
    const body = (await res.json()) as Partial<Mail>;
    if (typeof body.subject !== 'string' || typeof body.text !== 'string') {
      return fallback(url, minutes, 'unexpected answer');
    }
    return {
      subject: body.subject,
      text: body.text,
      ...(typeof body.html === 'string' ? { html: body.html } : {}),
    };
  } catch (error) {
    return fallback(url, minutes, error instanceof Error ? error.name : 'error');
  }
}

/** The plain mail, saying why in the log (never the link: it is a login token). */
function fallback(url: string, minutes: number, why: string): Mail {
  console.warn(`sign-in mail: the API did not render it (${why}); sending the plain link`);
  return plainMail(url, minutes);
}
