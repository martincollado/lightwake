// SPDX-License-Identifier: AGPL-3.0-or-later
import { defineConfig } from 'wxt';

// One codebase for Chrome (and other Chromium browsers) and Firefox. Nothing here is published to
// a store (docs/clipper.md): `wxt build` / `wxt build -b firefox` produce an unpacked extension.
export default defineConfig({
  // Not published to Firefox's store yet (docs/clipper.md); the data-collection declaration that
  // the store requires is decided together with the listing.
  suppressWarnings: { firefoxDataCollection: true },
  manifest: ({ browser }) => ({
    default_locale: 'es',
    name: '__MSG_extName__',
    description: '__MSG_extDescription__',
    icons: {
      16: 'icon/16.png',
      32: 'icon/32.png',
      48: 'icon/48.png',
      128: 'icon/128.png',
    },
    action: { default_title: '__MSG_actionTitle__' },
    permissions: ['storage', 'activeTab', 'scripting', 'contextMenus', 'identity'],
    // The Lightwake instance is configurable (self-hosting), so its origin is requested at
    // connect time with `permissions.request`, together with the redirect origin of the sign-in
    // tab. The patterns below only bound what may be requested: https anywhere, plain http only
    // for a local development instance. Image hosts are requested the same way when an image
    // cannot be read without it.
    optional_host_permissions: ['https://*/*', 'http://localhost/*', 'http://127.0.0.1/*'],
    commands: {
      _execute_action: {
        suggested_key: { default: 'Ctrl+Shift+S', mac: 'Command+Shift+S' },
      },
    },
    // Chrome flags this key as unrecognised, so only Firefox gets it.
    ...(browser === 'firefox'
      ? {
          browser_specific_settings: {
            gecko: { id: 'clipper@lightwake.app', strict_min_version: '128.0' },
          },
        }
      : {}),
  }),
});
