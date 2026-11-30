// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · «Sonidos que grabar»: summary, filter and grouping of the derived list, so the panel can
// stay a one-line summary until opened. Pure; the list itself comes from the server.
import type { ToRecord } from './audio.ts';

export type RecordSource = ToRecord['source'];
export const RECORD_SOURCES: readonly RecordSource[] = ['shot', 'cue', 'extra'];

export interface RecordSummary {
  sounds: number;
  /** Distinct shot codes the sounds hang on. */
  shots: number;
  bySource: Record<RecordSource, number>;
}

export function summarize(items: readonly ToRecord[]): RecordSummary {
  const shots = new Set<string>();
  const bySource: Record<RecordSource, number> = { shot: 0, cue: 0, extra: 0 };
  for (const item of items) {
    bySource[item.source] += 1;
    for (const ref of item.refs) shots.add(ref);
  }
  return { sounds: items.length, shots: shots.size, bySource };
}

const fold = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** Case and accent-insensitive match on the text or any shot code. */
export function filterRecord(items: readonly ToRecord[], query: string): ToRecord[] {
  const q = fold(query.trim());
  if (q === '') return [...items];
  return items.filter((i) => fold(i.text).includes(q) || i.refs.some((r) => fold(r).includes(q)));
}

export interface ShotGroup {
  /** The shot code, or null for sounds that hang on no shot. */
  code: string | null;
  items: ToRecord[];
}

const codeKey = (code: string) =>
  code
    .split('.')
    .map((n) => n.padStart(4, '0'))
    .join('.');

/** One group per shot code, in shot order; an item with several codes sits under each. */
export function groupByShot(items: readonly ToRecord[]): ShotGroup[] {
  const groups = new Map<string, ToRecord[]>();
  const loose: ToRecord[] = [];
  for (const item of items) {
    if (item.refs.length === 0) loose.push(item);
    for (const ref of item.refs) groups.set(ref, [...(groups.get(ref) ?? []), item]);
  }
  const out: ShotGroup[] = [...groups.entries()]
    .sort(([a], [b]) => codeKey(a).localeCompare(codeKey(b)))
    .map(([code, list]) => ({ code, items: list }));
  if (loose.length > 0) out.push({ code: null, items: loose });
  return out;
}

export function groupBySource(
  items: readonly ToRecord[],
): { source: RecordSource; items: ToRecord[] }[] {
  return RECORD_SOURCES.map((source) => ({
    source,
    items: items.filter((i) => i.source === source),
  })).filter((g) => g.items.length > 0);
}
