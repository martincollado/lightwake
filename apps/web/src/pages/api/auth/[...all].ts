// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { getAuth } from '../../../lib/auth.ts';

export const prerender = false;

/** Better Auth owns everything under /api/auth. */
export const ALL: APIRoute = ({ request }) => getAuth().handler(request);
