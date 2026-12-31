// SPDX-License-Identifier: AGPL-3.0-or-later
// What a change on a narrator's sheet means. Kind, voice and model are one field: the API checks
// them together.
import { type Narrator, type NarratorBody, type NarratorKind, validVoiceId } from './narrators.ts';

export interface NarratorDraft {
  name: string;
  speech: { kind: NarratorKind; voice: string; model: string };
  notes: string;
}

export type NarratorProblem = 'name' | 'voiceMissing' | 'voiceInvalid';

export const narratorDraft = (n: Narrator): NarratorDraft => ({
  name: n.name,
  speech: { kind: n.kind, voice: n.ai_voice_id ?? '', model: n.ai_model ?? '' },
  notes: n.notes ?? '',
});

export function narratorPatch(
  field: keyof NarratorDraft,
  draft: NarratorDraft,
  row: Narrator,
): { ok: true; patch: Partial<NarratorBody> } | { ok: false; problem: NarratorProblem } {
  if (field === 'name') {
    const name = draft.name.trim();
    if (!name) return { ok: false, problem: 'name' };
    return { ok: true, patch: name === row.name ? {} : { name } };
  }
  if (field === 'notes') {
    const notes = draft.notes.trim() || null;
    return { ok: true, patch: notes === (row.notes || null) ? {} : { notes } };
  }
  const { kind, voice, model } = draft.speech;
  if (kind === 'human') {
    return {
      ok: true,
      patch: row.kind === 'human' ? {} : { kind, ai_voice_id: null, ai_model: null },
    };
  }
  if (!voice.trim()) return { ok: false, problem: 'voiceMissing' };
  if (!validVoiceId(voice)) return { ok: false, problem: 'voiceInvalid' };
  const same =
    row.kind === 'ai' &&
    voice.trim() === row.ai_voice_id &&
    (model || null) === (row.ai_model || null);
  return {
    ok: true,
    patch: same ? {} : { kind, ai_voice_id: voice.trim(), ai_model: model || null },
  };
}
