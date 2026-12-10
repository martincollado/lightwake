// SPDX-License-Identifier: AGPL-3.0-or-later
// E110f · The mix report's silence warnings: `mix.head_silence` and `mix.tail_silence` with the
// seconds of silence. They arrive as coded objects or as `code: text` strings; this turns both
// into one shape, and falls back to `content_end_s` for the tail when the API sends nothing.

import type { AudioTimeline, MixWarningRaw } from './audio.ts';

export interface MixSilence {
  seconds: number;
  /** Where the sound starts (head) or ends (tail) on the timeline, when known. */
  at_s: number | null;
  /** What sounds first, as the server wrote it (head only). */
  first: string | null;
}

export interface MixWarnings {
  head: MixSilence | null;
  tail: MixSilence | null;
  /** Everything else, as written. */
  other: string[];
}

const SECONDS = /(\d+(?:[.,]\d+)?)\s*s\b/;

function parse(raw: MixWarningRaw): { code: string; silence: MixSilence } | { text: string } {
  if (typeof raw !== 'string') {
    return {
      code: raw.code,
      silence: {
        seconds: typeof raw.seconds === 'number' ? raw.seconds : 0,
        at_s: typeof raw.at_s === 'number' ? raw.at_s : null,
        first: typeof raw.first === 'string' ? raw.first : null,
      },
    };
  }
  const code = /^(mix\.(?:head|tail)_silence)\b/.exec(raw)?.[1];
  if (!code) return { text: raw };
  const found = SECONDS.exec(raw)?.[1];
  return {
    code,
    silence: { seconds: found ? Number(found.replace(',', '.')) : 0, at_s: null, first: null },
  };
}

export function mixWarnings(
  view: Pick<AudioTimeline, 'mix_report' | 'duration_s' | 'content_end_s'> &
    Partial<Pick<AudioTimeline, 'mix_check'>>,
): MixWarnings {
  const out: MixWarnings = { head: null, tail: null, other: [] };
  // The planned mix's own check (live, before any render) comes first; a rendered report adds the rest.
  const planned = view.mix_check?.warnings ?? [];
  const silenceCodes = new Set(planned.map((w) => w.code));
  const reported = (view.mix_report?.warnings ?? []).filter(
    (r) => !(typeof r === 'object' && silenceCodes.has(r.code)),
  );
  for (const raw of [...planned, ...reported]) {
    const parsed = parse(raw);
    if ('text' in parsed) out.other.push(parsed.text);
    else if (parsed.code === 'mix.head_silence') out.head = parsed.silence;
    else if (parsed.code === 'mix.tail_silence') out.tail = parsed.silence;
    else out.other.push(parsed.code);
  }
  if (out.tail && out.tail.at_s === null && view.mix_check) {
    out.tail = { ...out.tail, at_s: view.mix_check.last_sound_s };
  }
  if (out.tail && out.tail.at_s === null && view.content_end_s != null) {
    out.tail = { ...out.tail, at_s: view.content_end_s };
  }
  return out;
}
