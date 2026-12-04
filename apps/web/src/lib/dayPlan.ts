// SPDX-License-Identifier: AGPL-3.0-or-later
// M6 · Day plan: the API's types and the small pure helpers the page and the import need.
// Times are proposals computed from the light a shot asks for; none of them is stored data.

import type { FormatLocale } from './format.ts';
import { formatClock, formatDay } from './format.ts';
import type { ChecklistLine } from './gear.ts';
import { fmt } from './i18n/index.ts';
import { type SunSegment, sunSegments } from './sun.ts';
import type {
  DeliveryTarget,
  Orientation,
  RealityStatus,
  SunWindow,
  WeatherBlock,
  WeatherLevel,
  WeatherSummary,
} from './types.ts';

export type PlanState = 'proposed' | 'daylight' | 'no_sun';
export type PlanScope = 'dated' | 'weekday' | 'open';
export type ConflictSeverity = 'error' | 'warn' | 'note';

export interface PlanShot {
  code: string;
  what: string;
  site: string;
  scope: PlanScope;
  location_id: string | null;
  location_name: string | null;
  state: PlanState;
  proposed_at: string | null;
  light_kind: 'golden' | 'blue' | 'night' | null;
  spans: { kind: string; start: string; end: string }[];
  reality: { status: RealityStatus; note: string | null };
  shoot_status: 'pending' | 'shot' | 'discarded';
  /** Without this shot there is no film: the plan and the guide put it first. */
  essential?: boolean;
  /** Photo-only fields (ADR-007); null on a video project or when none is set. */
  photo?: {
    orientation: Orientation | null;
    takes_target: number | null;
    delivery_target: DeliveryTarget | null;
    delivery: string | null;
  } | null;
  tide: { status: 'check'; condition: string } | null;
  /** ADR-037: the table prediction at the shot's time, or why there is none («compruébalo»). */
  tide_forecast?: {
    status: string;
    state?: 'rising' | 'falling';
    height_m?: number;
    next?: { type: 'high' | 'low'; time: string; tz: string };
    station?: { name: string } | null;
  } | null;
  permits: { entity: string; status: string; on_date: string | null }[];
  persons: { name: string; role: string; image_release: string }[];
  weather: { level: WeatherLevel; summary: WeatherSummary | null } | null;
  /** ADR-031: the pieces assigned to the shot (no serial numbers travel here). */
  gear?: { id: string; name: string; category: string; status: string; summary: string }[];
}

export interface PlanLocation {
  id: string;
  name: string;
  lat: number | null;
  lon: number | null;
  timezone: string;
  sun: { sunrise: string | null; sunset: string | null; windows: SunWindow[] } | null;
  weather: WeatherBlock | null;
}

export interface PlanConflict {
  id: string;
  kind: string;
  severity: ConflictSeverity;
  shots: string[];
  params: Record<string, string>;
}

export interface PlanVisit {
  location_id: string | null;
  location_name: string | null;
  start: string | null;
  codes: string[];
}

export interface DayPlan {
  project: string;
  date: string;
  timezone: string;
  status: 'ok' | 'no_shots';
  dates: { date: string; shots: number }[];
  sun: { location_id: string; sunrise: string | null; sunset: string | null } | null;
  locations: Record<string, PlanLocation>;
  visits: PlanVisit[];
  shots: PlanShot[];
  /** The day's essential shots: how many, how many are shot and the codes still pending. */
  essentials?: { total: number; shot: number; pending: string[] };
  conflicts: PlanConflict[];
  /** ADR-031: the lines «before leaving» generated from the gear of the pending shots. */
  gear_checklist?: { date: string | null; shots: string[]; lines: ChecklistLine[] };
  people: { name: string; role: string; image_release: string; shots: string[] }[];
  permits: { entity: string; status: string; on_date: string | null; shots: string[] }[];
  tide: { status: 'check' };
  network_enabled: boolean;
  attribution: string | null;
  /** Absent from an API older than the web: the plan then shows `attribution` as plain text. */
  attribution_url?: string | null;
  weather_source_name?: string | null;
  /** How many days ahead the instance's forecast reaches; absent from an older API. */
  horizon_days?: number;
}

export interface ProgressResult {
  format: string;
  project: string;
  applied: string[];
  unchanged: string[];
  skipped_discarded: string[];
  snapshot_id: string | null;
}

