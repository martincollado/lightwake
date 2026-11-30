// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  clampSeconds,
  defaultMusicPrompt,
  defaultMusicSeconds,
  defaultSfxPrompt,
  defaultSfxSeconds,
  firstAvailable,
  generationTarget,
  looksNotEnglish,
  musicChoices,
  musicRequest,
  parseSeconds,
  requestProblem,
  runResult,
  sfxChoice,
  sfxRequest,
} from './audioGenerate.ts';

const vertex = { backend: 'vertex', keys: ['elevenlabs'] } as const;
const keysOnly = { backend: 'keys', keys: [] } as const;

test('Lyria needs Vertex and ElevenLabs needs a key', () => {
  const [lyria, eleven] = musicChoices(keysOnly);
  assert.equal(lyria?.unavailable, 'needsVertex');
  assert.equal(eleven?.unavailable, 'needsKey');
  assert.equal(firstAvailable(musicChoices(keysOnly)), null);
  const ok = musicChoices(vertex);
  assert.deepEqual(
    ok.map((c) => c.unavailable),
    [null, null],
  );
  assert.equal(firstAvailable(ok)?.id, 'lyria');
  assert.equal(
    firstAvailable(musicChoices({ backend: 'keys', keys: ['elevenlabs'] }))?.id,
    'elevenlabs',
  );
  assert.equal(sfxChoice(keysOnly).unavailable, 'needsKey');
  assert.equal(sfxChoice(vertex).unavailable, null);
});

test('durations are clamped to what each model makes', () => {
  assert.equal(clampSeconds('sfx', 0.1), 0.5);
  assert.equal(clampSeconds('sfx', 45), 30);
  assert.equal(clampSeconds('music', 1), 3);
  assert.equal(clampSeconds('music', 9999), 600);
  assert.equal(clampSeconds('sfx', Number.NaN), 0.5);
  assert.equal(parseSeconds('2,5'), 2.5);
  assert.equal(parseSeconds(' '), null);
  assert.equal(parseSeconds('abc'), null);
});

test('defaults come from the project and the cue', () => {
  assert.equal(defaultMusicPrompt(' Calm harbour ', 'a short film'), 'Calm harbour');
  assert.equal(defaultMusicPrompt(null, ' a short film '), 'a short film');
  assert.equal(defaultMusicPrompt(null, ''), '');
  assert.equal(defaultMusicSeconds(90, 40), 90);
  assert.equal(defaultMusicSeconds(null, 40), 40);
  assert.equal(defaultMusicSeconds(null, null), 30);
  assert.equal(defaultMusicSeconds(900, null), 120); // never opens on a ten-minute estimate
  assert.equal(defaultSfxSeconds({ start_s: 3, end_s: 6 }), 3);
  assert.equal(defaultSfxSeconds({ start_s: 0, end_s: 120 }), 30);
  assert.equal(defaultSfxPrompt({ name: 'door', note: ' wooden ' }), 'door. wooden');
});

test('a Spanish prompt gets the English hint, an English one does not', () => {
  assert.equal(looksNotEnglish('Música suave de piano'), true);
  assert.equal(looksNotEnglish('piano suave con la lluvia'), true);
  assert.equal(looksNotEnglish('Calm piano with soft strings'), false);
});

test('requests carry what each provider needs and nothing the other refuses', () => {
  const [lyria, eleven] = musicChoices(vertex);
  const l = musicRequest(lyria as never, { prompt: ' calm ', seconds: 60, instrumental: true });
  assert.deepEqual(l, {
    kind: 'music',
    provider: 'gemini',
    target: {},
    params: { prompt: 'calm' },
  });
  const e = musicRequest(eleven as never, {
    prompt: 'calm',
    seconds: 1,
    instrumental: false,
    name: 'Theme',
  });
  assert.deepEqual(e.params, { prompt: 'calm', music_length_ms: 3000, force_instrumental: false });
  assert.deepEqual(e.target, { name: 'Theme' });
  assert.deepEqual(sfxRequest({ cueId: 'c1', text: ' door ', seconds: 99 }), {
    kind: 'sfx',
    provider: 'elevenlabs',
    target: { cue_id: 'c1' },
    params: { text: 'door', duration_seconds: 30 },
  });
});

test('a request is held back until it can be budgeted', () => {
  const [lyria, eleven] = musicChoices(vertex);
  assert.equal(requestProblem('music', null, 'x', 5), 'provider');
  assert.equal(requestProblem('music', musicChoices(keysOnly)[0] ?? null, 'x', 5), 'provider');
  assert.equal(requestProblem('music', lyria ?? null, '  ', null), 'prompt');
  assert.equal(requestProblem('music', lyria ?? null, 'x', null), null); // Lyria has no duration
  assert.equal(requestProblem('music', eleven ?? null, 'x', 2), 'seconds');
  assert.equal(requestProblem('music', eleven ?? null, 'x', 30), null);
  assert.equal(requestProblem('sfx', sfxChoice(vertex), 'door', 31), 'seconds');
  assert.equal(requestProblem('sfx', sfxChoice(vertex), 'door', 0.5), null);
});

test('the budget dialog names the target', () => {
  const labels = { music: 'Music track', cue: 'Cue' };
  assert.equal(generationTarget({ kind: 'music', target: {} }, labels, null), 'Music track');
  assert.equal(generationTarget({ kind: 'sfx', target: {} }, labels, 'door'), 'Cue · door');
  assert.equal(generationTarget({ kind: 'sfx', target: {} }, labels, null), 'Cue');
});

test('a failed run (200 with status failed) is never a success', () => {
  const version = (id: string, active: boolean, generation: string | null) => ({
    id,
    name: id,
    active,
    asset_id: 'a',
    generation_id: generation,
    playable: true,
    created_at: null,
  });
  const failed = { id: 'g2', status: 'failed', error: 'ProviderError: 403', asset_id: null };
  assert.deepEqual(runResult(failed, []), { ok: false, error: 'ProviderError: 403' });
  // completed without a stored file is not a result either
  assert.equal(runResult({ ...failed, status: 'completed' }, []).ok, false);
  const done = { id: 'g2', status: 'completed', error: null, asset_id: 'a2' };
  // an older generated piece is active, this one is not: no «activated» message
  assert.deepEqual(runResult(done, [version('old', true, 'g1'), version('new', false, 'g2')]), {
    ok: true,
    activated: false,
  });
  // the project had no active piece, so this one took the lane
  assert.deepEqual(runResult(done, [version('new', true, 'g2')]), { ok: true, activated: true });
});
