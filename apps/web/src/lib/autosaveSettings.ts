// SPDX-License-Identifier: AGPL-3.0-or-later
// What a change on an Ajustes form means. The API replaces a whole section, so each patch holds
// only what changed here and is laid over the section as it is stored at the moment of saving.
import { browserApi } from './api.ts';
import {
  cleanRows,
  parseCap,
  parseNumber,
  rowsChanged,
  SUN_ORDER,
  type SunLimits,
  type SunProblem,
  sunProblem,
} from './settings.ts';
import type { WorkspaceSettings } from './types.ts';

export type Checklists = WorkspaceSettings['checklists'];
/** The longest line the API takes. */
export const LINE_MAX = 300;

export function checklistPatch(
  field: keyof Checklists,
  draft: Checklists,
  row: Checklists,
): { ok: true; patch: Partial<Checklists> } | { ok: false } {
  const lines = cleanRows(draft[field]);
  if (lines.some((line) => line.length > LINE_MAX)) return { ok: false };
  return { ok: true, patch: rowsChanged(lines, row[field]) ? { [field]: lines } : {} };
}

export async function saveChecklists(patch: Partial<Checklists>): Promise<Checklists> {
  const api = browserApi();
  const next = { ...(await api.settings()).checklists, ...patch };
  await api.putSettings('checklists', next);
  return next;
}

export type SunText = Record<keyof SunLimits, string>;

export const sunText = (limits: SunLimits): SunText =>
  Object.fromEntries(
    SUN_ORDER.map((key) => [key, String(limits[key]).replace('.', ',')]),
  ) as SunText;

export const parseSun = (text: SunText) =>
  Object.fromEntries(SUN_ORDER.map((key) => [key, parseNumber(text[key])])) as Record<
    keyof SunLimits,
    number | null
  >;

/** The four limits are one field: they are only valid together. */
export function sunPatch(
  text: SunText,
  row: SunLimits,
): { ok: true; patch: Partial<SunLimits> } | { ok: false; problem: SunProblem } {
  const parsed = parseSun(text);
  const problem = sunProblem(parsed);
  if (problem) return { ok: false, problem };
  const patch: Partial<SunLimits> = {};
  for (const key of SUN_ORDER) {
    const value = parsed[key] as number;
    if (value !== row[key]) patch[key] = value;
  }
  return { ok: true, patch };
}

export async function saveSun(patch: Partial<SunLimits>): Promise<SunLimits> {
  const api = browserApi();
  const next = { ...(await api.settings()).sun, ...patch };
  await api.putSettings('sun', next);
  return next;
}

export type Caps = Record<string, number>;
/** A specialist's new cap; `null` takes its own cap away. */
export type CapsPatch = Record<string, number | null>;

export const capText = (keys: readonly string[], caps: Caps): Record<string, string> =>
  Object.fromEntries(keys.map((key) => [key, caps[key] === undefined ? '' : String(caps[key])]));

export function capPatch(
  key: string,
  text: string,
  row: Caps,
): { ok: true; patch: CapsPatch } | { ok: false } {
  const value = parseCap(text);
  if (value === 'invalid') return { ok: false };
  return { ok: true, patch: value === (row[key] ?? null) ? {} : { [key]: value } };
}

export function mergeCaps(caps: Caps, patch: CapsPatch): Caps {
  const next = { ...caps };
  for (const [key, value] of Object.entries(patch)) {
    if (value === null) delete next[key];
    else next[key] = value;
  }
  return next;
}

export async function saveCaps(patch: CapsPatch): Promise<Caps> {
  const api = browserApi();
  const caps = mergeCaps((await api.settings()).assistant.caps, patch);
  await api.putSettings('assistant', { caps });
  return caps;
}
