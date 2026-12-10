// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { NarratorBrief } from './audio.ts';
import { modelLabel, optionLine, pickable, validVoiceId, voiceLine } from './narrators.ts';

const W = { human: 'Humana', ai: 'IA', booth: 'Graba en la cabina', provider: 'ElevenLabs' };
const n = (name: string, extra: Partial<NarratorBrief> = {}): NarratorBrief => ({
  id: name,
  name,
  kind: 'human',
  ai_model: null,
  archived: false,
  ...extra,
});

test('model labels read like the provider writes them', () => {
  assert.equal(modelLabel('eleven_v3'), 'eleven v3');
  assert.equal(modelLabel('eleven_multilingual_v2'), 'eleven multilingual v2');
  assert.equal(modelLabel('eleven_flash_v2_5'), 'eleven flash v2.5');
  assert.equal(modelLabel(null), null);
});

test('voice and option lines', () => {
  assert.equal(voiceLine(n('A'), W), 'Graba en la cabina');
  assert.equal(
    voiceLine(n('B', { kind: 'ai', ai_model: 'eleven_v3' }), W),
    'ElevenLabs · eleven v3',
  );
  assert.equal(voiceLine(n('C', { kind: 'ai' }), W), 'ElevenLabs');
  assert.equal(
    optionLine(n('B', { kind: 'ai', ai_model: 'eleven_v3' }), W),
    'IA · ElevenLabs · eleven v3',
  );
});

test('the picker hides archived narrators except the linked one, and filters by name', () => {
  const gone = n('Zoe', { archived: true });
  const all = [n('Marta'), n('ana')];
  assert.deepEqual(
    pickable(all, null).map((x) => x.name),
    ['ana', 'Marta'],
  );
  assert.deepEqual(
    pickable(all, gone).map((x) => x.name),
    ['ana', 'Marta', 'Zoe'],
  );
  assert.deepEqual(
    pickable([...all, gone], null).map((x) => x.name),
    ['ana', 'Marta'],
  );
  assert.deepEqual(
    pickable(all, null, 'MAR').map((x) => x.name),
    ['Marta'],
  );
  assert.deepEqual(pickable(undefined, null), []);
});

test('voice ids are letters and digits', () => {
  assert.ok(validVoiceId('EXAVITQu4vr4xnSDxMaL'));
  assert.ok(!validVoiceId('no spaces'));
  assert.ok(!validVoiceId(''));
});
