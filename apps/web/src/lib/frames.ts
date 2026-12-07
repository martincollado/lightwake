// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure logic of the frame area of the shot sheet (E8 + E9): the versions strip, preview and
// comparison, the "new version" menu and the generate flow. No React here so it is tested alone.
import type { RunState } from './spendRun.ts';
import type { SpendRow } from './types.ts';

export type FrameOrigin = 'uploaded' | 'generated' | 'external';

/** One frame version as `GET /v1/projects/{ref}/shots/{code}/frames` returns it. */
export interface FrameVersion {
  version: number;
  asset: string;
  active: boolean;
  shot_prompt: string;
  style_prompt: string;
  origin: FrameOrigin;
  generation_id: string | null;
  note: string | null;
  created_at: string | null;
}

/** The generation the budget route returns (a subset of what the spend page lists). */
export interface BudgetedGeneration {
  id: string;
  project_id: string | null;
  provider: string;
  model: string | null;
  kind: string;
  target: { shot?: string } & Record<string, unknown>;
  status: SpendRow['status'];
  estimated_cost: number | null;
  actual_cost: number | null;
  cost_unit: string;
  approved_at: string | null;
  error: string | null;
  /** The latest queued run (E2E-08), on batch and set answers. */
  run?: RunState | null;
}

export const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp'] as const;
/** Same ceiling as the API (`media.MAX_UPLOAD`). */
export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
/** Sent by the frame area when versions changed, so the header menu and the strip stay in step. */
export const FRAMES_CHANGED = 'lightwake:frames-changed';

/** Newest first: the strip reads left to right from the latest version. */
export function newestFirst(versions: readonly FrameVersion[]): FrameVersion[] {
  return [...versions].sort((a, b) => b.version - a.version);
}

export function activeVersion(versions: readonly FrameVersion[]): FrameVersion | null {
  return versions.find((v) => v.active) ?? null;
}

/** The version on the big preview: the chosen one if it still exists, else the active, else the latest. */
export function previewed(
  versions: readonly FrameVersion[],
  chosen: number | null,
): FrameVersion | null {
  if (versions.length === 0) return null;
  return (
    versions.find((v) => v.version === chosen) ??
    activeVersion(versions) ??
    newestFirst(versions)[0] ??
    null
  );
}

/** What was sent to the model: the shot's own prompt, then the project style. */
export function fullPrompt(frame: Pick<FrameVersion, 'shot_prompt' | 'style_prompt'>): string {
  return [frame.shot_prompt.trim(), frame.style_prompt.trim()].filter(Boolean).join('\n\n');
}

/** The prompt for a NEW generation, from what the sheet says today. */
export function generationPrompt(
  shot: { frame_prompt: string | null; what: string | null },
  style: string | null | undefined,
): string {
  const own = (shot.frame_prompt ?? '').trim() || (shot.what ?? '').trim();
  return [own, (style ?? '').trim()].filter(Boolean).join('\n\n');
}

/** Two versions to put side by side: the active one against the latest other; null under two. */
export function defaultComparison(versions: readonly FrameVersion[]): [number, number] | null {
  if (versions.length < 2) return null;
  const ordered = newestFirst(versions);
  const active = activeVersion(versions) ?? (ordered[0] as FrameVersion);
  const other = ordered.find((v) => v.version !== active.version) as FrameVersion;
  // older on the left, newer on the right, whichever of them is active
  return active.version < other.version
    ? [active.version, other.version]
    : [other.version, active.version];
}

/** A side of the comparison that points at a version that no longer exists is reset. */
export function validComparison(
  versions: readonly FrameVersion[],
  pair: readonly [number, number] | null,
): [number, number] | null {
  if (!pair) return null;
  const has = (n: number) => versions.some((v) => v.version === n);
  return has(pair[0]) && has(pair[1]) ? [pair[0], pair[1]] : defaultComparison(versions);
}

export type FrameFileProblem = 'type' | 'size' | 'empty';

/** A file the API will take as a frame: png, jpeg or webp, not empty, within the ceiling. */
export function frameFileProblem(file: { type: string; size: number }): FrameFileProblem | null {
  if (!(IMAGE_TYPES as readonly string[]).includes(file.type)) return 'type';
  if (file.size <= 0) return 'empty';
  if (file.size > MAX_UPLOAD_BYTES) return 'size';
  return null;
}

/**
 * `activate` for `POST .../frames`. The first version is always active, so the API default is
 * kept; later ones stay inactive unless the person ticked «activate» (never silently).
 */
export function activateOnUpload(hasVersions: boolean, ticked: boolean): boolean | undefined {
  if (!hasVersions) return undefined;
  return ticked;
}

// ── "New version" menu and generate flow ────────────────────────────────────

export type NewVersionStep =
  | { kind: 'closed' }
  | { kind: 'menu' }
  | { kind: 'upload' }
  /** Estimating: the budget is being created; nothing is approved or run. */
  | { kind: 'estimating' }
  /** The budget dialog is open on a budgeted generation. */
  | { kind: 'budget'; generation: BudgetedGeneration }
  /** Approved and waiting for an explicit «generate now» click. */
  | { kind: 'approved'; generation: BudgetedGeneration }
  | { kind: 'running'; generation: BudgetedGeneration };

export type NewVersionEvent =
  | { type: 'open-menu' }
  | { type: 'close' }
  /** The dropdown closed by itself (outside click, Escape, or after a choice). */
  | { type: 'menu-dismissed' }
  | { type: 'choose-upload' }
  | { type: 'choose-generate' }
  | { type: 'budgeted'; generation: BudgetedGeneration }
  | { type: 'estimate-failed' }
  | { type: 'approved'; generation: BudgetedGeneration }
  | { type: 'run' }
  | { type: 'run-finished' };

/**
 * The state machine of the menu and the dialogs. There is no path from `budget` or `approved`
 * to `running` except the explicit `run` event, and `run` only works from `approved`.
 */
export function nextStep(step: NewVersionStep, event: NewVersionEvent): NewVersionStep {
  switch (event.type) {
    case 'open-menu':
      return step.kind === 'closed' ? { kind: 'menu' } : step;
    case 'close':
      return step.kind === 'running' ? step : { kind: 'closed' };
    case 'menu-dismissed':
      return step.kind === 'menu' ? { kind: 'closed' } : step;
    case 'choose-upload':
      return step.kind === 'menu' ? { kind: 'upload' } : step;
    case 'choose-generate':
      return step.kind === 'menu' ? { kind: 'estimating' } : step;
    case 'budgeted':
      return step.kind === 'estimating' ? { kind: 'budget', generation: event.generation } : step;
    case 'estimate-failed':
      return step.kind === 'estimating' ? { kind: 'closed' } : step;
    case 'approved':
      return step.kind === 'budget' ? { kind: 'approved', generation: event.generation } : step;
    case 'run':
      return step.kind === 'approved' ? { kind: 'running', generation: step.generation } : step;
    case 'run-finished':
      return step.kind === 'running' ? { kind: 'closed' } : step;
  }
}

/** Run needs the instance to allow the network AND an approved generation; never automatic. */
export function runAllowed(step: NewVersionStep, networkEnabled: boolean): boolean {
  return step.kind === 'approved' && networkEnabled;
}

/** The budget dialog of the spend page wants a spend row; the budget route gives a generation. */
export function toSpendRow(
  generation: BudgetedGeneration,
  project: { slug: string; title: string },
): SpendRow {
  return {
    ...generation,
    project_slug: project.slug,
    project_title: project.title,
    external: false,
    created_at: null,
  };
}
