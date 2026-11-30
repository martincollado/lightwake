// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure logic of Google One Tap and the official Google button (same shape as an earlier project of the author
// ADR-015), kept apart from the browser client so it can be tested.
import type { LoginErrorKey } from './loginError.ts';

/** The Google button is rendered only when the instance has a Google client ID. */
export function hasGoogleClientId(clientId: string | null | undefined): clientId is string {
  return typeof clientId === 'string' && clientId.trim().length > 0;
}

export interface GoogleButtonConfig {
  type: 'standard';
  theme: 'outline' | 'filled_black';
  size: 'large';
  text: 'continue_with';
  shape: 'rectangular';
  logo_alignment: 'left';
  width: number;
  locale: string;
}

/**
 * The official button shows the detected Google account ("Continue as …", photo and email) when the
 * browser has a Google session. Google caps the width at 400 px and refuses less than 200. The theme
 * follows the page (dark page -> black button).
 */
export function googleButtonConfig(
  theme: string | null | undefined,
  containerWidth: number,
  locale: string,
): GoogleButtonConfig {
  return {
    type: 'standard',
    theme: theme === 'light' ? 'outline' : 'filled_black',
    size: 'large',
    text: 'continue_with',
    shape: 'rectangular',
    logo_alignment: 'left',
    width: Math.min(400, Math.max(200, Math.round(containerWidth) || 320)),
    locale,
  };
}

/**
 * Error state for a failed `/api/auth/one-tap/callback`. A refused account gets the same
 * "not allowed" message as the redirect flow; anything else is the generic failure. Better Auth
 * answers 401 when the admission hook (auth.ts) refused to create the login, 403 comes from the
 * membership check.
 */
export function oneTapErrorKey(status: number | undefined): LoginErrorKey {
  return status === 403 || status === 401 ? 'not_allowed' : 'failed';
}

/**
 * Whether this device should skip Google's own button and sign in with the redirect flow. Google's
 * button opens a popup, and mobile browsers (iOS Safari, in-app browsers) block it or lose its
 * callback: on a phone the button did nothing (26 Nov 2026). A coarse pointer means a touch device.
 */
export function prefersRedirectSignIn(
  matchMedia: ((query: string) => { matches: boolean }) | undefined,
): boolean {
  return matchMedia?.('(pointer: coarse)').matches ?? false;
}
