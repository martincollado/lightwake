// SPDX-License-Identifier: AGPL-3.0-or-later
// The landing host (ADR-050) is the only public, indexable face of an instance: its landing, the
// help and the legal documents. The studio has no robots file (every page is behind the session).
import type { APIRoute } from 'astro';
import { landingOrigin } from '../lib/config.ts';

export const GET: APIRoute = ({ locals, url }) => {
  if (!locals.landing) return new Response(null, { status: 404 });
  const origin = landingOrigin() ?? url.origin;
  const body = `User-agent: *\nAllow: /\nDisallow: /lista-de-espera\nSitemap: ${origin}/sitemap.xml\n`;
  return new Response(body, {
    headers: {
      'content-type': 'text/plain; charset=utf-8',
      'cache-control': 'public, max-age=3600',
    },
  });
};
