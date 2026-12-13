// SPDX-License-Identifier: AGPL-3.0-or-later
// The landing's public blog (/blog, B1–B5). Only the frame: articles come from Sanity and are
// published in Spanish; with English chosen, the frame changes and the articles do not.
import type { blogEs } from './blog.es.ts';

export const blogEn: typeof blogEs = {
  nav: 'Blog',
  kicker: 'Blog · Shoot notes',
  title: 'How a real shoot gets prepared',
  lead: 'Locations, light, tides and permits: what we learn preparing shoots, told plainly.',
  metaTitle: 'Blog · Lightwake',
  metaDescription:
    'Shoot notes from Lightwake: how locations, light, tides and permits get prepared.',
  feedTitle: 'Lightwake · Blog',
  filters: 'Filter by category',
  all: 'All',
  readArticle: 'Read the article',
  minutes: '{n} min',
  minutesLong: '{n} min read',
  older: 'Older articles',
  newer: 'Newer articles',
  page: 'Page {n}',
  breadcrumb: 'Breadcrumb',
  by: 'By {name}',
  keepReading: 'Keep reading',
  allBlog: '← All of the blog',
  copyLink: 'Copy link',
  copied: 'Link copied',
  copyByHand: 'Copy it from the address bar',
  onlySpanish: 'This article is only available in Spanish.',
  rss: 'RSS',
  signature: 'Lightwake · AGPL-3.0',
  emptyTitle: 'Nothing published yet',
  emptyBody: 'We are writing the first shoot notes. Meanwhile, you can see how Lightwake works.',
  emptyCta: 'See how it works',
  downTitle: 'The blog cannot load right now',
  downBody: "It's not you: we could not read the articles. Try again in a while.",
  downCta: 'Try again',
  missingTitle: 'This article does not exist',
  missingBody: 'It may have been withdrawn, or the link may be mistyped.',
  missingCta: 'Go to the blog',
};
