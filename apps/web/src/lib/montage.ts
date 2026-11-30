// SPDX-License-Identifier: AGPL-3.0-or-later
// Fase 6 · Montaje: API calls and the pure view logic (split, reorder, rating, runner command).
// Only imports types so node:test can run it.
import type { Api } from './api.ts';
import { montageEn } from './i18n/montage.en.ts';
import { montageEs } from './i18n/montage.es.ts';

export type MontageCopy = typeof montageEs;
export const MONTAGE: Record<'es' | 'en', MontageCopy> = { es: montageEs, en: montageEn };
export const montageCopy = (locale: 'es' | 'en'): MontageCopy => MONTAGE[locale];

/** A take as the API returns it. There is never a source path here, only the clip name. */
export interface Take {
  id: string;
  shot: string | null;
  clip_name: string;
  in_s: number;
  out_s: number;
  duration_s: number;
  rating: number;
  best: boolean;
  note: string | null;
  metaphor: string | null;
  thumbnail_asset_id: string | null;
  montage_pos: number | null;
}

export interface TakePatch {
  rating?: number;
  best?: boolean;
  note?: string | null;
  metaphor?: string | null;
}

export interface ConformPackage {
  package_id: string;
  project: string;
  items: number;
}

const seg = encodeURIComponent;
const JSON_HEADERS = { 'content-type': 'application/json' };

async function read<T>(api: Api, path: string, init?: RequestInit): Promise<T> {
  return (await (await api.raw(path, init)).json()) as T;
}

export const listTakes = (api: Api, slug: string) =>
  read<Take[]>(api, `/v1/projects/${seg(slug)}/takes`);

export const patchTake = (api: Api, slug: string, id: string, patch: TakePatch) =>
  read<Take>(api, `/v1/projects/${seg(slug)}/takes/${seg(id)}`, {
    method: 'PATCH',
    headers: JSON_HEADERS,
    body: JSON.stringify(patch),
  });

export const putMontage = (api: Api, slug: string, takeIds: string[]) =>
  read<Take[]>(api, `/v1/projects/${seg(slug)}/montage`, {
    method: 'PUT',
    headers: JSON_HEADERS,
    body: JSON.stringify({ take_ids: takeIds }),
  });

export const createConform = (api: Api, slug: string) =>
  read<ConformPackage>(api, `/v1/projects/${seg(slug)}/montage/conform`, { method: 'POST' });

/** The montage (best takes with a position, in order) and the pool (everything else). */
export function splitTakes(takes: Take[]): { montage: Take[]; pool: Take[] } {
  const montage = takes
    .filter((t) => t.best && t.montage_pos !== null)
    .sort((a, b) => (a.montage_pos ?? 0) - (b.montage_pos ?? 0));
  const inMontage = new Set(montage.map((t) => t.id));
  return { montage, pool: takes.filter((t) => !inMontage.has(t.id)) };
}

/** Moves the item at `from` to `to` (clamped), returning a new array; same array if nothing moves. */
export function moveItem<T>(items: readonly T[], from: number, to: number): T[] {
  const target = Math.max(0, Math.min(items.length - 1, to));
  if (from < 0 || from >= items.length || from === target) return [...items];
  const next = [...items];
  const [moved] = next.splice(from, 1);
  next.splice(target, 0, moved as T);
  return next;
}

/** Where a dragged card lands: before or after the card it was dropped on, by the pointer side. */
export function dropIndex(from: number, over: number, side: 'before' | 'after'): number {
  const raw = side === 'before' ? over : over + 1;
  return from < raw ? raw - 1 : raw;
}

/** A star click on the rating that is already set clears it, like most rating widgets. */
export function nextRating(current: number, clicked: number): number {
  return current === clicked ? 0 : Math.max(0, Math.min(5, clicked));
}

/** Total length of the montage in seconds. */
export function montageSeconds(montage: readonly Take[]): number {
  return montage.reduce((sum, t) => sum + t.duration_s, 0);
}

export function formatSeconds(seconds: number): string {
  return (Math.round(seconds * 10) / 10).toFixed(1);
}

/** A part of the short as the montage groups it. `target_s` is the length the script gives it. */
export interface PartPlan {
  order: number;
  name: string;
  target_s: number | null;
  /** The part's shots in script order, with the length the script gives each (null if untimed). */
  shots?: PlannedShot[];
}

