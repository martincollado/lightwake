// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { containsLines, exportGuideCopy, phoneScale } from './exportGuide.ts';
import { exportGuideEn } from './i18n/exportGuide.en.ts';
import { exportGuideEs } from './i18n/exportGuide.es.ts';

const base = {
  shots: 5,
  framed: 3,
  unframed: 2,
  sun_dates: 0,
  weather: 0,
  tides: 0,
  voice: 0,
  moments: 0,
  sounds: 4,
  permits: 1,
  before: 7,
  credits: 0,
  brief: false,
  is_photo: false,
};

test('both locales carry the same keys', () => {
  assert.deepEqual(Object.keys(exportGuideEs), Object.keys(exportGuideEn));
  assert.deepEqual(Object.keys(exportGuideEs.themeNames), Object.keys(exportGuideEn.themeNames));
});

test('only what the file holds is ticked', () => {
  const lines = containsLines(exportGuideCopy('en'), base, 'en');
  const byKey = Object.fromEntries(lines.map((l) => [l.key, l]));
  assert.match(byKey.shots?.text ?? '', /^5 shots/);
  assert.equal(byKey.sun?.included, false);
  assert.equal(byKey.credits?.included, false);
  assert.equal(byKey.weather, undefined);
  assert.match(
    byKey.checklists?.text ?? '',
    /4 sounds to record · 1 permits · 7 before-leaving items/,
  );
  const rich = containsLines(
    exportGuideCopy('es'),
    { ...base, sun_dates: 2, weather: 1, voice: 3, credits: 2 },
    'es',
  );
  assert.deepEqual(
    rich.map((l) => l.key),
    ['shots', 'sun', 'weather', 'voice', 'checklists', 'credits'],
  );
  assert.ok(rich.every((l) => l.included));
});

test('a photo project never lists voice', () => {
  const lines = containsLines(exportGuideCopy('es'), { ...base, voice: 2, is_photo: true }, 'es');
  assert.equal(
    lines.some((l) => l.key === 'voice'),
    false,
  );
});

test('the phone scales down but never up', () => {
  assert.equal(phoneScale(780), 1);
  assert.equal(phoneScale(195), 0.5);
  assert.equal(phoneScale(0), 1);
});
