// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Background worker: the only owner of tokens, token renewal and uploads. The popup is a view
// that sends it requests (src/lib/messages.ts). Every listener is registered synchronously: an
// MV3 worker is killed when idle and restarted for the event that wakes it.

import { browser } from 'wxt/browser';
import { Api, ApiError } from '../../src/lib/api';
import { localStore, sessionStore } from '../../src/lib/area';
import { Auth, type AuthResult } from '../../src/lib/auth';
import { DEFAULT_INSTANCE } from '../../src/lib/config';
import { toErrorCode } from '../../src/lib/errors';
import { getMessages } from '../../src/lib/i18n';
import { dataUrlToBlob } from '../../src/lib/image';
import { normalizeInstance } from '../../src/lib/instance';
import type { Replies, Reply, Request, Status } from '../../src/lib/messages';
import { isRedirect, OAuthError } from '../../src/lib/oauth';
import { KEYS, type Pending, type Settings } from '../../src/lib/store';

const MENU_IMAGE = 'lightwake-image';
const MENU_SELECTION = 'lightwake-selection';
/** A context-menu hand-off older than this is stale (the popup never opened). */
const PENDING_TTL_MS = 2 * 60 * 1000;
const INTENT_TTL_MS = 2 * 60 * 1000;

export default defineBackground(() => {
  const local = localStore();
  const session = sessionStore();
  const auth = new Auth({
    local,
    session,
    fetch: (input, init) => fetch(input, init),
    now: () => Date.now(),
    redirectUri: () => browser.identity.getRedirectURL(),
    openTab: async (url) => (await browser.tabs.create({ url })).id ?? null,
    closeTab: (id) => browser.tabs.remove(id),
  });
  const api = new Api({ auth, fetch: (input, init) => fetch(input, init) });

  // ── Context menu ────────────────────────────────────────────────────────────────────────────

  browser.runtime.onInstalled.addListener(async () => {
    const m = getMessages();
    await browser.contextMenus.removeAll();
    browser.contextMenus.create({ id: MENU_IMAGE, title: m.menu.save, contexts: ['image'] });
    browser.contextMenus.create({
      id: MENU_SELECTION,
      title: m.menu.save,
      contexts: ['selection'],
    });
  });

  browser.contextMenus.onClicked.addListener(async (info, tab) => {
    const pending: Pending | null =
      info.menuItemId === MENU_IMAGE && info.srcUrl
        ? {
            kind: 'image',
            srcUrl: info.srcUrl,
            selection: null,
            pageUrl: info.pageUrl ?? tab?.url ?? null,
            title: tab?.title ?? null,
            at: Date.now(),
          }
        : info.menuItemId === MENU_SELECTION && info.selectionText
          ? {
              kind: 'selection',
              srcUrl: null,
              selection: info.selectionText,
              pageUrl: info.pageUrl ?? tab?.url ?? null,
              title: tab?.title ?? null,
              at: Date.now(),
            }
          : null;
    if (!pending) return;
    // Both calls start before either is awaited: the popup may only open inside the click's user
    // gesture, and an await first could lose it. The write is queued ahead of the popup's read.
    const written = session.set(KEYS.pending, pending);
    try {
      await browser.action.openPopup();
    } catch {
      // Not allowed here (or no window): leave a mark, the popup reads the hand-off when opened.
      await browser.action.setBadgeText({ text: '•' });
    }
    await written;
  });

  // ── Sign-in: watch the tab for the redirect ─────────────────────────────────────────────────
  //
  // ADR-044 leaves the permissions of this watch unverified. It relies on the host permission for
  // the redirect origin that the popup requests together with the instance's, which is what makes
  // `tab.url` visible here without the broad `tabs` permission.

  const completing = new Set<number>();

  browser.tabs.onUpdated.addListener(async (tabId, changeInfo, tab) => {
    const url = changeInfo.url ?? tab.url;
    // Synchronous filter first, so a claim below is only ever taken for the redirect itself.
    if (!url || !isRedirect(url, browser.identity.getRedirectURL()) || completing.has(tabId))
      return;
    // Claimed before the first await: Chrome reports the redirect twice in a row (the URL change
    // and the load), and checking after `watches` let both events through, so the single-use code
    // was exchanged twice and the server revoked the grant it had just issued.
    completing.add(tabId);
    try {
      if (!(await auth.watches(tabId, url))) return;
      const result = await auth.complete(tabId, url);
      await announce(result);
    } finally {
      completing.delete(tabId);
    }
  });

  browser.tabs.onRemoved.addListener((tabId) => {
    void auth.tabClosed(tabId);
  });

  async function announce(result: AuthResult): Promise<void> {
    await browser.action.setBadgeText({ text: result.ok ? '✓' : '!' });
    browser.runtime.sendMessage({ type: 'auth-changed' }).catch(() => undefined);
  }

  // ── Connect ─────────────────────────────────────────────────────────────────────────────────
  //
  // The popup writes the intent, then asks for the host permissions in the same click (a prompt
  // can close the popup, notably in Firefox). Either `permissions.onAdded` here or the popup's
  // `connect` message starts the sign-in, whichever arrives first; taking the intent makes it
  // happen once.

  async function takeIntent(): Promise<string | null> {
    const intent = await session.get<{ instance: string; at: number }>(KEYS.connectIntent);
    await session.remove(KEYS.connectIntent);
    if (!intent || Date.now() - intent.at > INTENT_TTL_MS) return null;
    return normalizeInstance(intent.instance);
  }

  // One sign-in at a time: `permissions.onAdded` and the popup's `connect` both land here, and
  // taking the intent is a read followed by a remove, so without this both could open a tab.
  let signingIn: Promise<void> | null = null;

  function startSignIn(): Promise<void> {
    signingIn ??= (async () => {
      const instance = await takeIntent();
      if (!instance) return;
      try {
        await auth.begin(instance);
      } catch (error) {
        const code = error instanceof OAuthError ? error.code : 'unreachable';
        await session.set(KEYS.authResult, { ok: false, error: code, at: Date.now() });
        throw error;
      }
    })().finally(() => {
      signingIn = null;
    });
    return signingIn;
  }

  browser.permissions.onAdded.addListener(() => {
    startSignIn().catch(() => undefined);
  });

  // ── Requests from the popup ─────────────────────────────────────────────────────────────────

  async function status(): Promise<Status> {
    const grant = await auth.grant();
    const settings = await local.get<Settings>(KEYS.settings);
    await browser.action.setBadgeText({ text: '' });
    // Read once: a failed sign-in is told to the person a single time, not on every open.
    const authResult = await auth.authResult();
    if (authResult) await auth.clearAuthResult();
    return {
      connected: Boolean(grant?.refreshToken),
      instance: grant?.instance ?? settings?.instance ?? DEFAULT_INSTANCE,
      authResult,
    };
  }

  async function handle<K extends Request['type']>(
    req: Extract<Request, { type: K }>,
  ): Promise<Replies[K]>;
  async function handle(req: Request): Promise<Replies[Request['type']]> {
    switch (req.type) {
      case 'status':
        return status();
      case 'connect':
        await startSignIn();
        return null;
      case 'disconnect':
        await auth.disconnect();
        return null;
      case 'targets':
        return api.targets(req.projectId);
      case 'capture': {
        const { imageDataUrl, ...rest } = req.input;
        return api.capture({
          ...rest,
          image: imageDataUrl ? dataUrlToBlob(imageDataUrl) : null,
        });
      }
      case 'me':
        return api.me();
      case 'undo':
        return api.undo(req.referenceId);
      case 'take-pending': {
        const pending = await session.get<Pending>(KEYS.pending);
        await session.remove(KEYS.pending);
        await browser.action.setBadgeText({ text: '' });
        return pending && Date.now() - pending.at < PENDING_TTL_MS ? pending : null;
      }
      case 'screenshot':
        return browser.tabs.captureVisibleTab({ format: 'png' });
    }
  }

  browser.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (sender.id !== browser.runtime.id || typeof message?.type !== 'string') return false;
    if (message.type === 'auth-changed') return false;
    (handle(message as Request) as Promise<unknown>)
      .then((data) => sendResponse({ ok: true, data } satisfies Reply<unknown>))
      .catch((error: unknown) => {
        const reply: Reply<never> = {
          ok: false,
          error: toErrorCode(error),
          ...(error instanceof ApiError && error.retryAfter !== null
            ? { retryAfter: error.retryAfter }
            : {}),
        };
        sendResponse(reply);
      });
    return true;
  });
});
