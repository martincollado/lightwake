// SPDX-License-Identifier: AGPL-3.0-or-later
// Small pure formatters for the chat: the JSON of a tool call, the cost of a message and the
// shape of a thread's header. Everything a tool returns is untrusted text: it is only ever put in
// a `<pre>` as text, and a pretty-print that cannot parse (the server cuts long outputs) falls
// back to the raw text.
import type { Locale } from '../../lib/i18n/index.ts';

export interface Shown {
  text: string;
  /** The text was cut to fit. */
  cut: boolean;
}

export const MAX_ARGS_CHARS = 2000;
export const MAX_OUTPUT_CHARS = 4000;

const clip = (text: string, max: number): Shown =>
  text.length > max ? { text: `${text.slice(0, max)}\n…`, cut: true } : { text, cut: false };

/** The arguments of a tool call, pretty-printed (2 spaces) and bounded. Never throws. */
export function prettyArgs(args: Record<string, unknown>, max = MAX_ARGS_CHARS): Shown {
  try {
    return clip(JSON.stringify(args, null, 2) ?? '{}', max);
  } catch {
    return { text: '{}', cut: false };
  }
}

/** The output the model got back: JSON is pretty-printed, anything else (or a cut JSON) stays as is. */
export function prettyOutput(output: string, max = MAX_OUTPUT_CHARS): Shown {
  const trimmed = output.trim();
  if (trimmed === '') return { text: '', cut: false };
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    try {
      return clip(JSON.stringify(JSON.parse(trimmed), null, 2), max);
    } catch {
      // Cut or not JSON: show it raw.
    }
  }
  return clip(trimmed, max);
}

export const hasArgs = (args: Record<string, unknown>): boolean => Object.keys(args).length > 0;

/** USD, with more decimals under a cent so a cheap message does not read as zero. */
export function formatCost(amount: number, locale: Locale): string {
  const small = amount < 0.01;
  return new Intl.NumberFormat(locale, {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: small ? 4 : 2,
    maximumFractionDigits: small ? 4 : 2,
  }).format(amount);
}
