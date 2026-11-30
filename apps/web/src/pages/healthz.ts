// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';

export const prerender = false;

// LIGHTWAKE_VERSION is set by the image build (ARG APP_VERSION, ADR-034); "dev" outside a release.
export const GET: APIRoute = () =>
  Response.json({ status: 'ok', version: process.env.LIGHTWAKE_VERSION ?? 'dev' });
