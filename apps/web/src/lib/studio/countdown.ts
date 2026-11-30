// SPDX-License-Identifier: AGPL-3.0-or-later
// Countdown before a take (spec §4.3). Times are in seconds on the project timeline.

const round6 = (x: number) => Math.round(x * 1e6) / 1e6;

/** Beep times before `tcIn`: the last beep is one spacing before the entry, which stays silent. */
export function beepTimes(tcIn: number, opts: { count?: number; spacing?: number } = {}): number[] {
  const count = opts.count ?? 3;
  const spacing = opts.spacing ?? 1;
  const out: number[] = [];
  for (let i = 0; i < count; i++) out.push(round6(tcIn - (count - i) * spacing));
  return out;
}

export function prerollStart(tcIn: number, prerollS = 5): number {
  return round6(tcIn - prerollS);
}

/** Streamer position 0..1: it crosses the animatic during `durationS` and reaches 1 at `tcIn`. */
export function streamerProgress(now: number, tcIn: number, durationS = 2): number {
  const p = (now - (tcIn - durationS)) / durationS;
  return Math.min(Math.max(p, 0), 1);
}
