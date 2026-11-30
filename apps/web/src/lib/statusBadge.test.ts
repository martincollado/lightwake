// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { BADGE_TONES, type BadgeTone, badgeStyle } from './statusBadge.ts';

test('every tone has a glyph, so state is never colour alone', () => {
  for (const tone of Object.keys(BADGE_TONES) as BadgeTone[]) {
    assert.ok(badgeStyle(tone).glyph.length > 0, tone);
  }
});

test('only the busy tone spins', () => {
  const spinning = (Object.keys(BADGE_TONES) as BadgeTone[]).filter((t) => badgeStyle(t).spin);
  assert.deepEqual(spinning, ['busy']);
});

test('tones use the state tokens and no raw colours', () => {
  for (const tone of Object.keys(BADGE_TONES) as BadgeTone[]) {
    assert.doesNotMatch(badgeStyle(tone).classes, /#[0-9a-f]{3,6}|\[#/i, tone);
  }
});
