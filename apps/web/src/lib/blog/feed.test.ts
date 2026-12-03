// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { rss, sitemap } from './feed.ts';
import type { PostCard } from './sanity.ts';

const post: PostCard = {
  title: 'Marea & luz <baja>',
  slug: 'marea-baja',
  excerpt: 'Cuándo "rodar"',
  publishedAt: '2026-12-01T09:00:00Z',
  updatedAt: null,
  readingMinutes: 4,
  cover: null,
  categories: [{ title: 'Luz y tiempo', slug: 'luz-y-tiempo' }],
};

test('rss escapes and links each article', () => {
  const xml = rss({
    origin: 'https://lightwake.app',
    title: 'T',
    description: 'D',
    language: 'es',
    posts: [post],
  });
  assert.match(xml, /<title>Marea &amp; luz &lt;baja&gt;<\/title>/);
  assert.match(xml, /<link>https:\/\/lightwake.app\/blog\/marea-baja<\/link>/);
  assert.match(xml, /<pubDate>Tue, 01 Dec 2026 09:00:00 GMT<\/pubDate>/);
  assert.match(xml, /<description>Cuándo &quot;rodar&quot;<\/description>/);
  assert.match(xml, /<category>Luz y tiempo<\/category>/);
});

test('an empty feed is still valid', () => {
  const xml = rss({ origin: 'https://x', title: 'T', description: 'D', language: 'es', posts: [] });
  assert.match(xml, /<channel>.*<\/channel>/s);
  assert.doesNotMatch(xml, /<item>/);
});

test('sitemap lists urls with a day as lastmod', () => {
  const xml = sitemap([
    { loc: 'https://x/' },
    { loc: 'https://x/blog/a', lastmod: '2026-12-01T09:00:00Z' },
  ]);
  assert.match(xml, /<url><loc>https:\/\/x\/<\/loc><\/url>/);
  assert.match(xml, /<lastmod>2026-12-01<\/lastmod>/);
});
