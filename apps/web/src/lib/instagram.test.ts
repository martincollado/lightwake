// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  authorLabel,
  clampHeight,
  cleanHandle,
  clearUnavailable,
  EMBED_MAX_HEIGHT,
  EMBED_MIN_HEIGHT,
  embedSignal,
  embedUrl,
  instagramOf,
  loadUnavailable,
  markUnavailable,
  nextEmbedState,
  parseInstagramUrl,
  parseUnavailable,
  saveErrorKey,
  saveUnavailable,
  UNAVAILABLE_KEY,
} from './instagram.ts';

test('links are normalised like the server does', () => {
  const cases: [string, string, string, string | null][] = [
    [
      'https://www.instagram.com/p/DKq3x9aRt2L/',
      'https://www.instagram.com/p/DKq3x9aRt2L/',
      'p',
      null,
    ],
    [
      'instagram.com/p/DKq3x9aRt2L/?utm_source=ig_web',
      'https://www.instagram.com/p/DKq3x9aRt2L/',
      'p',
      null,
    ],
    [
      'https://www.instagram.com/reels/BBBBB22222/',
      'https://www.instagram.com/reel/BBBBB22222/',
      'reel',
      null,
    ],
    [
      'https://www.instagram.com/tv/EEEEE55555/',
      'https://www.instagram.com/tv/EEEEE55555/',
      'tv',
      null,
    ],
    [
      'https://www.instagram.com/Some.Maker/reel/DDDDD44444/',
      'https://www.instagram.com/reel/DDDDD44444/',
      'reel',
      'some.maker',
    ],
    ['  https://instagr.am/p/AAAAA11111/  ', 'https://www.instagram.com/p/AAAAA11111/', 'p', null],
    ['m.instagram.com/p/AAAAA11111', 'https://www.instagram.com/p/AAAAA11111/', 'p', null],
  ];
  for (const [raw, url, kind, author] of cases) {
    const link = parseInstagramUrl(raw);
    assert.ok(link, raw);
    assert.deepEqual([link.url, link.kind, link.author], [url, kind, author], raw);
  }
});

test('anything that is not a post, reel or IGTV link is refused', () => {
  for (const raw of [
    '',
    '   ',
    'https://example.com/p/AAAAA11111/',
    'https://www.instagram.com/example.studio/',
    'https://www.instagram.com/stories/demo/123/',
    'https://www.instagram.com/p/',
    'https://www.instagram.com/p/a/',
    'ftp://www.instagram.com/p/AAAAA11111/',
    'https://evil.example/https://www.instagram.com/p/AAAAA11111/',
    'https://instagram.com.evil.example/p/AAAAA11111/',
    'https://www.instagram.com/explore/p/AAAAA11111/',
    'not a link at all',
  ]) {
    assert.equal(parseInstagramUrl(raw), null, raw);
  }
});

test('handles are cleaned and checked', () => {
  assert.equal(cleanHandle('@Mareas.Del_Norte'), 'mareas.del_norte');
  assert.equal(cleanHandle('  @@x '), 'x');
  assert.equal(cleanHandle('mareas.'), null);
  assert.equal(cleanHandle('has space'), null);
  assert.equal(cleanHandle('a'.repeat(31)), null);
  assert.equal(cleanHandle(''), null);
  assert.equal(cleanHandle(null), null);
});

test('a library reference tells its Instagram post from the tags, or from what the API sent', () => {
  const tagged = {
    tags: ['instagram', 'author:mareasdelnorte', 'collection:luz', 'niebla'],
    source: 'https://www.instagram.com/p/DKq3x9aRt2L/',
  };
  const info = instagramOf(tagged);
  assert.deepEqual(info, {
    url: 'https://www.instagram.com/p/DKq3x9aRt2L/',
    shortcode: 'DKq3x9aRt2L',
    kind: 'p',
    author: 'mareasdelnorte',
    collections: ['luz'],
  });
  assert.equal(authorLabel(info), '@mareasdelnorte');
  assert.equal(
    authorLabel({ author: null, kind: 'reel', shortcode: 'BBBBB22222' }),
    'instagram.com/reel/BBBBB22222',
  );
  const sent = { url: 'u', shortcode: 's', kind: 'p' as const, author: null, collections: [] };
  assert.equal(instagramOf({ tags: [], source: null, instagram: sent }), sent);
  assert.equal(
    instagramOf({ tags: ['niebla'], source: 'https://www.instagram.com/p/DKq3x9aRt2L/' }),
    null,
  );
  assert.equal(instagramOf({ tags: ['instagram'], source: 'https://example.com/x' }), null);
  assert.equal(instagramOf({ tags: ['instagram'], source: null }), null);
});

test('the embed address is the official embed page of that post', () => {
  assert.equal(
    embedUrl({ kind: 'reel', shortcode: 'BBBBB22222' }),
    'https://www.instagram.com/reel/BBBBB22222/embed/',
  );
});

