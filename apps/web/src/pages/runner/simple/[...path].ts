// SPDX-License-Identifier: AGPL-3.0-or-later
// The wheel index of the Mac runner (docs/runner.md) is static: the image build writes it into
// dist/client/runner/simple/, which the Node adapter serves before any page. This route only
// answers what is NOT in that index (uv asks for `httpx/`, `pydantic/`... because --index goes
// before PyPI) with a plain 404, so uv moves on to the next index instead of getting the sign-in
// redirect or an HTML page.
import type { APIRoute } from 'astro';

export const GET: APIRoute = () =>
  new Response('not found\n', {
    status: 404,
    headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-cache' },
  });
export const HEAD = GET;
