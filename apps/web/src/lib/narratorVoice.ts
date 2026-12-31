// SPDX-License-Identifier: AGPL-3.0-or-later
// Who speaks a project's voice (ADR-058): the take's narrator, else the block's, else the
// project's. The server resolves it; these are the words and the writes around it. Pure, so it is
// tested on its own.
import { ApiError } from './api.ts';
import type { AudioTimeline, AudioVoice, NarratorBrief } from './audio.ts';

export type NarratorSource = 'cue' | 'block' | 'project';

/** Codes of the blocks and takes spoken by someone other than the project's narrator. */
export function otherVoices(
  voice: readonly AudioVoice[],
  defaultId: string | null | undefined,
): string[] {
  const out: string[] = [];
  for (const block of voice) {
    if (block.narrator && block.narrator.id !== defaultId) out.push(block.code);
    for (const cue of block.cue_narrators ?? []) {
      if (cue.narrator.id !== defaultId && !out.includes(cue.code)) out.push(cue.code);
    }
  }
  return out;
}

/**
 * The name a booth take gets: a punch-in keeps its mother's, else the cue's speaker, else the
 * narrator that applies, else the author (a name written by hand before anything was linked),
 * else whoever is at the microphone. `||`: an empty name falls through (the API refuses it).
 */
export function takeVoice(
  mother: string | null | undefined,
  cue: { speaker: string | null; voice_narrator?: { name: string } | null },
  author: string | null,
  recordist: string,
): string {
  return mother || cue.speaker || cue.voice_narrator?.name || author || recordist;
}

/** The code after the highest one in use: a new block goes at the end. */
export function nextBlockCode(blocks: readonly { code: string }[]): string {
  return `V${Math.max(0, ...blocks.map((b) => Number(b.code.slice(1)))) + 1}`;
}

/**
 * The view with the project's narrator as just saved. The answer of the write is used instead of
 * reading the view again: the API commits after it answers, so a read sent at once can still be
 * the old one.
 */
export function withProjectNarrator(
  view: AudioTimeline,
  saved: ProjectNarratorResult,
): AudioTimeline {
  const narrator = saved.default_narrator;
  return {
    ...view,
    default_narrator: narrator,
    project_updated_at: saved.updated_at,
    voice: view.voice.map((block) =>
      block.narrator
        ? block
        : { ...block, voice_narrator: narrator, narrator_source: narrator ? 'project' : null },
    ),
  };
}

export interface ProjectNarratorWrite {
  narrator_id: string | null;
  expected_updated_at?: string;
}

export interface ProjectNarratorResult {
  default_narrator: NarratorBrief | null;
  updated_at: string;
}

export type ProjectNarratorOutcome =
  | { kind: 'saved'; result: ProjectNarratorResult }
  /** Someone else chose a narrator meanwhile: nothing was written. */
  | { kind: 'conflict' };

/**
 * Sets the project's narrator, guarded by the revision the screen read. That revision is of the
 * whole project, so any other edit of it (the idea sentence on the texts page, a new title) also
 * makes it stale: when the narrator is still the one on screen, nothing is being overwritten and
 * the write goes again against the new revision, once.
 */
export async function saveProjectNarrator(
  put: (body: ProjectNarratorWrite) => Promise<ProjectNarratorResult>,
  narratorId: string | null,
  seen: { narratorId: string | null; updatedAt: string | undefined },
): Promise<ProjectNarratorOutcome> {
  const send = (at: string | undefined) =>
    put({ narrator_id: narratorId, ...(at ? { expected_updated_at: at } : {}) });
  try {
    return { kind: 'saved', result: await send(seen.updatedAt) };
  } catch (error) {
    if (!(error instanceof ApiError) || error.code !== 'stale') throw error;
    const now = error.current;
    const at = now?.updated_at;
    if (!now || typeof at !== 'string' || (now.default_narrator_id ?? null) !== seen.narratorId)
      return { kind: 'conflict' };
    try {
      return { kind: 'saved', result: await send(at) };
    } catch (again) {
      if (again instanceof ApiError && again.code === 'stale') return { kind: 'conflict' };
      throw again;
    }
  }
}
