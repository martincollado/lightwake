// SPDX-License-Identifier: AGPL-3.0-or-later
// E16 / E17 · Export screens: API calls and the pure view logic (polling, runner state, steps).
// Pure functions only import types so node:test can run them.
import type { Api } from './api.ts';
import type { GuideContents, GuideThemes } from './exportGuide.ts';

export type ExportStatus = 'pending' | 'running' | 'done' | 'failed';

export interface ExportRow {
  id: string;
  kind: string;
  status: ExportStatus;
  asset_id: string | null;
  error: string | null;
  created_at: string | null;
}

export interface ReportStep {
  id: string;
  title?: string;
  status: string;
  actions?: number;
  error?: string | null;
  message?: string | null;
}

export interface VoiceVsBed {
  block: string;
  voice_lufs: number;
  bed_lufs: number;
  voice_minus_bed_db: number;
}

export interface RunnerReport {
  package_id?: string;
  dry_run?: boolean;
  steps?: ReportStep[];
  measurements?: Record<string, number>;
  voice_vs_bed?: VoiceVsBed[];
  warnings?: string[];
}

export interface PackageRow {
  package_id: string;
  status: string;
  created_at: string | null;
  version: number | null;
  project_name: string | null;
  fps: number | null;
  content_end_s: number | null;
  counts: {
    shots: number;
    voice_blocks: number;
    cues: number;
    music_segments: number;
    stock_uses: number;
  };
  report: RunnerReport | null;
  reported_at: string | null;
}

async function read<T>(api: Api, path: string, init?: RequestInit): Promise<T> {
  const response = await api.raw(path, init);
  return (await response.json()) as T;
}

const seg = encodeURIComponent;

export const listExports = (api: Api, slug: string) =>
  read<ExportRow[]>(api, `/v1/projects/${seg(slug)}/exports`);

export interface GuideOptions {
  dates: string[];
  shots: string[];
  theme?: string | null;
}

export const requestGuide = (api: Api, slug: string, options: GuideOptions) =>
  read<ExportRow>(api, `/v1/projects/${seg(slug)}/exports`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      kind: 'guide',
      dates: options.dates,
      shots: options.shots,
      theme: options.theme ?? null,
    }),
  });

export const listGuideThemes = (api: Api, slug: string) =>
  read<GuideThemes>(api, `/v1/projects/${seg(slug)}/exports/guide/themes`);

/** The guide rendered now with the chosen options, and what it carries. */
export const previewGuide = (api: Api, slug: string, options: GuideOptions) =>
  read<{ html: string; contents: GuideContents }>(
    api,
    `/v1/projects/${seg(slug)}/exports/guide/preview`,
    {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        dates: options.dates,
        shots: options.shots,
        theme: options.theme ?? null,
      }),
    },
  );

export const listPackages = (api: Api, slug: string) =>
  read<PackageRow[]>(api, `/v1/projects/${seg(slug)}/runner/packages`);

export const createPackage = (api: Api, slug: string) =>
  read<unknown>(api, `/v1/projects/${seg(slug)}/runner/packages`, { method: 'POST' });

// ── E16 ──────────────────────────────────────────────────────────────────────

/** Shot codes from `?shots=1.1,1.2` (the canvas batch bar): trimmed, deduplicated, in order. */
export function parseShotsParam(value: string | null | undefined): string[] {
  if (!value) return [];
  const seen = new Set<string>();
  for (const part of value.split(',')) {
    const code = part.trim();
    if (/^\d+(\.\d+)*$/.test(code)) seen.add(code);
  }
  return [...seen];
}

export const isPending = (status: string): boolean => status === 'pending' || status === 'running';

/** Guide exports only, newest first. */
export function guideExports(rows: ExportRow[]): ExportRow[] {
  return rows
    .filter((row) => row.kind === 'guide_html')
    .sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''));
}

/** The newest finished guide with a file: what the preview shows. */
export function latestReadyGuide(rows: ExportRow[]): ExportRow | null {
  return guideExports(rows).find((row) => row.status === 'done' && row.asset_id) ?? null;
}

export const shouldPollGuides = (rows: ExportRow[]): boolean =>
  guideExports(rows).some((row) => isPending(row.status));

// ── E17 ──────────────────────────────────────────────────────────────────────

/** Steps of README §9.2, in order. Titles come from the catalogue. */
export const STEP_IDS = ['0', '1', '2', '2b', '3', '4', '5', '6', '7', '8', '9'] as const;
export type StepId = (typeof STEP_IDS)[number];

export type StepState = 'done' | 'running' | 'planned' | 'failed' | 'pending';

export interface StepView {
  id: StepId;
  state: StepState;
  actions: number | null;
  message: string | null;
}

/** One row per step: what the report says, or `pending` when it says nothing about that step. */
export function stepViews(report: RunnerReport | null): StepView[] {
  const byId = new Map((report?.steps ?? []).map((step) => [String(step.id), step]));
  return STEP_IDS.map((id) => {
    const step = byId.get(id);
    if (!step) return { id, state: 'pending', actions: null, message: null };
    const known: StepState[] = ['done', 'running', 'planned', 'failed'];
    const state = known.includes(step.status as StepState) ? (step.status as StepState) : 'pending';
    return {
      id,
      state,
      actions: typeof step.actions === 'number' ? step.actions : null,
      message: step.error ?? step.message ?? null,
    };
  });
}

/**
 * `none`: no package prepared. `waiting`: prepared, no report ever arrived (no runner has been
 * heard). `dryrun`: the runner reported a rehearsal, nothing was made. `running`, `failed`, `done`
 * come from the steps of the report.
 */
export type RunnerState = 'none' | 'waiting' | 'dryrun' | 'running' | 'failed' | 'done';

export function runnerState(pkg: PackageRow | null): RunnerState {
  if (!pkg) return 'none';
  const report = pkg.report;
  if (!report) return 'waiting';
  const steps = report.steps ?? [];
  if (steps.some((s) => s.status === 'failed')) return 'failed';
  if (steps.some((s) => s.status === 'running')) return 'running';
  if (report.dry_run !== false) return 'dryrun';
  return 'done';
}

export const shouldPollPackage = (pkg: PackageRow | null): boolean => {
  const state = runnerState(pkg);
  return state === 'waiting' || state === 'dryrun' || state === 'running';
};

/** Whole minutes since `iso`, never negative; null when the date is missing or invalid. */
export function minutesSince(iso: string | null | undefined, now: Date): number | null {
  if (!iso) return null;
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return null;
  return Math.max(0, Math.floor((now.getTime() - then) / 60_000));
}

/** `hace 3 min`, `hace 2 h`, `hace 4 d` (or the English forms). */
export function formatAgo(locale: 'es' | 'en', minutes: number): string {
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'auto', style: 'short' });
  if (minutes < 60) return rtf.format(-minutes, 'minute');
  if (minutes < 60 * 24) return rtf.format(-Math.floor(minutes / 60), 'hour');
  return rtf.format(-Math.floor(minutes / (60 * 24)), 'day');
}
