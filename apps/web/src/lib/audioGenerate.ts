// SPDX-License-Identifier: AGPL-3.0-or-later
// README phase 5 · Generating music and sound effects from the Sound screen: the pure part.
// Which providers can be chosen, what a request carries and which defaults the form starts from.
// Nothing here spends or calls anything: the dialogs go through the budget, approval and run steps
// (ADR-013) with the requests built here.
import type { MusicVersion } from './audio.ts';
import type { AiBackend, SpendRow } from './types.ts';

export type MusicProviderId = 'lyria' | 'elevenlabs';
export type GenerateKind = 'music' | 'sfx';

/** What the instance says it can do (from `GET /v1/settings`). */
export interface GenerateSetup {
  backend: AiBackend['backend'];
  /** Providers with a stored key (names only). */
  keys: readonly string[];
}

/** Why a provider cannot be picked now; null when it can. */
export type Unavailable = 'needsVertex' | 'needsKey' | null;

export interface MusicChoice {
  id: MusicProviderId;
  /** The `provider` the budget route takes. */
  provider: 'gemini' | 'elevenlabs';
  unavailable: Unavailable;
}

export const SFX_SECONDS = { min: 0.5, max: 30 } as const;
export const MUSIC_SECONDS = { min: 3, max: 600 } as const;
/** Lyria makes one clip of this length; there is no duration to choose. */
export const LYRIA_CLIP_SECONDS = 30;

export function musicChoices(setup: GenerateSetup): MusicChoice[] {
  return [
    {
      id: 'lyria',
      provider: 'gemini',
      unavailable: setup.backend === 'vertex' ? null : 'needsVertex',
    },
    {
      id: 'elevenlabs',
      provider: 'elevenlabs',
      unavailable: setup.keys.includes('elevenlabs') ? null : 'needsKey',
    },
  ];
}

/** The effect dialog has one provider: ElevenLabs. */
export function sfxChoice(setup: GenerateSetup): MusicChoice {
  return {
    id: 'elevenlabs',
    provider: 'elevenlabs',
    unavailable: musicChoices(setup)[1]?.unavailable ?? null,
  };
}

/** The first provider that can be used, so the dialog opens on something that works. */
export function firstAvailable(choices: readonly MusicChoice[]): MusicChoice | null {
  return choices.find((c) => c.unavailable === null) ?? null;
}

export function clampSeconds(kind: GenerateKind, value: number): number {
  const { min, max } = kind === 'sfx' ? SFX_SECONDS : MUSIC_SECONDS;
  if (!Number.isFinite(value)) return min;
  return Math.min(Math.max(Math.round(value * 10) / 10, min), max);
}

/** Parses what was typed (comma or point); null when it is not a number. */
export function parseSeconds(raw: string): number | null {
  const n = Number(raw.trim().replace(',', '.'));
  return raw.trim() !== '' && Number.isFinite(n) ? n : null;
}

/**
 * The project's vision (its angle) as the starting prompt of the music dialog, else its subtitle.
 * The frame style is not used: it describes a picture and would steer the music the wrong way.
 */
export function defaultMusicPrompt(
  angle: string | null | undefined,
  subtitle: string | null | undefined,
): string {
  return (angle ?? '').trim() || (subtitle ?? '').trim();
}

/** Music length: the project's target, else what the timeline already lasts, else 30 s. */
export function defaultMusicSeconds(
  target: number | null | undefined,
  timeline: number | null | undefined,
): number {
  const own = target && target > 0 ? target : timeline && timeline > 0 ? timeline : 30;
  return clampSeconds('music', Math.min(own, 120));
}

/** An effect lasts as long as its cue, within what the model makes. */
export function defaultSfxSeconds(cue: { start_s: number; end_s: number }): number {
  return clampSeconds('sfx', cue.end_s - cue.start_s);
}

export function defaultSfxPrompt(cue: { name: string; note: string | null }): string {
  return [cue.name.trim(), (cue.note ?? '').trim()].filter(Boolean).join('. ');
}

/** Lyria wants US English. A cheap check on the typed text, only to show a hint (never a block). */
export function looksNotEnglish(prompt: string): boolean {
  if (/[áéíóúñü¿¡àèìòùçãõâêô]/i.test(prompt)) return true;
  const words = prompt.toLowerCase().match(/[a-z]+/g) ?? [];
  const spanish = new Set([
    'de',
    'la',
    'el',
    'los',
    'las',
    'con',
    'una',
    'un',
    'para',
    'del',
    'y',
    'que',
    'por',
    'sin',
    'suave',
    'lento',
  ]);
  return words.filter((w) => spanish.has(w)).length >= 2;
}

export interface BudgetRequest {
  kind: GenerateKind;
  provider: 'gemini' | 'elevenlabs';
  target: Record<string, unknown>;
  params: Record<string, unknown>;
}

export function musicRequest(
  choice: MusicChoice,
  input: { prompt: string; seconds: number; instrumental: boolean; name?: string },
): BudgetRequest {
  const prompt = input.prompt.trim();
  const target: Record<string, unknown> = input.name ? { name: input.name } : {};
  if (choice.id === 'lyria') {
    return { kind: 'music', provider: 'gemini', target, params: { prompt } };
  }
  return {
    kind: 'music',
    provider: 'elevenlabs',
    target,
    params: {
      prompt,
      music_length_ms: Math.round(clampSeconds('music', input.seconds) * 1000),
      force_instrumental: input.instrumental,
    },
  };
}

export function sfxRequest(input: { cueId: string; text: string; seconds: number }): BudgetRequest {
  return {
    kind: 'sfx',
    provider: 'elevenlabs',
    target: { cue_id: input.cueId },
    params: { text: input.text.trim(), duration_seconds: clampSeconds('sfx', input.seconds) },
  };
}

/** A request can be sent for budgeting: a prompt and, where it applies, a valid duration. */
export function requestProblem(
  kind: GenerateKind,
  choice: MusicChoice | null,
  prompt: string,
  seconds: number | null,
): 'prompt' | 'seconds' | 'provider' | null {
  if (choice === null || choice.unavailable !== null) return 'provider';
  if (prompt.trim() === '') return 'prompt';
  if (kind === 'music' && choice.id === 'lyria') return null;
  const { min, max } = kind === 'sfx' ? SFX_SECONDS : MUSIC_SECONDS;
  if (seconds === null || seconds < min || seconds > max) return 'seconds';
  return null;
}

/** What the budget dialog shows as the target of a generation. */
export function generationTarget(
  row: Pick<SpendRow, 'kind' | 'target'>,
  labels: { music: string; cue: string },
  cueName: string | null,
): string {
  if (row.kind === 'sfx') return cueName ? `${labels.cue} · ${cueName}` : labels.cue;
  return labels.music;
}

/** `POST .../generations/{id}/run`: it answers 200 even when the provider failed (recorded). */
export interface RunResponse {
  id: string;
  status: string;
  error: string | null;
  asset_id: string | null;
}

export type RunResult = { ok: true; activated: boolean } | { ok: false; error: string | null };

/**
 * What a run came to. Only `completed` with a stored file is success: a provider error comes back
 * as `failed` with a 200, and must never read as «music generated». `activated` is about THIS
 * generation's piece (the project had none), not about any generated piece being active.
 */
export function runResult(response: RunResponse, versions: readonly MusicVersion[]): RunResult {
  if (response.status !== 'completed' || !response.asset_id) {
    return { ok: false, error: response.error };
  }
  return {
    ok: true,
    activated: versions.some((v) => v.active && v.generation_id === response.id),
  };
}
