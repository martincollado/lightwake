// SPDX-License-Identifier: AGPL-3.0-or-later
// ADR-031 · Gear catalogue (E60-E64): the API's types and the small pure helpers the pages need.
// No JSX and no icon imports here, so `node --test` loads it. Nothing in this file is reality:
// the regime, the alerts and the lines «before leaving» are computed by the API; the web only
// lays them out (and masks serial numbers before they reach the page).

import { assetUrl } from './api.ts';
import type { FormatLocale } from './format.ts';
import { formatDay } from './format.ts';
import { fmt, plural } from './i18n/index.ts';

// ── Vocabulary (mirrors lightwake_domain.enums) ─────────────────────────────

export const GEAR_CATEGORIES = [
  'camera',
  'lens',
  'drone',
  'battery',
  'card',
  'microphone',
  'recorder',
  'tripod',
  'gimbal',
  'light',
  'filter',
  'accessory',
] as const;
export type GearCategory = (typeof GEAR_CATEGORIES)[number];

export const GEAR_STATUSES = ['ready', 'needs_attention', 'in_repair', 'lost', 'retired'] as const;
export type GearStatus = (typeof GEAR_STATUSES)[number];

export const DRONE_CLASSES = ['C0', 'C1', 'C2', 'C3', 'C4', 'C5', 'C6', 'legacy'] as const;
export type DroneClass = (typeof DRONE_CLASSES)[number];

export const MAINTENANCE_KINDS = [
  'firmware',
  'service',
  'repair',
  'cleaning',
  'calibration',
  'check',
  'other',
] as const;
export type MaintenanceKind = (typeof MAINTENANCE_KINDS)[number];

export const DOCUMENT_KINDS = [
  'operator_registration',
  'pilot_a1_a3',
  'pilot_a2',
  'insurance',
  'other',
] as const;
export type DocumentKind = (typeof DOCUMENT_KINDS)[number];

export type DocState = 'valid' | 'expiring' | 'expired' | 'undated';
export type AlertSeverity = 'error' | 'warn' | 'note';

export const isGearCategory = (v: unknown): v is GearCategory =>
  typeof v === 'string' && (GEAR_CATEGORIES as readonly string[]).includes(v);
export const isGearStatus = (v: unknown): v is GearStatus =>
  typeof v === 'string' && (GEAR_STATUSES as readonly string[]).includes(v);

/** Statuses a piece cannot be shot with (the day plan raises an error for them). */
export const UNAVAILABLE_STATUSES: readonly GearStatus[] = ['in_repair', 'lost', 'retired'];

// ── Wire types ───────────────────────────────────────────────────────────────

/** The regime of a drone in the open category, named and never granted (ADR-031 §3). */
export interface DroneProfile {
  subcategories: string[];
  outside_open: boolean;
  requirements: string[];
  summary_key: string;
}

export interface GearItem {
  id: string;
  category: GearCategory;
  name: string;
  brand: string | null;
  model: string | null;
  catalog_key: string | null;
  /**
   * Full on the sheet and the inventory; the list pages mask it before it reaches the browser.
   * Absent (like `aircraft_registration`, `notes` and `external_key`) on the pieces the API nests
   * in a kit, a shot or the day plan (`private=False`).
   */
  serial_number?: string | null;
  status: GearStatus;
  purchased_on: string | null;
  notes?: string | null;
  specs: Record<string, unknown>;
  photo_asset_id: string | null;
  photo_url: string | null;
  /** Sized renditions (AVIF/WebP at 320 and 640 px); the API falls back to the original. */
  photo_thumb_url?: string | null;
  photo_medium_url?: string | null;
  drone_class: DroneClass | null;
  weight_g: number | null;
  aircraft_registration?: string | null;
  charge_cycles: number | null;
  cycle_limit: number | null;
  firmware_version: string | null;
  firmware_checked_on: string | null;
  next_service_on: string | null;
  external_key?: string | null;
  /** Neutral chip text from the API ("24–70 mm f/2.8"); empty when nothing is known. */
  summary: string;
  created_at: string | null;
  updated_at: string | null;
  /** The regime of a drone, computed on read: `null` for other pieces and for a drone missing its class or weight. */
  profile: DroneProfile | null;
  /** Pending shots the piece is assigned to: only the inventory and the sheet carry it. */
  pending_shots?: number;
}

