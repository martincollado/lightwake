// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ApiError } from './api.ts';
import type { AudioVoice, NarratorBrief } from './audio.ts';
import {
  nextBlockCode,
  otherVoices,
  type ProjectNarratorWrite,
  saveProjectNarrator,
  takeVoice,
  withProjectNarrator,
} from './narratorVoice.ts';

const n = (name: string): NarratorBrief => ({
  id: name,
  name,
  kind: 'human',
  ai_model: null,
  archived: false,
});
const block = (code: string, extra: Partial<AudioVoice> = {}) =>
  ({ code, narrator: null, cue_narrators: [], ...extra }) as unknown as AudioVoice;

test('lists the blocks and takes someone else speaks', () => {
  const voice = [
    block('V1'),
    block('V2', { narrator: n('a') }),
    block('V3', { narrator: n('b') }),
    block('V4', { cue_narrators: [{ code: 'V4.2', narrator: n('b') }] }),
    block('V5', { narrator: n('b'), cue_narrators: [{ code: 'V5', narrator: n('b') }] }),
  ];
  assert.deepEqual(otherVoices(voice, 'a'), ['V3', 'V4.2', 'V5']);
  assert.deepEqual(otherVoices(voice, null), ['V2', 'V3', 'V4.2', 'V5']);
});

test('a saved narrator reaches the blocks without their own at once', () => {
  const view = {
    voice: [block('V1'), block('V2', { narrator: n('b'), voice_narrator: n('b') })],
  } as unknown as Parameters<typeof withProjectNarrator>[0];
  const set = withProjectNarrator(view, { default_narrator: n('a'), updated_at: 't9' });
  assert.equal(set.project_updated_at, 't9');
  assert.deepEqual(
    set.voice.map((v) => [v.voice_narrator?.name, v.narrator_source]),
    [
      ['a', 'project'],
      ['b', undefined],
    ],
  );
  const cleared = withProjectNarrator(set, { default_narrator: null, updated_at: 't10' });
  assert.equal(cleared.voice[0]?.voice_narrator, null);
  assert.equal(cleared.voice[0]?.narrator_source, null);
});

test('a booth take is named after whoever speaks it, never after the author first', () => {
  const cue = { speaker: null, voice_narrator: { name: 'Narrator' } };
  assert.equal(takeVoice(null, cue, 'Writer', 'Mic'), 'Narrator');
  assert.equal(takeVoice(null, { ...cue, speaker: 'Speaker' }, 'Writer', 'Mic'), 'Speaker');
  assert.equal(takeVoice('Mother', cue, 'Writer', 'Mic'), 'Mother');
  assert.equal(takeVoice(null, { speaker: '', voice_narrator: null }, 'Writer', 'Mic'), 'Writer');
  assert.equal(takeVoice(null, { speaker: null }, null, 'Mic'), 'Mic');
});

test('a new block goes after the highest code', () => {
  assert.equal(nextBlockCode([]), 'V1');
  assert.equal(nextBlockCode([{ code: 'V2' }, { code: 'V10' }]), 'V11');
});

const stale = (narratorId: string | null, at = 't2') =>
  new ApiError({
    status: 409,
    code: 'stale',
    current: { default_narrator_id: narratorId, updated_at: at },
  });

function server(...answers: (ApiError | null)[]) {
  const sent: ProjectNarratorWrite[] = [];
  return {
    sent,
    put: async (body: ProjectNarratorWrite) => {
      sent.push(body);
      const answer = answers[sent.length - 1];
      if (answer) throw answer;
      return { default_narrator: null, updated_at: 't3' };
    },
  };
}

test('an unrelated edit of the project does not block the choice', async () => {
  const api = server(stale('a'), null);
  const out = await saveProjectNarrator(api.put, 'b', { narratorId: 'a', updatedAt: 't1' });
  assert.equal(out.kind, 'saved');
  assert.deepEqual(api.sent, [
    { narrator_id: 'b', expected_updated_at: 't1' },
    { narrator_id: 'b', expected_updated_at: 't2' },
  ]);
});

test("someone else's narrator is never overwritten", async () => {
  const api = server(stale('c'));
  const out = await saveProjectNarrator(api.put, 'b', { narratorId: 'a', updatedAt: 't1' });
  assert.equal(out.kind, 'conflict');
  assert.equal(api.sent.length, 1);
  const twice = server(stale(null), stale(null, 't4'));
  const again = await saveProjectNarrator(twice.put, 'b', { narratorId: null, updatedAt: 't1' });
  assert.equal(again.kind, 'conflict');
  assert.equal(twice.sent.length, 2);
});

test('other failures are the caller’s', async () => {
  const api = server(new ApiError({ status: 422 }));
  await assert.rejects(
    saveProjectNarrator(api.put, 'b', { narratorId: null, updatedAt: undefined }),
    ApiError,
  );
  assert.deepEqual(api.sent, [{ narrator_id: 'b' }]);
});
