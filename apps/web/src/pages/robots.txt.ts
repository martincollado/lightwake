// SPDX-License-Identifier: AGPL-3.0-or-later
// The landing host (ADR-050) is the only public, indexable face of an instance: its landing, the
// help and the legal documents. The studio has no robots file (every page is behind the session).
import type { APIRoute } from 'astro';

export const GET: APIRoute = ({ locals }) => {
  if (!locals.landing) return new Response(null, { status: 404 });
  return new Response('User-agent: *\nAllow: /\nDisallow: /lista-de-espera\n', {
    headers: {
      'content-type': 'text/plain; charset=utf-8',
      'cache-control': 'public, max-age=3600',
    },
  });
};
