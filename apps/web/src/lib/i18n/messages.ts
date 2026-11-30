// SPDX-License-Identifier: AGPL-3.0-or-later
import type { es } from './es';

/**
 * The shape of the catalogue is the Spanish source file. `CATALOGUE` in index.ts is a
 * `Record<Locale, Messages>`, so a locale that is short a key does not compile
 * (`pnpm astro check` names the key and the language).
 */
export type Messages = typeof es;

/** A pair of plural forms ("one" and "other"), as `Intl.PluralRules` categories. */
export interface PluralForms {
  one: string;
  other: string;
}
