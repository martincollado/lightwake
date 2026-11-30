// SPDX-License-Identifier: AGPL-3.0-or-later
// A sheet that saves a whole row sends the `updated_at` it read; if the row changed meanwhile the
// API answers 409 `stale` with the row as it is now (ADR-038 §3). The pure parts of handling that.
import { ApiError } from './api.ts';

export interface StaleInfo {
  /** The row as it is now. */
  current: Record<string, unknown>;
  /** Its revision: saving again against it is «Sobrescribir». */
  updatedAt: string | null;
}

/** The stale conflict inside an error, or null for any other failure (a name taken is a 409 too). */
export function staleFrom(error: unknown): StaleInfo | null {
  if (!(error instanceof ApiError) || error.code !== 'stale' || !error.current) return null;
  const at = error.current.updated_at;
  return { current: error.current, updatedAt: typeof at === 'string' ? at : null };
}

/** Adds the revision the sheet read to a patch, when it knows it (absent: no check). */
export function guarded<T extends object>(
  patch: T,
  updatedAt: string | null | undefined,
): T & { expected_updated_at?: string } {
  return updatedAt ? { ...patch, expected_updated_at: updatedAt } : patch;
}

export interface FieldDiff {
  key: string;
  label: string;
  mine: string;
  theirs: string;
}

const SKIP = new Set(['code', 'expected_updated_at', 'updated_at', 'id']);

const show = (value: unknown): string => {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? '✓' : '✗';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
};

/**
 * What the person tried to save against what is there now, for the fields they touched. Fields
 * that already agree are left out (someone made the same edit); `labels` names the fields.
 */
export function staleDiff(
  patch: Record<string, unknown>,
  current: Record<string, unknown>,
  labels: Record<string, string> = {},
): FieldDiff[] {
  const out: FieldDiff[] = [];
  for (const key of Object.keys(patch)) {
    if (SKIP.has(key)) continue;
    const mine = show(patch[key]);
    const theirs = show(current[key]);
    if (mine !== theirs) out.push({ key, label: labels[key] ?? key, mine, theirs });
  }
  return out;
}

export type DiffStatus = 'mine' | 'theirs' | 'conflict';

export interface DiffRow {
  key: string;
  label: string;
  /** The row as it was when the sheet read it ('—' when unknown). */
  base: string;
  mine: string;
  theirs: string;
  /** `mine`: only you changed it; `theirs`: only they did; `conflict`: both, to different values. */
  status: DiffStatus;
}

/**
 * The three-way picture of a lost race (E71b). `mine` holds only the fields YOU changed;
 * `base` is the row as the sheet read it (null when the caller cannot tell) and `theirs` the row as it
 * is now. A field both of you changed to the same value is left out. Without a `base` every field
 * that differs counts as a conflict, since nothing says who moved it. Order follows `labels`.
 */
export function threeWayDiff(
  base: Record<string, unknown> | null,
  mine: Record<string, unknown>,
  theirs: Record<string, unknown>,
  labels: Record<string, string>,
): DiffRow[] {
  const rows: DiffRow[] = [];
  for (const [key, label] of Object.entries(labels)) {
    if (SKIP.has(key)) continue;
    const mineChanged = key in mine;
    const theirsChanged = base ? show(theirs[key]) !== show(base[key]) : mineChanged;
    if (!mineChanged && !theirsChanged) continue;
    const t = show(theirs[key]);
    const m = mineChanged ? show(mine[key]) : base ? show(base[key]) : t;
    if (mineChanged && theirsChanged && m === t) continue; // the same edit twice
    if (mineChanged && !theirsChanged && m === t) continue; // nothing to decide
    const status: DiffStatus =
      mineChanged && theirsChanged ? 'conflict' : mineChanged ? 'mine' : 'theirs';
    // a column shows what that side holds for the field: the row as you read it when only they
    // moved it, a dash when only you did (the other person left it as it was)
    rows.push({
      key,
      label,
      base: base ? show(base[key]) : '—',
      mine: m,
      theirs: theirsChanged ? t : '—',
      status,
    });
  }
  return rows;
}

/** What each row stays as when «Aplicar y guardar» is pressed: a conflict starts on «Lo mío». */
export function defaultChoices(rows: readonly DiffRow[]): Record<string, 'mine' | 'theirs'> {
  return Object.fromEntries(rows.map((r) => [r.key, r.status === 'theirs' ? 'theirs' : 'mine']));
}

/**
 * Overwriting is safe when the other change touches nothing you did not touch yourself; if a field
 * only they changed would be lost, the caller asks first.
 */
export function overwriteNeedsConfirm(rows: readonly DiffRow[]): boolean {
  return rows.some((r) => r.status === 'theirs');
}

/**
 * «Aplicar y guardar»: the row as it is now (`theirs`) with your side kept for every field you
 * changed except those where you chose «Lo de X». A field of yours that is not in the table matched
 * (or nobody else touched it), so it keeps what you typed. A field only THEY changed that you flip
 * to «Lo mío» goes back to what you had read (`base`): your side of it is the row as it was.
 */
export function keepMine<T extends object>(
  theirs: T,
  mine: Partial<T>,
  choices: Record<string, 'mine' | 'theirs'>,
  base?: Partial<T>,
): T {
  const out = { ...theirs } as Record<string, unknown>;
  for (const [key, value] of Object.entries(mine)) {
    if (choices[key] === 'theirs') continue;
    out[key] = value;
  }
  if (base)
    for (const [key, side] of Object.entries(choices))
      if (side === 'mine' && !(key in mine) && key in base)
        out[key] = (base as Record<string, unknown>)[key];
  return out as T;
}

/**
 * A patch without the fields where you chose «Lo de X». With `base`, a field only they changed that
 * you flip to «Lo mío» is added at the value you had read, so saving puts it back.
 */
export function patchKeeping<T extends object>(
  patch: T,
  choices: Record<string, 'mine' | 'theirs'>,
  base?: Record<string, unknown>,
): Partial<T> {
  const out = Object.fromEntries(
    Object.entries(patch).filter(([key]) => choices[key] !== 'theirs'),
  ) as Record<string, unknown>;
  if (base)
    for (const [key, side] of Object.entries(choices))
      if (side === 'mine' && !(key in patch) && key in base) out[key] = base[key];
  return out as Partial<T>;
}
