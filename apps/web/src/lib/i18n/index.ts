// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Own typed catalogue (ADR-021): no i18n library. A message is an object lookup, and a locale
 * that is short a key is a build error. Relative imports carry the `.ts` extension so the
 * node test runner can load this file without the bundler.
 */
import { en } from './en.ts';
import { es } from './es.ts';
import type { Messages, PluralForms } from './messages.ts';

export type { Messages, PluralForms };

export const LOCALES = ['es', 'en'] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = 'es';

/** Endonyms: a language picker is the one place names do not follow the page language. */
export const LOCALE_NAMES: Record<Locale, string> = { es: 'Español', en: 'English' };

export const CATALOGUE: Record<Locale, Messages> = { es, en };

export function isLocale(value: unknown): value is Locale {
  return typeof value === 'string' && (LOCALES as readonly string[]).includes(value);
}

/** The best supported locale for an `Accept-Language` header, or null. */
export function negotiateLocale(header: string | null | undefined): Locale | null {
  if (!header) return null;
  const ranked = header
    .split(',')
    .map((part, index) => {
      const [tag = '', ...params] = part.trim().split(';');
      const q = params.map((p) => p.trim()).find((p) => p.startsWith('q='));
      const weight = q ? Number.parseFloat(q.slice(2)) : 1;
      return { tag: tag.toLowerCase(), weight: Number.isNaN(weight) ? 0 : weight, index };
    })
    .filter((entry) => entry.tag && entry.weight > 0)
    .sort((a, b) => b.weight - a.weight || a.index - b.index);
  for (const { tag } of ranked) {
    const base = tag.split('-')[0];
    if (isLocale(base)) return base;
  }
  return null;
}

/** Locale priority: explicit user preference (cookie, then account), then the browser, then Spanish. */
export function resolveLocale(input: {
  cookie?: string | null;
  account?: string | null;
  acceptLanguage?: string | null;
}): Locale {
  if (isLocale(input.cookie)) return input.cookie;
  if (isLocale(input.account)) return input.account;
  return negotiateLocale(input.acceptLanguage) ?? DEFAULT_LOCALE;
}

export function getMessages(locale: Locale): Messages {
  return CATALOGUE[locale];
}

/** Replaces `{name}` placeholders. A missing variable is left visible so it is noticed. */
export function fmt(template: string, vars: Record<string, string | number> = {}): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in vars ? String(vars[key]) : match,
  );
}

/** Picks the plural form for `n` in the locale and fills `{n}` (plus any extra variables). */
export function plural(
  locale: Locale,
  forms: PluralForms,
  n: number,
  vars: Record<string, string | number> = {},
): string {
  const category = new Intl.PluralRules(locale).select(n);
  const template = category === 'one' ? forms.one : forms.other;
  return fmt(template, { n: formatInt(locale, n), ...vars });
}

function formatInt(locale: Locale, n: number): string {
  return new Intl.NumberFormat(locale).format(n);
}

/** All dotted key paths of a catalogue object, used by the completeness test. */
export function keyPaths(value: unknown, prefix = ''): string[] {
  if (typeof value !== 'object' || value === null) return [prefix];
  return Object.entries(value as Record<string, unknown>)
    .flatMap(([key, child]) => keyPaths(child, prefix ? `${prefix}.${key}` : key))
    .sort();
}
