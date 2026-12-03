// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The letters of the account button: `Martina Quiroga` -> `MQ`, `Ana María López` -> `AL`, a single
 * name gives one letter, nothing gives an empty string (the caller shows the person icon instead).
 * Only letters and digits count: `Pruebas (agentes)` -> `PA`, and a word with neither is skipped.
 */
export function initials(name: string, locale: string): string {
  const firsts = name
    .trim()
    .split(/\s+/)
    .map((w) => w.match(/[\p{L}\p{N}]/u)?.[0] ?? '')
    .filter(Boolean);
  const picked = firsts.length > 1 ? [firsts[0], firsts[firsts.length - 1]] : firsts;
  return picked.map((c) => (c ?? '').toLocaleUpperCase(locale)).join('');
}
