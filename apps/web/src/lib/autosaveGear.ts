// SPDX-License-Identifier: AGPL-3.0-or-later
// What a change on a piece of gear, a drone paper or a kit means. Something typed that does not
// read (a weight with letters) is refused, never turned into «empty».
import type {
  DocumentKind,
  DroneClass,
  GearDocument,
  GearDocumentBody,
  GearItemDetail,
  GearItemPatchBody,
  GearStatus,
} from './gear.ts';

export interface GearForm {
  name: string;
  brand: string;
  model: string;
  serial: string;
  registration: string;
  droneClass: DroneClass | '';
  weight: string;
  nextService: string;
  cycles: string;
  cycleLimit: string;
  status: GearStatus;
  purchased: string;
  notes: string;
}

export const gearForm = (item: GearItemDetail): GearForm => ({
  name: item.name,
  brand: item.brand ?? '',
  model: item.model ?? '',
  serial: item.serial_number ?? '',
  registration: item.aircraft_registration ?? '',
  droneClass: item.drone_class ?? '',
  weight: item.weight_g != null ? String(item.weight_g) : '',
  nextService: item.next_service_on ?? '',
  cycles: item.charge_cycles != null ? String(item.charge_cycles) : '',
  cycleLimit: item.cycle_limit != null ? String(item.cycle_limit) : '',
  status: item.status,
  purchased: item.purchased_on ?? '',
  notes: item.notes ?? '',
});

export type GearProblem = 'name' | 'count' | 'positive' | 'date';

const orNull = (value: string) => (value.trim() === '' ? null : value.trim());

/** A whole number from `min` up; `null` when emptied, `undefined` when it does not read. */
export function wholeOrNull(text: string, min: number): number | null | undefined {
  const value = text.trim();
  if (value === '') return null;
  if (!/^\d{1,9}$/.test(value)) return undefined;
  const n = Number(value);
  return n >= min ? n : undefined;
}

/** A date from a date field; a year still being typed is refused. */
export function dateOrNull(value: string): string | null | undefined {
  if (value === '') return null;
  return /^\d{4}-\d{2}-\d{2}$/.test(value) && value >= '1900' ? value : undefined;
}

type Mapped<P> = { ok: true; patch: P } | { ok: false; problem: GearProblem };

const TEXT = {
  brand: 'brand',
  model: 'model',
  serial: 'serial_number',
  registration: 'aircraft_registration',
  notes: 'notes',
} as const;
const NUMBER = {
  weight: ['weight_g', 1],
  cycles: ['charge_cycles', 0],
  cycleLimit: ['cycle_limit', 1],
} as const;
const DATE = { nextService: 'next_service_on', purchased: 'purchased_on' } as const;

export function gearPatch(
  field: keyof GearForm,
  draft: GearForm,
  row: GearItemDetail,
): Mapped<GearItemPatchBody> {
  const send = (key: keyof GearItemPatchBody, value: unknown): Mapped<GearItemPatchBody> => ({
    ok: true,
    patch: value === (row[key as keyof GearItemDetail] ?? null) ? {} : { [key]: value },
  });
  switch (field) {
    case 'name': {
      const name = draft.name.trim();
      return name ? send('name', name) : { ok: false, problem: 'name' };
    }
    case 'droneClass':
      return send('drone_class', draft.droneClass || null);
    case 'status':
      return send('status', draft.status);
    case 'weight':
    case 'cycles':
    case 'cycleLimit': {
      const [key, min] = NUMBER[field];
      const value = wholeOrNull(draft[field], min);
      if (value === undefined) return { ok: false, problem: min === 0 ? 'count' : 'positive' };
      return send(key, value);
    }
    case 'nextService':
    case 'purchased': {
      const value = dateOrNull(draft[field]);
      if (value === undefined) return { ok: false, problem: 'date' };
      return send(DATE[field], value);
    }
    default:
      return send(TEXT[field], orNull(draft[field]));
  }
}

export interface PaperForm {
  kind: DocumentKind;
  holder: string;
  number: string;
  issuer: string;
  validUntil: string;
  itemId: string;
  notes: string;
}

export const paperForm = (doc: GearDocument): PaperForm => ({
  kind: doc.kind,
  holder: doc.holder ?? '',
  number: doc.number ?? '',
  issuer: doc.issuer ?? '',
  validUntil: doc.valid_until ?? '',
  itemId: doc.item_id ?? '',
  notes: doc.notes ?? '',
});

/** The whole body the API takes, for a new paper or to lay a change over a stored one. */
export const paperBody = (form: PaperForm): GearDocumentBody => ({
  kind: form.kind,
  holder: orNull(form.holder),
  number: orNull(form.number),
  issuer: orNull(form.issuer),
  valid_until: form.validUntil || null,
  item_id: form.itemId || null,
  notes: orNull(form.notes),
});

const PAPER_KEY = {
  kind: 'kind',
  holder: 'holder',
  number: 'number',
  issuer: 'issuer',
  validUntil: 'valid_until',
  itemId: 'item_id',
  notes: 'notes',
} as const;

export function paperPatch(
  field: keyof PaperForm,
  draft: PaperForm,
  row: GearDocument,
): Mapped<Partial<GearDocumentBody>> {
  if (field === 'validUntil' && dateOrNull(draft.validUntil) === undefined) {
    return { ok: false, problem: 'date' };
  }
  const key = PAPER_KEY[field];
  const value = paperBody(draft)[key];
  return { ok: true, patch: value === (row[key] ?? null) ? {} : { [key]: value } };
}

export function kitPatch(
  field: 'name' | 'description',
  draft: { name: string; description: string },
  row: { name: string; description: string | null },
): Mapped<{ name?: string; description?: string | null }> {
  if (field === 'name') {
    const name = draft.name.trim();
    if (!name) return { ok: false, problem: 'name' };
    return { ok: true, patch: name === row.name ? {} : { name } };
  }
  const description = orNull(draft.description);
  return { ok: true, patch: description === (row.description ?? null) ? {} : { description } };
}
