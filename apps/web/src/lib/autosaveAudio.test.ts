// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { AudioCue, AudioSegment } from './audio.ts';
import { cueDraft, cuePatch, segmentDraft, segmentPatch } from './autosaveAudio.ts';

const cue = {
  start_s: 10,
  end_s: 20,
  target_lufs: -23,
  max_gain_db: 12,
  fade_in_s: 1,
  fade_out_s: 1,
  record_real: false,
  note: null,
} as unknown as AudioCue;

test('a cue refuses what is out of range and fades longer than itself', () => {
  const draft = cueDraft(cue);
  assert.deepEqual(cuePatch('target', { ...draft, target: '' }, cue), {
    ok: false,
    problem: 'numbers',
  });
  assert.deepEqual(cuePatch('cap', { ...draft, cap: '41' }, cue), {
    ok: false,
    problem: 'numbers',
  });
  assert.deepEqual(cuePatch('fades', { ...draft, fades: { in: '8', out: '3' } }, cue), {
    ok: false,
    problem: 'fades',
  });
  assert.deepEqual(cuePatch('fades', { ...draft, fades: { in: '2', out: '1' } }, cue), {
    ok: true,
    patch: { fade_in_s: 2 },
  });
  assert.deepEqual(cuePatch('note', draft, cue), { ok: true, patch: {} });
});

test('a segment keeps its cut and fades coherent', () => {
  const segment = {
    start_s: 0,
    gain_db: 0,
    note: null,
    source_start_s: 0,
    source_end_s: 30,
    fade_in_s: 0,
    fade_out_s: 0,
  } as unknown as AudioSegment;
  const draft = segmentDraft(segment);
  const cut = (over: object) =>
    segmentPatch('cut', { ...draft, cut: { ...draft.cut, ...over } }, segment);
  assert.deepEqual(cut({ to: '0' }), { ok: false, problem: 'numbers' });
  assert.deepEqual(cut({ to: '4', fadeIn: '5' }), { ok: false, problem: 'fades' });
  assert.deepEqual(cut({ to: '12' }), { ok: true, patch: { source_end_s: 12 } });
  assert.deepEqual(segmentPatch('gain', { ...draft, gain: '-3' }, segment), {
    ok: true,
    patch: { gain_db: -3 },
  });
});
