// SPDX-License-Identifier: AGPL-3.0-or-later
// Saves the language/theme choice: a cookie right away (no flash), and PATCH /v1/me when signed in.
import type { APIRoute } from 'astro';
import { isLocale } from '../../lib/i18n/index.ts';
import { saveLocale } from '../../lib/localeCookie.ts';
import { COOKIE_MAX_AGE, isThemePref, THEME_COOKIE } from '../../lib/prefs.ts';
import { serverApi } from '../../lib/server-api.ts';

export const prerender = false;

export const POST: APIRoute = async ({ request, cookies }) => {
  let body: { locale?: unknown; theme?: unknown };
  try {
    body = (await request.json()) as typeof body;
  } catch {
    return new Response(null, { status: 400 });
  }
  const options = {
    path: '/',
    maxAge: COOKIE_MAX_AGE,
    sameSite: 'lax' as const,
    httpOnly: false,
    secure: new URL(request.url).protocol === 'https:',
  };
  const patch: { language?: string; theme?: string } = {};
  if (isLocale(body.locale)) {
    saveLocale(cookies, body.locale, options.secure);
    patch.language = body.locale;
  }
  if (isThemePref(body.theme)) {
    cookies.set(THEME_COOKIE, body.theme, options);
    patch.theme = body.theme;
  }
  if (Object.keys(patch).length > 0) {
    // Best effort (401 when signed out): the cookie is the source for this browser even if the API is down.
    await serverApi(request)
      .updateMe(patch)
      .catch(() => undefined);
  }
  return new Response(null, { status: 204 });
};
