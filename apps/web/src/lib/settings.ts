// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure logic of the settings page (E20): text <-> lists, the sun-limit rule, caps and the
// "connect Claude Code" command. No React here so it is tested on its own.
import type { WorkspaceSettings } from './types.ts';

export type SunLimits = WorkspaceSettings['sun'];

export const SUN_DEFAULTS: SunLimits = { night: -6, blue: -4, golden: 6, low: 10 };
export const SUN_ORDER = ['night', 'blue', 'golden', 'low'] as const;
export const SUN_MIN = -30;
export const SUN_MAX = 60;

/** One line per row; blanks and repeats are dropped, like the API does. */
export function linesFromText(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (line && !out.includes(line)) out.push(line);
  }
  return out;
}

export const textFromLines = (lines: string[]): string => lines.join('\n');

/** Accepts a comma as decimal separator. Null when the text is not a finite number. */
export function parseNumber(text: string): number | null {
  const clean = text.trim().replace(',', '.');
  if (clean === '') return null;
  const value = Number(clean);
  return Number.isFinite(value) ? value : null;
}

export type SunProblem = 'invalid' | 'range' | 'order';

/** What is wrong with the four limits, if anything (the API enforces the same rules). */
export function sunProblem(values: Record<keyof SunLimits, number | null>): SunProblem | null {
  const list = SUN_ORDER.map((key) => values[key]);
  if (list.some((v) => v === null)) return 'invalid';
  const nums = list as number[];
  if (nums.some((v) => v < SUN_MIN || v > SUN_MAX)) return 'range';
  for (let i = 1; i < nums.length; i++) {
    if ((nums[i] as number) <= (nums[i - 1] as number)) return 'order';
  }
  return null;
}

export const CAPS_DEFAULT_KEY = 'default';

/** Empty text means "no cap of its own" (the key is left out). 'invalid' when not a whole number. */
export function parseCap(text: string): number | null | 'invalid' {
  const clean = text.trim();
  if (clean === '') return null;
  if (!/^\d{1,6}$/.test(clean)) return 'invalid';
  return Number(clean);
}

export const PRICE_MAX = 10_000;

/**
 * The model's price per million tokens from the two text fields. Both empty clears it (null); a
 * pair of numbers from 0 to `PRICE_MAX` is `[input, output]`; anything else is `'invalid'` (one
 * field alone, a negative or a non-number), the same rules as the API.
 */
export function parsePrice(input: string, output: string): [number, number] | null | 'invalid' {
  if (input.trim() === '' && output.trim() === '') return null;
  const a = parseNumber(input);
  const b = parseNumber(output);
  if (a === null || b === null) return 'invalid';
  if (a < 0 || b < 0 || a > PRICE_MAX || b > PRICE_MAX) return 'invalid';
  return [a, b];
}

/** The command that registers the MCP server in Claude Code with a token. */
export function claudeCodeCommand(url: string, token: string): string {
  return `claude mcp add --transport http lightwake ${url} --header "Authorization: Bearer ${token}"`;
}

export const TOKEN_PLACEHOLDER = '<TOKEN>';

/** Moves one row of an editable list (drag or keyboard); out-of-range targets are clamped. */
export function moveRow<T>(rows: T[], from: number, to: number): T[] {
  if (from < 0 || from >= rows.length) return rows;
  const target = Math.max(0, Math.min(rows.length - 1, to));
  if (target === from) return rows;
  const next = rows.slice();
  const [item] = next.splice(from, 1);
  next.splice(target, 0, item as T);
  return next;
}

/** The saved lines of an editable list: trimmed, no blanks, no repeats (as the API does). */
export function cleanRows(rows: string[]): string[] {
  return linesFromText(rows.join('\n'));
}

/** What is typed differs from what is saved, comparing the clean lines (blank rows are not a change). */
export function rowsChanged(rows: string[], saved: string[]): boolean {
  const clean = cleanRows(rows);
  return clean.length !== saved.length || clean.some((line, i) => line !== saved[i]);
}
