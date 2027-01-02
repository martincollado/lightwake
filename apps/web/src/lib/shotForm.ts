// SPDX-License-Identifier: AGPL-3.0-or-later
// The shot sheet's fields as they are typed, and what a change to one of them sends. Also the
// reality of a shot, which saves status, note and check date together.
import type { Messages } from './i18n/index.ts';
import { parseTakes } from './photoFields.ts';
import { realityPayload } from './shotSites.ts';
import type { DeliveryTarget, Orientation, RealityStatus, ShootStatus, Shot } from './types.ts';

export interface ShotDraft {
  what: string;
  text: string;
  spoken: boolean;
  why: string;
  frame_prompt: string;
  site: string;
  shoot_status: ShootStatus;
  essential: boolean;
  camera: string;
  height: string;
  light: string;
  sound: string;
  when: string;
  shot_size: string;
  movement: string;
  rig: string;
  // photo projects only; takes is kept as text so the input can be empty
  orientation: string;
  takes_target: string;
  delivery_target: string;
  delivery: string;
}

const PHOTO_KEYS = new Set<keyof ShotDraft>([
  'orientation',
  'takes_target',
  'delivery_target',
  'delivery',
]);
export const ORIENTATIONS: Orientation[] = ['landscape', 'portrait', 'square'];
export const DELIVERY_TARGETS: DeliveryTarget[] = [
  'web',
  'print',
  'instagram_feed',
  'instagram_story',
  'other',
];

/** The fields with a known vocabulary, and where their names are in the catalogue. */
const VOCABULARY = { shot_size: 'shotSize', movement: 'movement', rig: 'rig' } as const;

/** A sheet field as it reads: the name of a known value, anything else as it was written. */
export function fieldText(enums: Messages['enums'], key: string, value: string): string {
  if (!hasVocabulary(key)) return value;
  const names: Record<string, string> = enums[VOCABULARY[key]];
  return Object.hasOwn(names, value) ? (names[value] as string) : value;
}

/** The fields with a known vocabulary take a short text of their own too, up to this length. */
export const VOCABULARY_MAX = 16;

export const hasVocabulary = (key: string): key is keyof typeof VOCABULARY =>
  Object.hasOwn(VOCABULARY, key);

/** The names to offer while typing in a field with a known vocabulary. */
export const vocabularyNames = (enums: Messages['enums'], key: keyof typeof VOCABULARY): string[] =>
  Object.values(enums[VOCABULARY[key]]);

/** What a typed text is saved as: the known value when it is the name of one, or the text itself. */
export function fieldValue(enums: Messages['enums'], key: string, text: string): string {
  if (!hasVocabulary(key)) return text;
  const typed = text.toLocaleLowerCase();
  const known = Object.entries(enums[VOCABULARY[key]]).find(
    ([, name]) => name.toLocaleLowerCase() === typed,
  );
  return known ? known[0] : text;
}

export const shotDraft = (shot: Shot): ShotDraft => ({
  what: shot.what ?? '',
  text: shot.text ?? '',
  spoken: shot.spoken,
  why: shot.why ?? '',
  frame_prompt: shot.frame_prompt ?? '',
  site: shot.site ?? '',
  shoot_status: shot.shoot_status,
  essential: shot.essential,
  camera: shot.camera ?? '',
  height: shot.height ?? '',
  light: shot.light ?? '',
  sound: shot.sound ?? '',
  when: shot.when ?? '',
  shot_size: shot.shot_size ?? '',
  movement: shot.movement ?? '',
  rig: shot.rig ?? '',
  orientation: shot.orientation ?? '',
  takes_target: shot.takes_target == null ? '' : String(shot.takes_target),
  delivery_target: shot.delivery_target ?? '',
  delivery: shot.delivery ?? '',
});

const nullable = (value: string) => (value.trim() === '' ? null : value.trim());

/** Fields the API accepts as null; every other text field is a plain string there. */
const NULLABLE_TEXT = new Set<keyof ShotDraft>([
  'text',
  'why',
  'shot_size',
  'movement',
  'rig',
  'orientation',
  'delivery_target',
  'delivery',
]);

/**
 * Only the changed field travels. The API types most text fields as non-null strings, so an
 * emptied field is sent as "" and the nullable ones as null. Takes that do not read, and a size,
 * movement or support longer than the server keeps, are refused.
 */
export function shotPatch(
  key: keyof ShotDraft,
  draft: ShotDraft,
  shot: Shot,
  photo: boolean,
): { ok: true; patch: Record<string, unknown> } | { ok: false } {
  const before = shotDraft(shot)[key];
  const value = draft[key];
  // photo fields only travel for photo projects
  if (value === before || (PHOTO_KEYS.has(key) && !photo)) return { ok: true, patch: {} };
  if (key === 'takes_target') {
    const takes = parseTakes(String(value));
    if (takes === null && String(value).trim() !== '') return { ok: false };
    return { ok: true, patch: takes === (shot.takes_target ?? null) ? {} : { [key]: takes } };
  }
  if (typeof value !== 'string') return { ok: true, patch: { [key]: value } };
  if (hasVocabulary(key) && value.trim().length > VOCABULARY_MAX) return { ok: false };
  const next = NULLABLE_TEXT.has(key) ? nullable(value) : value.trim();
  return { ok: true, patch: { [key]: next } };
}

export interface RealityDraft {
  status: RealityStatus;
  note: string;
  /** A date chosen outright («checked today», «undo»); absent, the status decides it. */
  checkedOn?: string | null;
}

export function realityPatch(
  draft: RealityDraft,
  saved: Shot['reality'],
  today: string,
): Partial<ReturnType<typeof realityPayload>> {
  const note = draft.note.trim();
  const sameText = draft.status === saved.status && note === (saved.note ?? '').trim();
  if (draft.checkedOn !== undefined) {
    if (sameText && draft.checkedOn === saved.checked_on) return {};
    return { status: draft.status, note: note || null, checked_on: draft.checkedOn };
  }
  return sameText ? {} : realityPayload(draft.status, draft.note, today, saved);
}