export interface PlannedShot {
  code: string;
  order: number;
  target_s: number | null;
}

/** What a group shows, in order: chosen takes and, where a shot has none, a gap in its place. */
export type MontageSlot =
  | { kind: 'take'; take: Take; index: number }
  | { kind: 'gap'; shot: PlannedShot };

/** One group of the montage: the takes of a part (or of no known part), in montage order. */
export interface MontageGroup {
  key: string;
  part: PartPlan | null;
  takes: Take[];
  seconds: number;
  /** Takes and gaps in display order (gaps only for parts the script knows). */
  slots: MontageSlot[];
  /** Shots of the part with no chosen take, and the script length they leave uncovered. */
  gaps: PlannedShot[];
  gapSeconds: number;
}

interface PlanSource {
  parts: { order: number; name: string }[];
  shots: { code: string; start_s: number | null; end_s: number | null }[];
}

/** The part of a shot code (`2.3` → 2), or null when the code does not name one. */
export function partOfShot(code: string | null): number | null {
  if (!code) return null;
  const order = Number(code.split('.')[0]);
  return Number.isInteger(order) && order > 0 ? order : null;
}

/** The shot number inside its part (`2.3` → 3); Infinity when the code does not name one. */
export function shotOrder(code: string | null): number {
  const order = Number((code ?? '').split('.')[1]);
  return Number.isInteger(order) && order > 0 ? order : Number.POSITIVE_INFINITY;
}

/** Parts in order, each with the length its shots take in the script (null if none is timed). */
export function partPlans(doc: PlanSource): PartPlan[] {
  return [...doc.parts]
    .sort((a, b) => a.order - b.order)
    .map((part) => {
      let total = 0;
      let timed = false;
      const shots: PlannedShot[] = [];
      for (const shot of doc.shots) {
        if (partOfShot(shot.code) !== part.order) continue;
        const ok = shot.start_s !== null && shot.end_s !== null && shot.end_s > shot.start_s;
        const length = ok ? (shot.end_s as number) - (shot.start_s as number) : null;
        shots.push({ code: shot.code, order: shotOrder(shot.code), target_s: length });
        if (length === null) continue;
        total += length;
        timed = true;
      }
      shots.sort((a, b) => a.order - b.order);
      return { order: part.order, name: part.name, target_s: timed ? total : null, shots };
    });
}

/**
 * The montage grouped by part, parts in script order and the takes of each in montage order.
 * Takes without a shot (or of a part that no longer exists) go last, in a group of their own.
 */
export function groupMontage(montage: readonly Take[], parts: readonly PartPlan[]): MontageGroup[] {
  const known = new Map(parts.map((p) => [p.order, p]));
  const groups = new Map<string, MontageGroup>();
  for (const part of parts) {
    groups.set(`p${part.order}`, {
      key: `p${part.order}`,
      part,
      takes: [],
      seconds: 0,
      slots: [],
      gaps: [],
      gapSeconds: 0,
    });
  }
  const loose: MontageGroup = {
    key: 'none',
    part: null,
    takes: [],
    seconds: 0,
    slots: [],
    gaps: [],
    gapSeconds: 0,
  };
  for (const take of montage) {
    const order = partOfShot(take.shot);
    const group = (order !== null && known.has(order) && groups.get(`p${order}`)) || loose;
    group.takes.push(take);
    group.seconds += take.duration_s;
  }
  for (const group of [...groups.values(), loose]) withSlots(group);
  const out = [...groups.values()].filter((g) => g.slots.length > 0);
  if (loose.takes.length > 0) out.push(loose);
  return out;
}

/** Fills `slots` and `gaps`: a gap sits before the first chosen take of a later shot. */
function withSlots(group: MontageGroup): void {
  const covered = new Set(group.takes.map((t) => t.shot));
  group.gaps = (group.part?.shots ?? []).filter((s) => !covered.has(s.code));
  group.gapSeconds = group.gaps.reduce((sum, s) => sum + (s.target_s ?? 0), 0);
  const pending = [...group.gaps];
  group.slots = [];
  group.takes.forEach((take, index) => {
    const order = shotOrder(take.shot);
    while (pending.length > 0 && (pending[0] as PlannedShot).order < order) {
      group.slots.push({ kind: 'gap', shot: pending.shift() as PlannedShot });
    }
    group.slots.push({ kind: 'take', take, index });
  });
  for (const shot of pending) group.slots.push({ kind: 'gap', shot });
}