export interface GearAlert {
  id: string;
  kind: string;
  severity: AlertSeverity;
  item_id: string | null;
  document_id: string | null;
  params: Record<string, string>;
}

export interface GearMaintenance {
  id: string;
  kind: MaintenanceKind;
  done_on: string;
  firmware_version: string | null;
  next_due_on: string | null;
  note: string | null;
}

export interface GearDocument {
  id: string;
  kind: DocumentKind;
  holder: string | null;
  number: string | null;
  issuer: string | null;
  valid_until: string | null;
  item_id: string | null;
  notes: string | null;
  state: DocState;
}

export interface GearItemDetail extends GearItem {
  kits: { id: string; name: string }[];
  shots: { project_slug: string; project_title: string; code: string; shoot_status: string }[];
  maintenance: GearMaintenance[];
  documents: GearDocument[];
  alerts: GearAlert[];
}

export interface ChecklistLine {
  key: string;
  text_key: string;
  params: Record<string, string>;
  item_ids: string[];
}

export interface GearKit {
  id: string;
  name: string;
  description: string | null;
  items: GearItem[];
  /** The «before leaving» lines of the kit's pieces (computed on read). */
  checklist: ChecklistLine[];
  /** Pending shots that use any piece of the kit. */
  used_in_shots: number;
}

export interface GearChecklist {
  date: string | null;
  shots: string[];
  items: GearItem[];
  lines: ChecklistLine[];
}

export interface GearConflict {
  id: string;
  kind: string;
  severity: AlertSeverity;
  shots: string[];
  params: Record<string, string>;
}

export interface DroneCheck {
  date: string;
  drones: { item: GearItem; profile: DroneProfile | null }[];
  conflicts: GearConflict[];
  documents: GearDocument[];
}

export interface CatalogModel {
  key: string;
  brand: string;
  model: string;
  name: string;
  category: GearCategory;
  specs: Record<string, unknown>;
  weight_g: number | null;
  drone_class: DroneClass | null;
  source_url: string | null;
  summary: string;
  /** `seed`: the built-in list. `instance`: an accepted sheet of this instance (key `model:<id>`). */
  origin: 'seed' | 'instance';
  model_id: string | null;
  searched_at: string | null;
}

export interface ImportLine {
  raw: string;
  quantity: number;
  category: GearCategory;
  name: string;
  brand: string | null;
  model: string | null;
  catalog_key: string | null;
  serial_number: string | null;
  matched: boolean;
}

/** Body of POST /v1/gear and POST /v1/gear/from-catalog (the API refuses unknown fields). */
export interface GearItemBody {
  category: GearCategory;
  name: string;
  brand?: string | null;
  model?: string | null;
  serial_number?: string | null;
  status?: GearStatus;
  purchased_on?: string | null;
  notes?: string | null;
  drone_class?: DroneClass | null;
  weight_g?: number | null;
  aircraft_registration?: string | null;
  charge_cycles?: number | null;
  cycle_limit?: number | null;
  firmware_version?: string | null;
  firmware_checked_on?: string | null;
  next_service_on?: string | null;
}

export type GearItemPatchBody = Partial<GearItemBody>;

export interface GearDocumentBody {
  kind: DocumentKind;
  holder: string | null;
  number: string | null;
  issuer: string | null;
  valid_until: string | null;
  item_id: string | null;
  notes: string | null;
}

// ── Masking ──────────────────────────────────────────────────────────────────

const DOTS = '•••';

/** `5012•••887`: enough to tell two pieces apart, never the whole number. */
export function maskSerial(value: string | null | undefined): string | null {
  const v = value?.trim();
  if (!v) return null;
  if (v.length >= 9) return `${v.slice(0, 4)}${DOTS}${v.slice(-3)}`;
  if (v.length >= 5) return `${v.slice(0, 2)}${DOTS}${v.slice(-2)}`;
  return DOTS;
}

/** Document numbers: a short one is shown whole, a long one keeps its start. */
export function maskNumber(value: string | null | undefined): string | null {
  const v = value?.trim();
  if (!v) return null;
  if (v.length <= 6) return v;
  return `${v.slice(0, Math.ceil(v.length * 0.7))}${DOTS}`;
}

