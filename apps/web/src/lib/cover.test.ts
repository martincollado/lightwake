// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { coverSrc, coverState } from './cover.ts';

const cover = {
  asset_id: 'a1',
  url: '/v1/assets/a1',
  w320: '/v1/assets/a1?w=320',
  w640: '/v1/assets/a1?w=640',
};

test('coverSrc goes through the same-origin proxy at the asked width', () => {
  assert.equal(coverSrc(cover, 640), '/api/v1/assets/a1?w=640');
  assert.equal(coverSrc(cover, 320), '/api/v1/assets/a1?w=320');
});

test('coverSrc is null with no cover and refuses a URL that is not a path', () => {
  assert.equal(coverSrc(null, 640), null);
  assert.equal(coverSrc(undefined, 640), null);
  assert.equal(coverSrc({ ...cover, w640: 'https://evil.example/x.png' }, 640), null);
});

test('coverState tells the current cover from a candidate and from no file', () => {
  assert.equal(coverState('a1', 'a1'), 'current');
  assert.equal(coverState('a1', 'b2'), 'available');
  assert.equal(coverState(null, 'b2'), 'available');
  assert.equal(coverState('a1', null), 'unavailable');
});
