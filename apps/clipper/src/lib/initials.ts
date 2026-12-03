// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The letters of the account button: `Martina Quiroga` -> `MQ`, `Ana María López` -> `AL`, a single
 * name gives one letter, nothing gives an empty string (the caller shows the person icon instead).
 */
export function initials(name: string, locale: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const picked = words.length > 1 ? [words[0], words[words.length - 1]] : words;
  return picked.map((w) => (Array.from(w ?? '')[0] ?? '').toLocaleUpperCase(locale)).join('');
}
