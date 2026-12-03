// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { avatarSrc, coverSet, coverSrc } from './image.ts';

const asset = 'https://cdn.sanity.io/images/demo1234/production/abc-4000x3000.jpg';

test('a 16:9 crop resized and re-encoded on the CDN', () => {
  assert.equal(coverSrc(asset, 800), `${asset}?w=800&h=450&fit=crop&auto=format&q=75`);
});

test('only cdn.sanity.io over https is an image', () => {
  assert.equal(coverSrc('https://evil.example/x.jpg', 800), null);
  assert.equal(coverSrc('http://cdn.sanity.io/x.jpg', 800), null);
  assert.equal(coverSrc(null, 800), null);
  assert.equal(coverSet('nope'), null);
});

test('srcset stops at the largest width asked for', () => {
  const set = coverSet(asset, 800);
  assert.ok(set);
  assert.equal(set.srcset.split(', ').length, 2);
  assert.match(set.src, /w=800/);
});

test('avatar is a small square', () => {
  assert.match(avatarSrc(asset, 64) ?? '', /w=64&h=64&fit=crop/);
});
