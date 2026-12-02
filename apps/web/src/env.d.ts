// SPDX-License-Identifier: AGPL-3.0-or-later
/// <reference types="astro/client" />

declare namespace App {
  interface Locals {
    /** True on the landing host (`LANDING_HOST`, ADR-050): no session, only public pages. */
    landing: boolean;
    locale: import('./lib/i18n/index.ts').Locale;
    t: import('./lib/i18n/index.ts').Messages;
    /** The preference (dark | light | system); the resolved theme is applied in the browser. */
    themePref: import('./lib/types.ts').ThemePref;
    /** Signed-in user from Better Auth (or the dev bypass). Null on public pages. */
    user: { id: string; name: string; email: string; image: string | null } | null;
    /** The API's view of the user. Null when the API is unreachable. */
    me: import('./lib/types.ts').Me | null;
    api: import('./lib/api.ts').Api;
    /** Visible-project list, fetched once per request on demand (null when the API fails). */
    projectList: () => Promise<import('./lib/types.ts').ProjectSummary[] | null>;
    /** The workspaces of the person (the sidebar switcher), once per request (null when the API fails). */
    workspaceList: () => Promise<import('./lib/workspaces.ts').WorkspaceItem[] | null>;
    /** The slug the sidebar keeps showing: the open project, or the remembered one if still visible. */
    lastProject: string | null;
  }
}
