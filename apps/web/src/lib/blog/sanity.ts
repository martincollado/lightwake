// SPDX-License-Identifier: AGPL-3.0-or-later
// The blog's reader: GROQ over Sanity's API CDN, with no credential (the dataset is public; the
// operator console writes it; Cloud edition, ADR-048). Only what is published AND dated now or earlier is
// ever asked for: a draft or a scheduled article is not a page here.
//
// Every call answers `{ ok: false }` instead of throwing when Sanity cannot be read, so the pages
// can tell «no articles» (200) from «could not read» (503): two different things.

/** Sanity's API version, pinned with a date (the console writes with the same one). */
export const API_VERSION = '2024-01-01';
/** A slow CMS must not hang the page: past this the blog says it cannot load now. */
const TIMEOUT_MS = 5000;
/** Articles per page of the archive (one featured + a grid). */
export const PAGE_SIZE = 10;

export type Sanity = { projectId: string; dataset: string };
export type Read<T> = { ok: true; data: T } | { ok: false };

export type Category = { title: string; slug: string };
export type Cover = { url: string; alt: string; width: number | null; height: number | null };
export type PostCard = {
  title: string;
  slug: string;
  excerpt: string | null;
  publishedAt: string;
  updatedAt: string | null;
  readingMinutes: number | null;
  cover: Cover | null;
  categories: Category[];
};
export type Author = { name: string; image: string | null };
export type Post = PostCard & { body: unknown[]; author: Author | null };

/**
 * What is public: published (not a draft), with a slug, dated now or earlier. «Now» travels as
 * `$now`, the END of the current minute, instead of GROQ's `now()`: the API CDN keys its cache on
 * the URL, so a scheduled article appears within a minute of its time instead of whenever a cached
 * answer computed before it happens to expire. Rounded up, not down: publishing stamps the second
 * (15:09:05), and rounding down would hide an article the console just called published until the
 * minute turns. The price is that a scheduled one may show up to a minute early. Both sides go
 * through `dateTime()`: as plain strings `…:00Z` sorts after `…:00.000Z` and an offset compares wrong.
 */
const LIVE =
  '_type == "post" && !(_id in path("drafts.**")) && defined(slug.current) && defined(publishedAt) && dateTime(publishedAt) <= dateTime($now)';

/** The start of the next minute as an ISO string, the `$now` every query of the blog compares with. */
export function minuteNow(at: Date = new Date()): string {
  const minute = new Date(at);
  minute.setUTCSeconds(0, 0);
  minute.setUTCMinutes(minute.getUTCMinutes() + 1);
  return minute.toISOString().replace('.000Z', 'Z');
}

const CARD = `
  title,
  "slug": slug.current,
  excerpt,
  publishedAt,
  "updatedAt": _updatedAt,
  readingMinutes,
  "cover": select(defined(featuredImage.asset) => {
    "url": featuredImage.asset->url,
    "alt": coalesce(featuredImage.alt, ""),
    "width": featuredImage.asset->metadata.dimensions.width,
    "height": featuredImage.asset->metadata.dimensions.height
  }, null),
  "categories": coalesce(categories[]->{title, "slug": slug.current}, [])
`;

export async function query<T>(
  sanity: Sanity,
  groq: string,
  params: Record<string, unknown> = {},
  fetcher: typeof fetch = fetch,
): Promise<Read<T>> {
  const url = new URL(
    `https://${sanity.projectId}.apicdn.sanity.io/v${API_VERSION}/data/query/${sanity.dataset}`,
  );
  url.searchParams.set('query', groq);
  if (groq.includes('$now') && !('now' in params))
    url.searchParams.set('$now', JSON.stringify(minuteNow()));
  // Parameters travel JSON-encoded as `$name`: never interpolated into the query (GROQ injection).
  for (const [key, value] of Object.entries(params))
    url.searchParams.set(`$${key}`, JSON.stringify(value));
  try {
    const response = await fetcher(url, {
      headers: { accept: 'application/json' },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!response.ok) return { ok: false };
    const body = (await response.json()) as { result?: T };
    return body.result === undefined ? { ok: false } : { ok: true, data: body.result };
  } catch {
    return { ok: false };
  }
}

/** One page of the archive, newest first, optionally of one category (by slug). */
export function listPosts(
  sanity: Sanity,
  { page = 1, category = '' }: { page?: number; category?: string } = {},
  fetcher?: typeof fetch,
): Promise<Read<{ items: PostCard[]; total: number }>> {
  const from = (Math.max(1, page) - 1) * PAGE_SIZE;
  const filter = `${LIVE} && ($category == "" || $category in categories[]->slug.current)`;
  return query(
    sanity,
    `{
      "items": *[${filter}] | order(publishedAt desc, _id asc) [$from...$to] {${CARD}},
      "total": count(*[${filter}])
    }`,
    { category, from, to: from + PAGE_SIZE },
    fetcher,
  );
}

/** The categories that have at least one public article: an empty filter is never drawn. */
export function usedCategories(sanity: Sanity, fetcher?: typeof fetch): Promise<Read<Category[]>> {
  return query(
    sanity,
    `*[_type == "category" && !(_id in path("drafts.**")) && defined(slug.current)
       && count(*[${LIVE} && references(^._id)]) > 0] | order(title asc) {title, "slug": slug.current}`,
    {},
    fetcher,
  );
}

/** One public article by slug (null when there is none), with up to three to keep reading. */
export function getPost(
  sanity: Sanity,
  slug: string,
  fetcher?: typeof fetch,
): Promise<Read<{ post: Post | null; more: PostCard[] }>> {
  return query(
    sanity,
    `{
      "post": *[${LIVE} && slug.current == $slug][0] {
        ${CARD},
        body,
        "author": select(defined(author) => author->{name, "image": image.asset->url}, null)
      },
      "more": *[${LIVE} && slug.current != $slug] | order(publishedAt desc) [0...3] {${CARD}}
    }`,
    { slug },
    fetcher,
  );
}

/** Every public article, lightly, for the feed and the sitemap (newest first, capped). */
export function allPosts(sanity: Sanity, fetcher?: typeof fetch): Promise<Read<PostCard[]>> {
  return query(sanity, `*[${LIVE}] | order(publishedAt desc) [0...500] {${CARD}}`, {}, fetcher);
}

/** A slug as the console writes them; anything else is not looked up at all. */
export const isSlug = (value: string | undefined): value is string =>
  !!value && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(value) && value.length <= 200;
