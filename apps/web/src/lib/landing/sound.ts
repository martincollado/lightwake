// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · sound: the pure parts. One short piece (voice over music over the real ambience of the
// place) that plays in the "Voice, music and sound" chapter, and only when the person asks for it.
//
// The audio is not part of this repository: it is a finished mix per language, served from
// wherever `LANDING_AUDIO_URL` points. What lives here is the shape of that mix, which the page
// draws as three lanes; a mix cut to other times needs these numbers changed with it.

/** The chapter the piece belongs to (04 · "Voice, music and sound"). */
export const SOUND_CHAPTER = 4;

/** The mix, in seconds: how long it is, where the voice sits and where the music is held down. */
export const MIX = {
  duration: 24,
  voice: [5.3, 17.2],
  duck: [4.8, 17.6],
} as const;

export type Track = 'voice' | 'music' | 'ambience';

/** A clip on a lane, as percentages of the lane's width; `low` marks music held under the voice. */
export type Clip = { left: number; width: number; low?: true };

const pct = (seconds: number): number => Math.round((seconds / MIX.duration) * 1000) / 10;

function clip(from: number, to: number, low?: true): Clip {
  const left = pct(from);
  const base = { left, width: Math.round((pct(to) - left) * 10) / 10 };
  return low ? { ...base, low } : base;
}

/**
 * What each lane shows. With a voice: its clip, the music in three parts (up, held under the voice,
 * up) and the ambience throughout. A mix that has no voice yet draws no voice lane, and its music
 * is one clip: the page never shows a track that does not sound.
 */
export function lanes(voice: boolean): readonly { track: Track; clips: readonly Clip[] }[] {
  const ambience = { track: 'ambience' as const, clips: [clip(0, MIX.duration)] };
  if (!voice) return [{ track: 'music', clips: [clip(0, MIX.duration)] }, ambience];
  return [
    { track: 'voice', clips: [clip(MIX.voice[0], MIX.voice[1])] },
    {
      track: 'music',
      clips: [
        clip(0, MIX.duck[0]),
        clip(MIX.duck[0], MIX.duck[1], true),
        clip(MIX.duck[1], MIX.duration),
      ],
    },
    ambience,
  ];
}

/** "0:11": seconds as the strip writes them. */
export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

/** Where the playhead is, from 0 to 1. */
export function headAt(seconds: number): number {
  if (!Number.isFinite(seconds)) return 0;
  return Math.min(1, Math.max(0, seconds / MIX.duration));
}

/**
 * The address of the mix for a language, without its extension, or null when the instance serves
 * none. `base` is `LANDING_AUDIO_URL`: an http(s) address, or a path on the landing's own host.
 */
export function mixUrl(base: string | null | undefined, locale: string): string | null {
  const trimmed = base?.trim().replace(/\/+$/, '');
  if (!trimmed) return null;
  if (!/^\/(?!\/)/.test(trimmed)) {
    try {
      const url = new URL(trimmed);
      if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;
    } catch {
      return null;
    }
  }
  return `${trimmed}/plano-1-1.${locale}`;
}

/** Opus where the browser plays it, AAC everywhere else. */
export function mixFile(stem: string, playsOpus: boolean): string {
  return `${stem}.${playsOpus ? 'opus' : 'm4a'}`;
}

/** The volume of a fade `elapsed` ms into it. */
export function fadeAt(from: number, to: number, elapsed: number, length: number): number {
  if (length <= 0 || elapsed >= length) return to;
  return from + (to - from) * Math.max(0, elapsed / length);
}

/** The key the choice is remembered under, in this browser only. */
export const SOUND_KEY = 'lw_sound';