/** The list pages hand the browser pieces with the serial and the aircraft registration masked. */
export function maskedItem<T extends GearItem>(item: T): T {
  return {
    ...item,
    serial_number: maskSerial(item.serial_number),
    aircraft_registration: maskSerial(item.aircraft_registration),
  };
}

// ── Filtering, counting and grouping ─────────────────────────────────────────

/** Chips that join several categories under one name (the design's «Sonido»). */
export const CATEGORY_GROUPS: Record<string, readonly GearCategory[]> = {
  sound: ['microphone', 'recorder'],
};

/** The categories a `categoria` query value stands for; `null` for none or an unknown value. */
export function categoriesOf(value: string | null | undefined): readonly GearCategory[] | null {
  if (!value) return null;
  const group = CATEGORY_GROUPS[value];
  if (group) return group;
  return isGearCategory(value) ? [value] : null;
}

export interface GearFilter {
  category?: string | null;
  status?: string | null;
  q?: string | null;
}

const haystack = (item: GearItem): string =>
  [item.name, item.brand, item.model, item.serial_number]
    .filter((x): x is string => Boolean(x))
    .join(' ')
    .toLowerCase();

/** Same rule as the API's `q`: every word must be in the name, brand, model or serial. */
export function filterItems<T extends GearItem>(items: readonly T[], filter: GearFilter): T[] {
  const categories = categoriesOf(filter.category);
  const status = isGearStatus(filter.status) ? filter.status : null;
  const words = (filter.q ?? '').toLowerCase().split(/\s+/).filter(Boolean);
  return items.filter((item) => {
    if (categories && !categories.includes(item.category)) return false;
    if (status && item.status !== status) return false;
    if (words.length === 0) return true;
    const text = haystack(item);
    return words.every((w) => text.includes(w));
  });
}

/** Chips of the inventory, in catalogue order, only for what the workspace actually has. */
export function chipCounts(items: readonly GearItem[]): { key: string; count: number }[] {
  const byCategory = new Map<GearCategory, number>();
  for (const item of items) byCategory.set(item.category, (byCategory.get(item.category) ?? 0) + 1);
  const out: { key: string; count: number }[] = [];
  const grouped = new Set<GearCategory>(Object.values(CATEGORY_GROUPS).flat());
  for (const category of GEAR_CATEGORIES) {
    if (grouped.has(category)) {
      const [groupKey, members] =
        Object.entries(CATEGORY_GROUPS).find(([, m]) => m.includes(category)) ?? [];
      if (!groupKey || !members || members[0] !== category) continue;
      const count = members.reduce((n, c) => n + (byCategory.get(c) ?? 0), 0);
      if (count > 0) out.push({ key: groupKey, count });
      continue;
    }
    const count = byCategory.get(category) ?? 0;
    if (count > 0) out.push({ key: category, count });
  }
  return out;
}

/** Pieces grouped by category in the catalogue's order; empty categories are left out. */
export function groupByCategory<T extends GearItem>(
  items: readonly T[],
): { category: GearCategory; items: T[] }[] {
  const out: { category: GearCategory; items: T[] }[] = [];
  for (const category of GEAR_CATEGORIES) {
    const own = items.filter((i) => i.category === category);
    if (own.length > 0) out.push({ category, items: own });
  }
  return out;
}

// ── Display ──────────────────────────────────────────────────────────────────

/** `sony-e` becomes `E`, `canon-rf` becomes `RF`: the brand is already on the line below. */
export function mountLabel(mount: string): string {
  const tail = mount.includes('-') ? mount.slice(mount.indexOf('-') + 1) : mount;
  return tail.toUpperCase();
}

export interface SpecLine {
  text: string;
  /** The line is an alert (cycles near or over the limit, ...). */
  tone: 'normal' | 'warn';
}

/**
 * The «Ficha» column: the API's summary when it has one, otherwise the cycles of a battery or
 * the mount and sensor of a camera. Never invented: an unknown value gives an empty line.
 */
