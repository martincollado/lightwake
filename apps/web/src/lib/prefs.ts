// SPDX-License-Identifier: AGPL-3.0-or-later
// Language and theme preferences: cookies first (no flash, works signed out), the account second.
import type { ThemePref } from './types.ts';

export const LOCALE_COOKIE = 'rd_lang';
/** The same choice on the domain the landing and the studio share, when there is one. */
export const SHARED_LOCALE_COOKIE = 'rd_lang_all';
export const THEME_COOKIE = 'rd_theme';
export const COOKIE_MAX_AGE = 60 * 60 * 24 * 365;

export const THEMES = ['dark', 'light', 'system'] as const;

export function isThemePref(value: unknown): value is ThemePref {
  return typeof value === 'string' && (THEMES as readonly string[]).includes(value);
}

/** Dark is the default (DESIGN.md §12). */
export function parseTheme(value: unknown): ThemePref {
  return isThemePref(value) ? value : 'dark';
}

/** Value for `<html data-theme>` as rendered by the server; `system` resolves in the browser. */
export function serverTheme(pref: ThemePref): 'dark' | 'light' {
  return pref === 'light' ? 'light' : 'dark';
}

/** Better Auth's session cookie (`better-auth.session_token`, `__Secure-` prefixed over HTTPS). */
export function hasSessionCookie(cookieHeader: string | null | undefined): boolean {
  return (
    !!cookieHeader && /(?:^|[;\s])(?:__Secure-)?better-auth\.session_token=/.test(cookieHeader)
  );
}

/**
 * Whether a request is worth one account lookup to learn the language: no explicit locale cookie
 * (it always wins) and a session. Keeps anonymous requests free of any API call.
 */
export function wantsAccountLanguage(input: {
  localeCookie?: string | null;
  hasSession: boolean;
}): boolean {
  if (input.localeCookie === 'es' || input.localeCookie === 'en') return false;
  return input.hasSession;
}
