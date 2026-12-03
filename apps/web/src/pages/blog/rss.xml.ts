// SPDX-License-Identifier: AGPL-3.0-or-later
// The blog's RSS 2.0 feed (linked from the footer and every blog page's <head>). Same rules as the
// archive: only the landing host, only with a blog configured, and a 503 when Sanity is unreadable
// (an empty feed would tell readers' apps that every article was withdrawn).
import type { APIRoute } from 'astro';
import { rss } from '../../lib/blog/feed.ts';
import { allPosts } from '../../lib/blog/sanity.ts';
import { blogSanity, landingOrigin } from '../../lib/config.ts';
import { getMessages } from '../../lib/i18n/index.ts';

export const GET: APIRoute = async ({ locals, url }) => {
  const sanity = blogSanity();
  if (!locals.landing || !sanity) return new Response(null, { status: 404 });
  const posts = await allPosts(sanity);
  if (!posts.ok)
    return new Response(null, {
      status: 503,
      headers: { 'retry-after': '120', 'cache-control': 'no-store' },
    });
  // Always Spanish, like the articles: the feed is cached publicly, so it cannot follow a cookie.
  const b = getMessages('es').blog;
  const body = rss({
    origin: landingOrigin() ?? url.origin,
    title: b.feedTitle,
    description: b.metaDescription,
    // The articles are Spanish whatever the frame's language.
    language: 'es',
    posts: posts.data.slice(0, 50),
  });
  return new Response(body, {
    headers: {
      'content-type': 'application/rss+xml; charset=utf-8',
      'cache-control': 'public, max-age=300',
    },
  });
};
