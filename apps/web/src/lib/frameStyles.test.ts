// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { FRAME_STYLE_PRESETS, isPreset, presetOf, sampleSrc } from './frameStyles.ts';
import { en } from './i18n/en.ts';
import { es } from './i18n/es.ts';

test('presetOf trusts a known preset and otherwise reads the text, as migration 0062', () => {
  assert.equal(presetOf({ frame_style_preset: 'comic', frame_style: 'ink' }), 'comic');
  assert.equal(presetOf({ frame_style_preset: 'oil', frame_style: 'ink' }), 'custom');
  assert.equal(presetOf({ frame_style: ' \n ' }), 'cinematic');
  assert.equal(presetOf({}), 'cinematic');
});

test('isPreset only accepts the six keys', () => {
  assert.ok(isPreset('watercolor') && isPreset('custom'));
  assert.ok(!isPreset('Cinematic') && !isPreset(undefined));
});

test('every preset has a sample path and a name in both catalogues', () => {
  assert.equal(sampleSrc('charcoal'), '/frame-styles/charcoal.webp');
  for (const t of [es, en]) {
    for (const key of FRAME_STYLE_PRESETS) {
      assert.ok(t.projectSettings.presets[key].name.trim(), key);
    }
  }
});
