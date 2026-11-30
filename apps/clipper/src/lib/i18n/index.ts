// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Own typed catalogue, like apps/web (ADR-021): a message is an object lookup and a locale that is
// short a key is a build error. The manifest's own strings live in public/_locales.

import { en } from './en';
import { es, type Messages } from './es';

export type { Messages };

export const LOCALES = ['es', 'en'] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = 'es';

const CATALOGUE: Record<Locale, Messages> = { es, en };

/** `es-ES` -> `es`; anything unsupported falls back to Spanish. */
export function detectLocale(language: string | null | undefined): Locale {
  const base = (language ?? '').toLowerCase().split('-')[0];
  return (LOCALES as readonly string[]).includes(base ?? '') ? (base as Locale) : DEFAULT_LOCALE;
}

export function getMessages(
  locale: Locale = detectLocale(globalThis.navigator?.language),
): Messages {
  return CATALOGUE[locale];
}

/** `fmt('Saved to {project}', { project: 'x' })`. */
export function fmt(template: string, vars: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (whole, key: string) =>
    key in vars ? String(vars[key]) : whole,
  );
}

export function shortcutLabel(platform: string, locale: Locale): string {
  if (/mac|iphone|ipad/i.test(platform)) return '⌘⇧S';
  return locale === 'es' ? 'Ctrl+Mayús+S' : 'Ctrl+Shift+S';
}