export function specLine(
  item: GearItem,
  copy: { cycles: string; cyclesNoLimit: string },
  cyclesAlert = false,
): SpecLine {
  if (item.category === 'battery' && item.charge_cycles != null) {
    const text = item.cycle_limit
      ? fmt(copy.cycles, { cycles: item.charge_cycles, limit: item.cycle_limit })
      : fmt(copy.cyclesNoLimit, { cycles: item.charge_cycles });
    return { text, tone: cyclesAlert ? 'warn' : 'normal' };
  }
  if (item.summary) return { text: item.summary, tone: 'normal' };
  if (item.category === 'camera') {
    const mount = typeof item.specs.mount === 'string' ? mountLabel(item.specs.mount) : '';
    const sensor =
      typeof item.specs.sensor === 'string' ? item.specs.sensor.replace(/_/g, ' ') : '';
    return { text: [mount, sensor].filter(Boolean).join(' · '), tone: 'normal' };
  }
  return { text: '', tone: 'normal' };
}

/** Tailwind classes (tokens only) per status: colour is never the only signal, the badge has an icon. */
export const STATUS_TONE: Record<GearStatus, string> = {
  ready: 'border-ok text-ok',
  needs_attention: 'border-warn text-warn',
  in_repair: 'border-destructive text-destructive',
  lost: 'border-destructive text-destructive',
  retired: 'border-control-border text-fg-muted',
};

export const DOC_STATE_TONE: Record<DocState, string> = {
  valid: 'border-ok text-ok',
  expiring: 'border-warn text-warn',
  expired: 'border-destructive text-destructive',
  undated: 'border-warn text-warn',
};

export const SEVERITY_TONE: Record<AlertSeverity, string> = {
  error: 'text-destructive',
  warn: 'text-warn',
  note: 'text-fg-muted',
};

const SEVERITY_RANK: Record<AlertSeverity, number> = { error: 0, warn: 1, note: 2 };

// ── Alerts ───────────────────────────────────────────────────────────────────

export interface AlertCopy {
  kind: Record<string, { title: string; detail: string }>;
  when: {
    inDays: { one: string; other: string };
    agoDays: { one: string; other: string };
    today: string;
  };
  actions: Record<'openSheet' | 'openPapers' | 'renew' | 'logFirmware', string>;
  covers: { workspace: string; item: string };
}

export type AlertAction = keyof AlertCopy['actions'];

export interface AlertRow {
  id: string;
  kind: string;
  severity: AlertSeverity;
  title: string;
  detail: string;
  actionLabel: string;
  href: string;
}

const PAST_KINDS = new Set(['service_due', 'firmware_stale']);
const FUTURE_KINDS = new Set(['service_soon', 'doc_expiring']);

function relative(
  copy: AlertCopy['when'],
  locale: FormatLocale,
  kind: string,
  days: number | null,
): string {
  if (days === null) return '';
  if (days === 0) return copy.today;
  if (PAST_KINDS.has(kind)) return plural(locale, copy.agoDays, days);
  if (FUTURE_KINDS.has(kind)) return plural(locale, copy.inDays, days);
  return '';
}

