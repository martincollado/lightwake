// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { clock, fadeAt, headAt, lanes, MIX, mixFile, mixUrl } from './sound.ts';

const LANES = lanes(true);

describe('the lanes of the mix', () => {
  it('draws the voice, the music in three parts and the ambience throughout', () => {
    assert.deepEqual(
      LANES.map((lane) => [lane.track, lane.clips.length]),
      [
        ['voice', 1],
        ['music', 3],
        ['ambience', 1],
      ],
    );
    assert.deepEqual(LANES[2]?.clips[0], { left: 0, width: 100 });
  });

  it('holds the music down from just before the voice to just after it', () => {
    const voice = LANES[0]?.clips[0];
    const [up, low, back] = LANES[1]?.clips ?? [];
    assert.deepEqual(voice, { left: 22.1, width: 49.6 });
    assert.deepEqual(low, { left: 20, width: 53.3, low: true });
    assert.equal(up?.low, undefined);
    assert.equal(back?.low, undefined);
    assert.equal(low && voice && low.left < voice.left, true);
    assert.equal(low && voice && low.left + low.width > voice.left + voice.width, true);
  });

  it('leaves no gap and no overlap along the music', () => {
    const clips = LANES[1]?.clips ?? [];
    let end = 0;
    for (const clip of clips) {
      assert.ok(Math.abs(clip.left - end) < 1e-6);
      end = clip.left + clip.width;
    }
    assert.ok(Math.abs(end - 100) < 1e-6);
  });
});

describe('a mix without a voice', () => {
  it('draws no voice lane and one music clip', () => {
    assert.deepEqual(lanes(false), [
      { track: 'music', clips: [{ left: 0, width: 100 }] },
      { track: 'ambience', clips: [{ left: 0, width: 100 }] },
    ]);
  });
});

describe('clock', () => {
  it('writes seconds as m:ss', () => {
    assert.equal(clock(0), '0:00');
    assert.equal(clock(11.9), '0:11');
    assert.equal(clock(MIX.duration), '0:24');
    assert.equal(clock(75), '1:15');
  });
  it('never writes a negative or missing time', () => {
    assert.equal(clock(-3), '0:00');
    assert.equal(clock(Number.NaN), '0:00');
  });
});

describe('headAt', () => {
  it('goes from 0 to 1 along the mix and stays inside', () => {
    assert.equal(headAt(0), 0);
    assert.equal(headAt(12), 0.5);
    assert.equal(headAt(30), 1);
    assert.equal(headAt(-1), 0);
    assert.equal(headAt(Number.NaN), 0);
  });
});

describe('mixUrl', () => {
  it('names the mix of a language under the base address', () => {
    assert.equal(
      mixUrl('https://media.example.com/landing/', 'es'),
      'https://media.example.com/landing/plano-1-1.es',
    );
    assert.equal(mixUrl(' http://localhost:9000/a ', 'en'), 'http://localhost:9000/a/plano-1-1.en');
  });
  it('takes a path on the same host', () => {
    assert.equal(mixUrl('/landing/audio/', 'es'), '/landing/audio/plano-1-1.es');
    assert.equal(mixUrl('//evil.example.com/a', 'es'), null);
  });
  it('is nothing without an http(s) address', () => {
    assert.equal(mixUrl(null, 'es'), null);
    assert.equal(mixUrl('', 'es'), null);
    assert.equal(mixUrl('media.example.com/landing', 'es'), null);
    assert.equal(mixUrl('javascript:alert(1)', 'es'), null);
    assert.equal(mixUrl('data:audio/ogg;base64,AAAA', 'es'), null);
  });
});

describe('mixFile', () => {
  it('is Opus where it plays and AAC elsewhere', () => {
    assert.equal(
      mixFile('https://m.example.com/plano-1-1.es', true),
      'https://m.example.com/plano-1-1.es.opus',
    );
    assert.equal(
      mixFile('https://m.example.com/plano-1-1.es', false),
      'https://m.example.com/plano-1-1.es.m4a',
    );
  });
});

describe('fadeAt', () => {
  it('moves in a straight line and ends on the target', () => {
    assert.equal(fadeAt(0, 1, 0, 600), 0);
    assert.equal(fadeAt(0, 1, 300, 600), 0.5);
    assert.equal(fadeAt(0, 1, 600, 600), 1);
    assert.equal(fadeAt(1, 0, 900, 800), 0);
    assert.equal(fadeAt(0.4, 1, 10, 0), 1);
  });
});