test('the embed frame is read by what it says and where it says it from', () => {
  const origin = 'https://www.instagram.com';
  assert.deepEqual(embedSignal(origin, '{"type":"LOADING","details":{}}'), { type: 'loading' });
  assert.deepEqual(embedSignal(origin, { type: 'LOADING', details: {} }), { type: 'loading' });
  assert.deepEqual(embedSignal(origin, '{"type":"MEASURE","details":{"height":689}}'), {
    type: 'ready',
    height: 689,
  });
  assert.deepEqual(embedSignal(origin, '{"type":"MOUNTED","details":{"styles":[]}}'), {
    type: 'ready',
    height: null,
  });
  assert.deepEqual(embedSignal(origin, '{"type":"MEASURE","details":{"height":"x"}}'), {
    type: 'ready',
    height: null,
  });
  // not Instagram, not JSON, not an object: ignored
  assert.deepEqual(
    embedSignal('https://evil.example', '{"type":"MEASURE","details":{"height":9}}'),
    {
      type: 'other',
    },
  );
  assert.deepEqual(embedSignal(origin, 'hello'), { type: 'other' });
  assert.deepEqual(embedSignal(origin, 42), { type: 'other' });
  assert.deepEqual(embedSignal(origin, null), { type: 'other' });
});

test('heights are kept within what a panel can show', () => {
  assert.equal(clampHeight(5), EMBED_MIN_HEIGHT);
  assert.equal(clampHeight(99999), EMBED_MAX_HEIGHT);
  assert.equal(clampHeight(564.4), 564);
});

test('the embed state moves only by the person click and what the frame answers', () => {
  assert.equal(nextEmbedState('idle', 'load'), 'loading');
  assert.equal(nextEmbedState('idle', 'timeout'), 'idle');
  assert.equal(nextEmbedState('idle', 'ready'), 'idle');
  assert.equal(nextEmbedState('loading', 'ready'), 'loaded');
  assert.equal(nextEmbedState('loading', 'timeout'), 'unavailable');
  assert.equal(nextEmbedState('loaded', 'timeout'), 'loaded');
  assert.equal(nextEmbedState('loading', 'silent'), 'idle');
  assert.equal(nextEmbedState('loaded', 'silent'), 'loaded');
  assert.equal(nextEmbedState('unavailable', 'silent'), 'unavailable');
  assert.equal(nextEmbedState('loaded', 'hide'), 'idle');
  assert.equal(nextEmbedState('loading', 'hide'), 'idle');
  assert.equal(nextEmbedState('unavailable', 'hide'), 'unavailable');
  assert.equal(nextEmbedState('unavailable', 'retry'), 'loading');
  assert.equal(nextEmbedState('idle', 'retry'), 'idle');
});

test('the unavailable marks survive bad storage and are set and cleared per reference', () => {
  assert.deepEqual(parseUnavailable(null), {});
  assert.deepEqual(parseUnavailable('not json'), {});
  assert.deepEqual(parseUnavailable('[1,2]'), {});
  assert.deepEqual(parseUnavailable('{"a":"2026-12-01T10:42:00.000Z","b":3,"c":"nope"}'), {
    a: '2026-12-01T10:42:00.000Z',
  });
  const at = new Date('2026-12-01T10:42:00Z');
  const marked = markUnavailable({ x: '2026-11-30T00:00:00.000Z' }, 'a', at);
  assert.deepEqual(marked, { x: '2026-11-30T00:00:00.000Z', a: '2026-12-01T10:42:00.000Z' });
  assert.deepEqual(clearUnavailable(marked, 'a'), { x: '2026-11-30T00:00:00.000Z' });
  assert.deepEqual(clearUnavailable({}, 'a'), {});
});

test('the unavailable marks go to storage and back, and a blocked storage is not an error', () => {
  const data = new Map<string, string>();
  const storage = {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
  };
  saveUnavailable(storage, { a: '2026-12-01T10:42:00.000Z' });
  assert.ok(data.has(UNAVAILABLE_KEY));
  assert.deepEqual(loadUnavailable(storage), { a: '2026-12-01T10:42:00.000Z' });
  const blocked = {
    getItem: () => {
      throw new Error('blocked');
    },
    setItem: () => {
      throw new Error('blocked');
    },
  };
  assert.deepEqual(loadUnavailable(blocked), {});
  assert.doesNotThrow(() => saveUnavailable(blocked, { a: '2026-12-01T10:42:00.000Z' }));
  assert.deepEqual(loadUnavailable(null), {});
});

test('the server code for a refused link maps to the catalogued message', () => {
  assert.equal(saveErrorKey('invalid_instagram_url'), 'invalidLink');
  assert.equal(saveErrorKey('other'), null);
  assert.equal(saveErrorKey(null), null);
});