const num = (value: string | undefined): number | null => {
  if (value === undefined || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
};

function actionFor(alert: GearAlert): { action: AlertAction; href: string } {
  const sheet = alert.item_id ? `/material/${encodeURIComponent(alert.item_id)}` : '/material';
  switch (alert.kind) {
    case 'firmware_stale':
    case 'firmware_unknown':
    case 'firmware_outdated':
      return { action: 'logFirmware', href: `${sheet}?mantenimiento=firmware` };
    case 'doc_expired':
      return { action: 'renew', href: '/material/papeles' };
    case 'doc_expiring':
    case 'doc_undated':
      return { action: 'openPapers', href: '/material/papeles' };
    default:
      return { action: 'openSheet', href: sheet };
  }
}

/**
 * The alerts of the workspace as rows of text, most severe first. Paper alerts look their paper
 * up (number, what it covers); a missing paper or piece just leaves that part out.
 */
export function buildAlertRows(
  alerts: readonly GearAlert[],
  ctx: {
    items: readonly Pick<GearItem, 'id' | 'name'>[];
    documents: readonly GearDocument[];
    copy: AlertCopy;
    locale: FormatLocale;
    statusLabels: Record<string, string>;
    docKindLabels: Record<string, string>;
  },
): AlertRow[] {
  const names = new Map(ctx.items.map((i) => [i.id, i.name]));
  const docs = new Map(ctx.documents.map((d) => [d.id, d]));
  const sorted = [...alerts].sort(
    (a, b) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] || a.id.localeCompare(b.id),
  );
  return sorted.map((alert) => {
    const p = alert.params;
    const template = ctx.copy.kind[alert.kind];
    const doc = alert.document_id ? docs.get(alert.document_id) : undefined;
    const days = num(p.days);
    const limit = num(p.limit);
    const cycles = num(p.cycles);
    const covers = !doc
      ? ''
      : doc.item_id
        ? fmt(ctx.copy.covers.item, { name: names.get(doc.item_id) ?? '' })
        : ctx.copy.covers.workspace;
    const vars = {
      name: p.name ?? names.get(alert.item_id ?? '') ?? '',
      doc: ctx.docKindLabels[doc?.kind ?? p.kind ?? ''] ?? p.kind ?? '',
      date: p.date ? formatDay(ctx.locale, p.date) : '',
      when: relative(ctx.copy.when, ctx.locale, alert.kind, days),
      cycles: p.cycles ?? '',
      limit: p.limit ?? '',
      pct: limit && cycles != null ? Math.round((cycles / limit) * 100) : '',
      shots: p.shots ?? '',
      current: p.current ?? '',
      latest: p.latest ?? '',
      // Mid-sentence: «Mini 4 Pro · en reparación, con planos pendientes».
      status: (ctx.statusLabels[p.status ?? ''] ?? p.status ?? '').toLocaleLowerCase(ctx.locale),
    };
    // The title of an expiring paper says «in N days», so its detail carries the date.
    const extra = [
      maskNumber(doc?.number),
      covers,
      alert.kind === 'doc_expiring' ? vars.date : null,
    ]
      .filter(Boolean)
      .join(' · ');
    const { action, href } = actionFor(alert);
    return {
      id: alert.id,
      kind: alert.kind,
      severity: alert.severity,
      title: template ? fmt(template.title, vars) : alert.kind,
      detail: template ? fmt(template.detail, { ...vars, extra }) : '',
      actionLabel: ctx.copy.actions[action],
      href,
    };
  });
}

// ── Papers and regime ────────────────────────────────────────────────────────

export type RequirementState = 'ok' | 'expiring' | 'expired' | 'missing' | 'check' | 'note';

/** Paper kinds that satisfy a requirement of the regime; `null` when no paper can. */
const REQUIREMENT_KINDS: Record<string, readonly DocumentKind[] | null> = {
  operator_registration: ['operator_registration'],
  pilot_a1_a3: ['pilot_a1_a3'],
  pilot_a2_or_a1_a3: ['pilot_a2', 'pilot_a1_a3'],
  insurance: ['insurance'],
  remote_id: null,
  operational_authorisation: null,
  no_pilot_cert_under_250: null,
};

export interface RequirementRow {
  key: string;
  state: RequirementState;
  /** The paper that settles it (the best one), if any. */
  document: GearDocument | null;
}

const STATE_ORDER: DocState[] = ['valid', 'expiring', 'expired', 'undated'];

/**
 * Crosses the regime's requirements with the papers that cover the piece (its own or the whole
 * operation's). Undated never counts as in force, exactly as the API does. Requirements no paper
 * can settle (remote identification, the authorisation) stay «check it».
 */
export function crossRequirements(
  requirements: readonly string[],
  documents: readonly GearDocument[],
  itemId: string,
): RequirementRow[] {
  return requirements.map((key) => {
    const kinds = key in REQUIREMENT_KINDS ? REQUIREMENT_KINDS[key] : null;
    if (kinds === undefined || kinds === null) {
      return { key, state: key === 'no_pilot_cert_under_250' ? 'note' : 'check', document: null };
    }
    const covering = documents
      .filter((d) => kinds.includes(d.kind) && (d.item_id === null || d.item_id === itemId))
      .sort((a, b) => STATE_ORDER.indexOf(a.state) - STATE_ORDER.indexOf(b.state));
    const best = covering[0] ?? null;
    if (!best) return { key, state: 'missing', document: null };
    if (best.state === 'valid') return { key, state: 'ok', document: best };
    if (best.state === 'expiring') return { key, state: 'expiring', document: best };
    // expired, or undated (never in force)
    return { key, state: 'expired', document: best };
  });
}

