// SPDX-License-Identifier: AGPL-3.0-or-later
// E110g · Narrators of the workspace without the screen: the shape the API returns, the body it
// takes, and the words a row or a picker option shows. Pure, so it is tested on its own.
import type { NarratorBrief } from './audio.ts';

export type NarratorKind = 'human' | 'ai';

export interface Narrator {
  id: string;
  name: string;
  kind: NarratorKind;
  ai_voice_id: string | null;
  ai_model: string | null;
  notes: string | null;
  sample_asset_id: string | null;
  archived: boolean;
  archived_at: string | null;
  /** Projects it is linked in (through a block or a take). */
  projects: number;
  updated_at: string | null;
}

export interface NarratorBody {
  name: string;
  kind: NarratorKind;
  ai_voice_id?: string | null;
  ai_model?: string | null;
  notes?: string | null;
}

/** The ElevenLabs models a narrator can name: the ones the voice generator accepts (voice_models.py). */
export const AI_MODELS = ['eleven_v4', 'eleven_v3', 'eleven_multilingual_v2'] as const;

export const VOICE_ID = /^[A-Za-z0-9]{1,64}$/;

export function modelLabel(model: string | null | undefined): string | null {
  if (!model) return null;
  return model
    .replace(/^eleven_/, 'eleven ')
    .replace(/_/g, ' ')
    .replace(/ v(\d) (\d)$/, ' v$1.$2');
}

export interface NarratorWords {
  human: string;
  ai: string;
  booth: string;
  provider: string;
}

/** «Graba en la cabina» or «ElevenLabs · eleven v3»: what the narrator sounds like. */
export function voiceLine(n: Pick<NarratorBrief, 'kind' | 'ai_model'>, w: NarratorWords): string {
  if (n.kind === 'human') return w.booth;
  const model = modelLabel(n.ai_model);
  return model ? `${w.provider} · ${model}` : w.provider;
}

/** «Humana · cabina» / «IA · ElevenLabs · eleven v3»: the second line of a picker option. */
export function optionLine(n: Pick<NarratorBrief, 'kind' | 'ai_model'>, w: NarratorWords): string {
  return `${n.kind === 'human' ? w.human : w.ai} · ${voiceLine(n, w)}`;
}

/** Live first, then by name; the picker hides archived ones except the one already linked. */
export function pickable(
  all: NarratorBrief[] | undefined,
  current: NarratorBrief | null | undefined,
  query = '',
): NarratorBrief[] {
  const q = query.trim().toLocaleLowerCase();
  const list = [...(all ?? [])];
  if (current && !list.some((n) => n.id === current.id)) list.push(current);
  return list
    .filter((n) => !n.archived || n.id === current?.id)
    .filter((n) => !q || n.name.toLocaleLowerCase().includes(q))
    .sort((a, b) => Number(a.archived) - Number(b.archived) || a.name.localeCompare(b.name));
}

export function validVoiceId(value: string): boolean {
  return VOICE_ID.test(value.trim());
}
