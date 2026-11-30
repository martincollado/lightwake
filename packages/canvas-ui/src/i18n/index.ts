// SPDX-License-Identifier: AGPL-3.0-or-later
import { en } from "./en";
import { es } from "./es";
import type { Messages } from "./messages";

export type Locale = "es" | "en";
export const catalogues: Record<Locale, Messages> = { es, en };

export function defaultMessages(locale: Locale): Messages {
  return catalogues[locale] ?? en;
}

/** Replaces `{name}` placeholders. */
export function format(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? `{${key}}`));
}

/** Flattens a catalogue to dotted keys (used by the parity test). */
export function flattenKeys(obj: object, prefix = ""): string[] {
  return Object.entries(obj).flatMap(([k, v]) =>
    typeof v === "object" && v !== null ? flattenKeys(v, `${prefix}${k}.`) : [`${prefix}${k}`],
  );
}

export type { Messages };
export { en, es };