export const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** True for a real calendar day (`2026-02-30` is not). */
export function isIsoDay(value: string): boolean {
  if (!DATE_RE.test(value)) return false;
  const d = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === value;
}

/** `miércoles 25 de noviembre` / `Wednesday, November 25`, from a bare ISO day. */
export function formatLongDay(locale: FormatLocale, day: string): string {
  const date = new Date(`${day}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return '—';
  return new Intl.DateTimeFormat(locale, {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    timeZone: 'UTC',
  }).format(date);
}

/** The segments of a place's day bar, in the place's own zone. */
export function bandsOf(location: PlanLocation): SunSegment[] {
  const sun = location.sun;
  if (!sun?.sunrise || !sun.sunset) return [];
  return sunSegments(
    {
      sunrise: sun.sunrise,
      sunset: sun.sunset,
      noon: sun.sunrise,
      noon_elevation: 0,
      windows: sun.windows,
    },
    location.timezone,
  );
}

/** A visit with its shots in order, ready to render. */
export function visitsWithShots(plan: DayPlan): { visit: PlanVisit; shots: PlanShot[] }[] {
  const byCode = new Map(plan.shots.map((s) => [s.code, s]));
  return plan.visits.map((visit) => ({
    visit,
    shots: visit.codes.map((c) => byCode.get(c)).filter((s): s is PlanShot => s !== undefined),
  }));
}

/** The query value of the day plan's «only essentials» filter (`?solo=imprescindibles`). */
export const ESSENTIAL_FILTER = 'imprescindibles';

export interface EssentialsView {
  total: number;
  shot: number;
  pending: string[];
  /** 0 to 100, for the progress bar. */
  percent: number;
  /** The first pending essential shot that has a light window, and when that light ends. */
  lightEnds: { code: string; at: string; tz: string } | null;
}

/** How the day's essentials stand, from the shots themselves (a discarded shot is not counted, so
 * «X of Y» never waits for a shot that will not be made). */
export function essentialsOf(plan: DayPlan): EssentialsView {
  const essential = plan.shots.filter((s) => s.essential && s.shoot_status !== 'discarded');
  const pending = essential.filter((s) => s.shoot_status === 'pending');
  const shot = essential.length - pending.length;
  let lightEnds: EssentialsView['lightEnds'] = null;
  for (const s of pending) {
    const last = s.spans.at(-1);
    if (last) {
      const tz = s.location_id ? plan.locations[s.location_id]?.timezone : undefined;
      lightEnds = { code: s.code, at: last.end, tz: tz ?? plan.timezone };
      break;
    }
  }
  return {
    total: essential.length,
    shot,
    pending: pending.map((s) => s.code),
    percent: essential.length ? Math.round((shot / essential.length) * 100) : 0,
    lightEnds,
  };
}

/** The visits with only their essential shots; a visit left empty drops out. */
export function onlyEssentials(
  groups: { visit: PlanVisit; shots: PlanShot[] }[],
): { visit: PlanVisit; shots: PlanShot[] }[] {
  return groups
    .map((g) => ({ ...g, shots: g.shots.filter((s) => s.essential) }))
    .filter((g) => g.shots.length > 0);
}

export interface LightGroup {
  /** `blue`, `golden`, `night`, `daylight` (no time) or `none` (no sun for the place). */
  kind: string;
  /** The proposed start of the group's first shot (an ISO instant), null when no time is proposed. */
  at: string | null;
  tz: string;
  shots: PlanShot[];
}

/** Two proposals more than this far apart are not one band (a morning blue hour is not the evening one). */
const BAND_GAP_MS = 6 * 3_600_000;

function groupKind(shot: PlanShot): string {
  if (shot.state === 'proposed' && shot.light_kind) return shot.light_kind;
  return shot.state === 'daylight' ? 'daylight' : 'none';
}

/**
 * The shots in the order of the plan, grouped by the light they ask for: «07:50 Hora azul». Only
 * neighbours with the same light and a proposal within a few hours of each other join; the plan is
 * already in time order, so this never reorders. The start is the group's first proposal.
 */
export function lightGroups(plan: DayPlan, shots: PlanShot[]): LightGroup[] {
  const out: LightGroup[] = [];
  for (const shot of shots) {
    const kind = groupKind(shot);
    const last = out.at(-1);
    const tz = (shot.location_id && plan.locations[shot.location_id]?.timezone) || plan.timezone;
    const apart =
      last?.at && shot.proposed_at
        ? Math.abs(Date.parse(shot.proposed_at) - Date.parse(last.at)) > BAND_GAP_MS
        : false;
    if (last && last.kind === kind && !apart) {
      last.shots.push(shot);
    } else {
      out.push({
        kind,
        at: kind === 'daylight' || kind === 'none' ? null : shot.proposed_at,
        tz,
        shots: [shot],
      });
    }
  }
  return out;
}

/** The light window of a proposed shot as «07:50–08:25» in its place's zone; null with no proposal. */
export function proposedRange(locale: FormatLocale, shot: PlanShot, plan: DayPlan): string | null {
  if (shot.state !== 'proposed' || !shot.proposed_at) return null;
  const at = Date.parse(shot.proposed_at);
  const span = shot.spans.find((s) => Date.parse(s.start) === at);
  if (!span) return null;
  const tz = (shot.location_id && plan.locations[shot.location_id]?.timezone) || plan.timezone;
  return `${formatClock(locale, span.start, tz)}–${formatClock(locale, span.end, tz)}`;
}

/** The shots the filter hides, for the foot «4 hidden: V3, V7…». */
export function hiddenCodes(plan: DayPlan): string[] {
  return plan.shots.filter((s) => !s.essential).map((s) => s.code);
}

/** The clock time of a proposal in its place's zone, or null when no time is proposed. */
export function proposedClock(locale: FormatLocale, shot: PlanShot, plan: DayPlan): string | null {
  if (shot.state !== 'proposed' || !shot.proposed_at) return null;
  const tz = shot.location_id ? plan.locations[shot.location_id]?.timezone : plan.timezone;
  return formatClock(locale, shot.proposed_at, tz ?? plan.timezone);
}

interface ConflictCopy {
  kinds: Record<string, string>;
  window: Record<string, string>;
  /** Status labels: permit statuses (`enums.permitStatus`) and gear statuses (`gear.status`). */
  status?: Record<string, string>;
  /** Locale of the dates in the sentence (the gear conflicts name the shoot day). */
  locale?: FormatLocale;
}

/** The sentence of a conflict, from the catalogue. Unknown kinds fall back to the kind itself. */
export function conflictText(copy: ConflictCopy, conflict: PlanConflict): string {
  const template = copy.kinds[conflict.kind];
  if (!template) return conflict.kind;
  const p = conflict.params;
  return fmt(template, {
    codes: conflict.shots.join(', '),
    code: conflict.shots[0] ?? '',
    window: copy.window[p.window ?? ''] ?? p.window ?? '',
    entity: p.entity ?? '',
    person: p.person ?? '',
    place: p.place ?? '',
    place_a: p.place_a ?? '',
    place_b: p.place_b ?? '',
    condition: p.condition ?? '',
    on: p.on ?? '',
    name: p.name ?? '',
    date: p.date ? (copy.locale ? formatDay(copy.locale, p.date) : p.date) : '',
    status: copy.status?.[p.status ?? ''] ?? p.status ?? '',
  });
}

export type ProgressCheck =
  | { ok: true; body: { format: string; project: { id?: string; slug: string }; shot: string[] } }
  | { ok: false; reason: 'json' | 'format' | 'identity' | 'project' | 'shots' };

/**
 * Quick check of the guide's progress file before it is sent. The API stays the authority;
 * this only spares a round trip and says what is wrong in the user's words.
 */
export function checkProgressFile(text: string, slug: string, projectId?: string): ProgressCheck {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return { ok: false, reason: 'json' };
  }
  if (typeof raw !== 'object' || raw === null) return { ok: false, reason: 'format' };
  const file = raw as Record<string, unknown>;
  if (file.format !== 'lightwake-progress/2') return { ok: false, reason: 'format' };
  const project = file.project as { id?: unknown; slug?: unknown } | undefined;
  if (!project || typeof project.slug !== 'string' || !project.slug) {
    return { ok: false, reason: 'identity' };
  }
  if (project.slug !== slug || (projectId && project.id && project.id !== projectId)) {
    return { ok: false, reason: 'project' };
  }
  const shot = file.shot;
  if (!Array.isArray(shot) || !shot.every((c) => typeof c === 'string')) {
    return { ok: false, reason: 'shots' };
  }
  return {
    ok: true,
    body: {
      format: file.format,
      project: { id: typeof project.id === 'string' ? project.id : undefined, slug: project.slug },
      shot: shot as string[],
    },
  };
}
