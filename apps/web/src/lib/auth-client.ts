// SPDX-License-Identifier: AGPL-3.0-or-later
// Browser-side Better Auth client (same origin, so no baseURL). Generic OIDC is registered on
// the server as a social provider, so `signIn.social({ provider: 'oidc' })` covers it.
import { magicLinkClient } from 'better-auth/client/plugins';
import { createAuthClient } from 'better-auth/react';

export const authClient = createAuthClient({
  plugins: [magicLinkClient()],
});