/**
 * Shots that enter the montage more than once (several takes marked best), with how many times,
 * in montage order. Allowed on purpose (an alternative to compare), but the screen warns about it.
 */
export function repeatedShots(montage: readonly Take[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const take of montage)
    if (take.shot) counts.set(take.shot, (counts.get(take.shot) ?? 0) + 1);
  return new Map([...counts].filter(([, n]) => n > 1));
}

/** Codes of the shots that have no chosen take, in montage order. */
export const missingShots = (groups: readonly MontageGroup[]): string[] =>
  groups.flatMap((g) => g.gaps.map((s) => s.code));

/**
 * What «Tomas sin elegir» offers for a take: fill the gap of its shot, replace the one take
 * already chosen for it, or (no shot, or several chosen) simply add it at the end of its part.
 */
export type PoolAction = { kind: 'use' } | { kind: 'replace'; current: Take } | { kind: 'add' };

export function poolAction(take: Take, montage: readonly Take[]): PoolAction {
  if (!take.shot) return { kind: 'add' };
  const chosen = montage.filter((t) => t.shot === take.shot);
  if (chosen.length === 0) return { kind: 'use' };
  if (chosen.length === 1) return { kind: 'replace', current: chosen[0] as Take };
  return { kind: 'add' };
}

/** The montage order with `takeId` in the gap of `shotCode` (or at the end of the order). */
export function orderFillingGap(
  groups: readonly MontageGroup[],
  takeId: string,
  shotCode: string | null,
): string[] {
  let placed = false;
  const ids = groups.flatMap((g) =>
    g.slots.flatMap((slot) => {
      if (slot.kind === 'take') return [slot.take.id];
      if (!placed && slot.shot.code === shotCode) {
        placed = true;
        return [takeId];
      }
      return [];
    }),
  );
  return placed ? ids : [...ids, takeId];
}

/** The montage order with `newId` where `oldId` was. */
export const orderReplacing = (groups: readonly MontageGroup[], oldId: string, newId: string) =>
  groupOrder(groups).map((id) => (id === oldId ? newId : id));

/** The montage order the groups describe: what is saved and what the conform follows. */
export const groupOrder = (groups: readonly MontageGroup[]): string[] =>
  groups.flatMap((g) => g.takes.map((t) => t.id));

/** Moves a take inside its group (never across parts) and returns the whole new order. */
export function moveInGroup(
  groups: readonly MontageGroup[],
  key: string,
  from: number,
  to: number,
): string[] {
  return groupOrder(
    groups.map((g) => (g.key === key ? { ...g, takes: moveItem(g.takes, from, to) } : g)),
  );
}

/** `m:ss` for totals, `m:ss.t` for a take, the way an editor reads a timeline. */
export function formatClock(seconds: number, tenths = false): string {
  const rounded = tenths
    ? Math.round(Math.max(0, seconds) * 10) / 10
    : Math.round(Math.max(0, seconds));
  const minutes = Math.floor(rounded / 60);
  const rest = rounded - minutes * 60;
  const secs = tenths ? rest.toFixed(1).padStart(4, '0') : String(rest).padStart(2, '0');
  return `${minutes}:${secs}`;
}

/** How the montage compares with the target: what is missing or over, and how full the bar is. */
export function durationGap(
  seconds: number,
  target: number | null | undefined,
): { target: number; missing: number; over: number; ratio: number } | null {
  if (!target || target <= 0) return null;
  return {
    target,
    missing: Math.max(0, target - seconds),
    over: Math.max(0, seconds - target),
    ratio: Math.min(1, seconds / target),
  };
}

/** Takes not chosen, by shot (part, then shot; no shot last) and then by clip name. */
export function sortPool(pool: readonly Take[]): Take[] {
  const key = (t: Take) => {
    const [p, o] = (t.shot ?? '').split('.').map(Number);
    return [
      Number.isFinite(p) && t.shot ? (p as number) : Infinity,
      Number.isFinite(o) ? (o as number) : Infinity,
    ];
  };
  return [...pool].sort((a, b) => {
    const [ap, ao] = key(a);
    const [bp, bo] = key(b);
    return (
      (ap as number) - (bp as number) ||
      (ao as number) - (bo as number) ||
      a.clip_name.localeCompare(b.clip_name)
    );
  });
}