/** `A2 o A3`, `A1`, or an empty string when the drone sits outside the open category. */
export function subcategoryLabel(profile: DroneProfile | null | undefined, or: string): string {
  if (!profile || profile.outside_open) return '';
  return profile.subcategories.join(` ${or} `);
}

/** Papers that cover a piece: its own, and (for a drone) the ones of the whole operation. */
export function papersCovering(
  item: Pick<GearItem, 'id' | 'category'>,
  documents: readonly GearDocument[],
): GearDocument[] {
  return documents.filter(
    (d) => d.item_id === item.id || (d.item_id === null && item.category === 'drone'),
  );
}

// ── Specs of the sheet ───────────────────────────────────────────────────────

export function specValue(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (Array.isArray(value)) return value.map(specValue).filter(Boolean).join(', ');
  if (typeof value === 'boolean') return '';
  if (typeof value === 'object') return '';
  return String(value);
}

/** Rows of «Ficha técnica»: the known spec keys get a translated label, the rest a readable key. */
export function specRows(
  specs: Record<string, unknown>,
  labels: Record<string, string>,
): { key: string; label: string; value: string }[] {
  return Object.entries(specs)
    .map(([key, raw]) => ({
      key,
      label: labels[key] ?? key.replace(/_/g, ' '),
      value: specValue(raw),
    }))
    .filter((row) => row.value !== '');
}

// ── Lines «before leaving» ───────────────────────────────────────────────────

/** The sentence of a generated line; an unknown key falls back to the key itself. */
export function checklistText(copy: Record<string, string>, line: ChecklistLine): string {
  const template = copy[line.text_key];
  if (!template) return line.text_key;
  return fmt(template, line.params);
}

// ── Pickers ──────────────────────────────────────────────────────────────────

/** Pieces for a picker: filtered by the typed text, grouped by category, retired ones left out. */
export function pickerGroups<T extends GearItem>(
  items: readonly T[],
  query: string,
): { category: GearCategory; items: T[] }[] {
  const live = items.filter((i) => i.status !== 'retired');
  return groupByCategory(filterItems(live, { q: query }));
}

/** Kits whose name or any piece matches the typed text (all of them when nothing is typed). */
export function pickerKits(kits: readonly GearKit[], query: string): GearKit[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return [...kits];
  return kits.filter((kit) => {
    const text = [kit.name, ...kit.items.map((i) => i.name)].join(' ').toLowerCase();
    return words.every((w) => text.includes(w));
  });
}

/** `3 piezas · Mavic 3 Pro, Batería…`: the second line of a kit in the list. */
export function kitSubline(kit: GearKit, piecesLabel: string, max = 3): string {
  const names = kit.items.slice(0, max).map((i) => i.name);
  const more = kit.items.length > max ? '…' : '';
  return [piecesLabel, names.length > 0 ? `${names.join(', ')}${more}` : '']
    .filter(Boolean)
    .join(' · ');
}

/** Moves one element of a list by `delta` places (clamped); the list is not changed. */
export function moveItem<T>(list: readonly T[], from: number, delta: number): T[] {
  const to = Math.max(0, Math.min(list.length - 1, from + delta));
  const out = [...list];
  if (from < 0 || from >= out.length || to === from) return out;
  const [moved] = out.splice(from, 1);
  if (moved !== undefined) out.splice(to, 0, moved);
  return out;
}

/** Pieces that are not retired and not already in `taken`, for «Añadir piezas» to a kit. */
export function addablePieces<T extends GearItem>(
  items: readonly T[],
  taken: readonly string[],
): T[] {
  const set = new Set(taken);
  return items.filter((i) => i.status !== 'retired' && !set.has(i.id));
}

/** Names of the kits each piece belongs to (the «Kits» column of the inventory). */
export function kitNamesByItem(kits: readonly GearKit[]): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const kit of kits) {
    for (const item of kit.items) {
      out.set(item.id, [...(out.get(item.id) ?? []), kit.name]);
    }
  }
  return out;
}

