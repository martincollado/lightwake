// SPDX-License-Identifier: AGPL-3.0-or-later
// The blog's RSS 2.0 feed and the landing's sitemap, as plain strings (no dependency).
import type { PostCard } from './sanity.ts';

const xml = (text: string): string =>
  text.replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' })[c] as string,
  );

const rfc822 = (iso: string): string => {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? new Date(0).toUTCString() : date.toUTCString();
};

export function rss(input: {
  origin: string;
  title: string;
  description: string;
  language: string;
  posts: PostCard[];
}): string {
  const { origin, posts } = input;
  const items = posts
    .map((p) => {
      const link = `${origin}/blog/${p.slug}`;
      const categories = p.categories.map((c) => `<category>${xml(c.title)}</category>`).join('');
      return `<item><title>${xml(p.title)}</title><link>${xml(link)}</link><guid isPermaLink="true">${xml(link)}</guid><pubDate>${rfc822(p.publishedAt)}</pubDate>${
        p.excerpt ? `<description>${xml(p.excerpt)}</description>` : ''
      }${categories}</item>`;
    })
    .join('');
  const built = posts[0] ? `<lastBuildDate>${rfc822(posts[0].publishedAt)}</lastBuildDate>` : '';
  return `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel><title>${xml(input.title)}</title><link>${xml(`${origin}/blog`)}</link><description>${xml(input.description)}</description><language>${xml(input.language)}</language><atom:link href="${xml(`${origin}/blog/rss.xml`)}" rel="self" type="application/rss+xml"/>${built}${items}</channel></rss>
`;
}

export function sitemap(urls: { loc: string; lastmod?: string | null }[]): string {
  const body = urls
    .map(
      (u) =>
        `<url><loc>${xml(u.loc)}</loc>${u.lastmod ? `<lastmod>${xml(u.lastmod.slice(0, 10))}</lastmod>` : ''}</url>`,
    )
    .join('');
  return `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${body}</urlset>
`;
}
