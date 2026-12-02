// SPDX-License-Identifier: AGPL-3.0-or-later
// The language cookie. With a landing host (ADR-050) the landing and the studio are two hosts of one
// domain, and a choice made on one holds on the other: the cookie then lives on that domain, under
// its own name so a copy left on a single host never wins over it.
import type { AstroCookies } from 'astro';
import { authBaseUrl, landingHost } from './config.ts';
import type { Locale } from './i18n/index.ts';
import { sharedDomain } from './landingHost.ts';
import { COOKIE_MAX_AGE, LOCALE_COOKIE, SHARED_LOCALE_COOKIE } from './prefs.ts';

/** The language this browser chose, if it did. The shared cookie counts only where one is kept. */
export function localeCookie(cookies: AstroCookies): string | undefined {
  const shared = sharedDomain(landingHost(), authBaseUrl())
    ? cookies.get(SHARED_LOCALE_COOKIE)?.value
    : undefined;
  return shared ?? cookies.get(LOCALE_COOKIE)?.value;
}

/** The language as `saveLocale` left it: what a new choice is compared with. */
export function savedLocale(cookies: AstroCookies): string | undefined {
  const name = sharedDomain(landingHost(), authBaseUrl()) ? SHARED_LOCALE_COOKIE : LOCALE_COOKIE;
  return cookies.get(name)?.value;
}

/** Remembers the language for the next visit, on every host of the instance. */
export function saveLocale(cookies: AstroCookies, locale: Locale, secure: boolean): void {
  const options = {
    path: '/',
    maxAge: COOKIE_MAX_AGE,
    sameSite: 'lax' as const,
    httpOnly: false,
    secure,
  };
  const domain = sharedDomain(landingHost(), authBaseUrl());
  if (!domain) {
    cookies.set(LOCALE_COOKIE, locale, options);
    return;
  }
  cookies.set(SHARED_LOCALE_COOKIE, locale, { ...options, domain });
  if (cookies.get(LOCALE_COOKIE)) cookies.delete(LOCALE_COOKIE, { path: '/' });
}
