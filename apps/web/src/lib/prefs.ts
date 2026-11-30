// SPDX-License-Identifier: AGPL-3.0-or-later
// Language and theme preferences: cookies first (no flash, works signed out), the account second.
import type { ThemePref } from './types.ts';

export const LOCALE_COOKIE = 'rd_lang';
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
