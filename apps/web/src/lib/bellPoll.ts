// SPDX-License-Identifier: AGPL-3.0-or-later
// How the notification bell keeps itself fresh without knocking on a closed door.
//
// The bell polls once a minute. Two cases made that poll pure noise: a tab left in the background
// for days, and a tab whose session ended (it expired or was revoked). The second one answered 401
// every minute, for ever, because the poll swallowed the error and tried again. So:
//
// - a hidden page does not poll; when it comes back to the front it refreshes once and resumes;
// - a 401 ends the polling for the life of the page. Signing in again loads a new page, and that
//   page polls again. Any other failure (a network blip, a 503) is worth another try a minute later.
import { ApiError } from './api.ts';

export const BELL_POLL_MS = 60_000;

/** A 401: the session is gone, and asking again with the same cookie will not bring it back. */
export function sessionGone(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

/** The part of `document` the poll needs, so the tests can hand it a fake. */
export interface PageVisibility {
  readonly visibilityState: DocumentVisibilityState;
  addEventListener(type: 'visibilitychange', listener: () => void): void;
  removeEventListener(type: 'visibilitychange', listener: () => void): void;
}

/** The part of `window` the poll needs: focus, and the timers. */
export interface PageWindow {
  addEventListener(type: 'focus', listener: () => void): void;
  removeEventListener(type: 'focus', listener: () => void): void;
  setInterval(handler: () => void, ms: number): unknown;
  clearInterval(id: unknown): void;
}

/**
 * Calls `refresh` every `everyMs` while the page is visible, once more each time it comes back to
 * the front, and on window focus. Returns the function that stops all of it.
 */
export function pollWhileVisible(
  refresh: () => void,
  page: PageVisibility,
  win: PageWindow,
  everyMs: number = BELL_POLL_MS,
): () => void {
  let timer: unknown = null;
  const start = () => {
    if (timer === null) timer = win.setInterval(refresh, everyMs);
  };
  const pause = () => {
    if (timer !== null) win.clearInterval(timer);
    timer = null;
  };
  const onVisibility = () => {
    if (page.visibilityState === 'visible') {
      refresh();
      start();
    } else {
      pause();
    }
  };
  const onFocus = () => {
    if (page.visibilityState === 'visible') refresh();
  };
  if (page.visibilityState === 'visible') start();
  page.addEventListener('visibilitychange', onVisibility);
  win.addEventListener('focus', onFocus);
  return () => {
    pause();
    page.removeEventListener('visibilitychange', onVisibility);
    win.removeEventListener('focus', onFocus);
  };
}