/** Alert kinds per piece, so the list can tint a battery near its limit. */
export function alertKindsByItem(alerts: readonly GearAlert[]): Map<string, Set<string>> {
  const out = new Map<string, Set<string>>();
  for (const alert of alerts) {
    if (!alert.item_id) continue;
    const set = out.get(alert.item_id) ?? new Set<string>();
    set.add(alert.kind);
    out.set(alert.item_id, set);
  }
  return out;
}

/** `ISO day or empty string` from a date input; the API wants null for «no date». */
export const dateOrNull = (value: string): string | null => (value.trim() === '' ? null : value);

/** A positive whole number from a text field, or null. */
export function intOrNull(value: string): number | null {
  const n = Number.parseInt(value, 10);
  return Number.isFinite(n) && n >= 0 ? n : null;
}

/** Whole-day distance from `today` (both ISO days); negative when `iso` is in the past. */
export function daysFrom(iso: string, today: string): number {
  const a = Date.parse(`${iso}T00:00:00Z`);
  const b = Date.parse(`${today}T00:00:00Z`);
  return Math.round((a - b) / 86_400_000);
}

/**
 * After the server changed a record under an open form: keep what the user typed in a field they
 * edited, unless the server moved that field too (then the server wins, so a stale value is never
 * written back). Untouched fields take the fresh value.
 */
export function rebaseEdits<T extends object>(before: T, current: T, fresh: T): T {
  const out = { ...fresh };
  for (const key of Object.keys(fresh) as (keyof T)[]) {
    if (current[key] !== before[key] && fresh[key] === before[key]) out[key] = current[key];
  }
  return out;
}

// ── Photo of a piece ─────────────────────────────────────────────────────────

/** What the API accepts as a photo (`media.IMAGE_MIMES`) and its ceiling (`media.MAX_UPLOAD`). */
export const GEAR_PHOTO_MIMES = ['image/png', 'image/jpeg', 'image/webp'] as const;
export const GEAR_PHOTO_MAX_BYTES = 50 * 1024 * 1024;
export const GEAR_THUMB_WIDTH = 320;
export const GEAR_MEDIUM_WIDTH = 640;

/** Why a file cannot be a photo, checked before any bytes travel; `null` when it can. */
export function photoProblem(file: { type: string; size: number }): 'type' | 'size' | null {
  if (!(GEAR_PHOTO_MIMES as readonly string[]).includes(file.type)) return 'type';
  if (file.size > GEAR_PHOTO_MAX_BYTES) return 'size';
  return null;
}

/** The photo at a rendition width (the list's thumbnail, the sheet's preview); `null` without one. */
export function photoSrc(
  item: { photo_asset_id: string | null },
  width: number = GEAR_MEDIUM_WIDTH,
): string | null {
  return item.photo_asset_id ? assetUrl(item.photo_asset_id, width) : null;
}

/** The job behind a pasted photo link (`POST .../photo/from-url`). A refused link is `failed`. */
export interface GearPhotoJob {
  id: string;
  status: 'pending' | 'running' | 'done' | 'failed';
  error: string | null;
}

export const isPhotoJobFinished = (job: Pick<GearPhotoJob, 'status'>): boolean =>
  job.status === 'done' || job.status === 'failed';

/** How often and for how long the sheet asks about the job before it says it is taking long. */
export const PHOTO_JOB_POLL_MS = 1500;
export const PHOTO_JOB_MAX_POLLS = 60;

/**
 * What the sheet sends for a pasted link: trimmed, a bare `host/path` gets `https://`. `null` when
 * it is not an http(s) address (the API checks again and the worker vets every hop).
 */
export function photoLink(raw: string): string | null {
  const text = raw.trim();
  if (!text || /\s/.test(text)) return null;
  const candidate = /^[a-z][a-z0-9+.-]*:/i.test(text) ? text : `https://${text}`;
  try {
    const url = new URL(candidate);
    if ((url.protocol !== 'https:' && url.protocol !== 'http:') || !url.hostname) return null;
    if (url.username || url.password) return null;
    return url.toString();
  } catch {
    return null;
  }
}
