// SPDX-License-Identifier: AGPL-3.0-or-later
// The landing host's sitemap: the landing, the blog and every published article. Without a blog
// configured it lists only the landing; with Sanity unreadable it is a 503 rather than a sitemap
// that drops every article.
import type { APIRoute } from 'astro';
import { sitemap } from '../lib/blog/feed.ts';
import { allPosts } from '../lib/blog/sanity.ts';
import { blogSanity, landingOrigin } from '../lib/config.ts';

export const GET: APIRoute = async ({ locals, url }) => {
  if (!locals.landing) return new Response(null, { status: 404 });
  const origin = landingOrigin() ?? url.origin;
  const urls: { loc: string; lastmod?: string | null }[] = [{ loc: `${origin}/` }];
  const sanity = blogSanity();
  if (sanity) {
    const posts = await allPosts(sanity);
    if (!posts.ok)
      return new Response(null, {
        status: 503,
        headers: { 'retry-after': '300', 'cache-control': 'no-store' },
      });
    urls.push({ loc: `${origin}/blog`, lastmod: posts.data[0]?.publishedAt });
    for (const post of posts.data)
      urls.push({
        loc: `${origin}/blog/${post.slug}`,
        lastmod: post.updatedAt ?? post.publishedAt,
      });
  }
  return new Response(sitemap(urls), {
    headers: {
      'content-type': 'application/xml; charset=utf-8',
      'cache-control': 'public, max-age=3600',
    },
  });
};
