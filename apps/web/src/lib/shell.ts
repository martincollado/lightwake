// SPDX-License-Identifier: AGPL-3.0-or-later
import { shellEn } from './i18n/shell.en.ts';
import { shellEs } from './i18n/shell.es.ts';
import type { NavKey } from './nav.ts';

export type ShellCopy = typeof shellEs;
export const SHELL: Record<'es' | 'en', ShellCopy> = { es: shellEs, en: shellEn };
export const shellCopy = (locale: 'es' | 'en'): ShellCopy => SHELL[locale];

/** Label of a nav item: the catalogue's `nav` block, plus `delivery` from the shell copy. */
export function navLabel(key: NavKey, nav: Record<string, string>, shell: ShellCopy): string {
  return key === 'delivery' ? shell.delivery : (nav[key] ?? key);
}
