// SPDX-License-Identifier: AGPL-3.0-or-later
// Better Auth client with the One Tap plugin. Imported only from the browser (dynamic import), so the
// Google script is never loaded on the server or on pages without the Google provider.
import { createAuthClient } from 'better-auth/client';
import { oneTapClient } from 'better-auth/client/plugins';
import type { LoginErrorKey } from './loginError.ts';
import { googleButtonConfig, oneTapErrorKey } from './one-tap.ts';

/**
 * Renders the official Google button in `container`, which shows the detected account. Returns
 * `true` when Google painted it (its iframe hangs from the container with a size). Otherwise (script blocked,
 * origin not authorised, no Google session) it returns `false` and the page keeps its own button.
 * Membership is not decided here: after the callback the middleware asks the API, and an account
 * without an invitation is signed out and sent to /entrar?error=not_allowed, as with the redirect flow.
 */
export async function renderGoogleButton(options: {
  clientId: string;
  container: HTMLElement;
  theme: string | null;
  locale: string;
  callbackURL: string;
  onError: (key: LoginErrorKey) => void;
}): Promise<boolean> {
  const { clientId, container, theme, locale, callbackURL, onError } = options;
  const client = createAuthClient({
    plugins: [oneTapClient({ clientId, autoSelect: false, context: 'signin' })],
  });
  // A fresh slot: nothing an earlier paint left stays (the page paints once per load). It stays
  // transparent until Google's iframe has its size: before that Google shows a fallback button of its
  // own (in the browser's language, not `locale`) next to a 0-px iframe, and when the iframe grows the
  // fallback is still there for a moment: two Google buttons in two languages. Meanwhile the page
  // keeps its own button. Transparent, not `visibility: hidden`: Google only sizes an iframe it can
  // see, so a hidden slot never gets its button.
  const slot = document.createElement('div');
  slot.style.position = 'absolute';
  slot.style.opacity = '0';
  slot.style.pointerEvents = 'none';
  container.replaceChildren(slot);
  await client.oneTap({
    callbackURL,
    fetchOptions: {
      onError: (ctx) => onError(oneTapErrorKey(ctx.response?.status)),
    },
    button: {
      container: slot,
      config: googleButtonConfig(theme, container.clientWidth, locale),
    },
  });
  for (let i = 0; i < 80; i++) {
    const frame = slot.querySelector('iframe');
    if (frame && frame.offsetHeight > 0) {
      // Google's fallback stays hidden for good once its iframe is up.
      for (const fallback of slot.querySelectorAll<HTMLElement>('[role="button"]')) {
        fallback.style.display = 'none';
      }
      slot.style.position = '';
      slot.style.opacity = '';
      slot.style.pointerEvents = '';
      return true;
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  return false;
}
