// SPDX-License-Identifier: AGPL-3.0-or-later
//
// The real background worker (entrypoints/background) against WXT's fake browser and a fake
// Lightwake instance: sign-in through a tab, the redirect watch, a capture with refresh, and the
// context-menu hand-off. This is the nearest thing to a browser run that CI can do; the redirect
// behaviour of a real browser (ADR-044 marks it unverified) is NOT covered here.

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fakeBrowser } from 'wxt/testing/fake-browser';
import type { Reply, Status } from '../src/lib/messages';
import { INSTANCE, json, META } from './helpers';

const REDIRECT = 'https://fakeextension.chromiumapp.org/cb';
const WELL_KNOWN = `${INSTANCE}/.well-known/oauth-authorization-server`;

interface Seen {
  url: string;
  init?: RequestInit;
}

const seen: Seen[] = [];
let tokens = 0;
let captureStatus = 201;
let undoStatus = 204;
let meStatus = 200;

function instance(url: string, init?: RequestInit): Response {
  seen.push({ url, init });
  const path = url.split('?')[0];
  if (path === WELL_KNOWN) return json(META);
  if (path === META.registration_endpoint) return json({ client_id: 'client-1' }, 201);
  if (path === META.token_endpoint) {
    tokens += 1;
    return json({
      access_token: `access-${tokens}`,
      refresh_token: `refresh-${tokens}`,
      expires_in: 900,
    });
  }
  if (path === `${INSTANCE}/api/v1/captures/targets`) {
    return json({
      inbox: true,
      projects: [{ id: 'p1', slug: 'faro', title: 'Faro', kind: 'video' }],
      shots: [],
    });
  }
  if (path === `${INSTANCE}/api/v1/captures/me`) {
    return meStatus === 200
      ? json({ name: 'Martina Quiroga' })
      : json({ detail: 'Not Found' }, meStatus);
  }
  if (path === `${INSTANCE}/api/v1/captures/r1` && init?.method === 'DELETE') {
    if (undoStatus === 204) return new Response(null, { status: 204 });
    if (undoStatus === 404) return json({ code: 'not_found' }, 404);
    if (undoStatus === 4040) return json({ detail: 'Not Found' }, 404); // an older instance
    return json({ code: 'conflict' }, undoStatus);
  }
  if (path === `${INSTANCE}/api/v1/captures`) {
    return json(
      {
        outcome: 'created',
        rerouted: false,
        destination: { kind: 'inbox', project_id: null, shot_id: null },
        reference: { id: 'r1', title: 't', mime: 'text/plain' },
        needs_review: ['license', 'author'],
      },
      captureStatus,
    );
  }
  return new Response('unexpected', { status: 500 });
}

// The fake `runtime.sendMessage` passes an empty sender; a real browser fills in the extension id,
// which the worker checks, so the message is delivered with it.
const ask = async <T>(message: unknown): Promise<Reply<T>> => {
  let respond: (reply: Reply<T>) => void = () => {};
  const answered = new Promise<Reply<T>>((resolve) => {
    respond = resolve;
  });
  const results = await (
    fakeBrowser.runtime.onMessage as unknown as {
      trigger: (...args: unknown[]) => Promise<unknown[]>;
    }
  ).trigger(message, { id: fakeBrowser.runtime.id }, respond);
  if (!results.some((r) => r === true)) throw new Error('the worker did not answer');
  return answered;
};

const flush = () => new Promise((resolve) => setTimeout(resolve, 20));

type Fake = Record<string, unknown>;

beforeEach(async () => {
  fakeBrowser.reset();
  seen.length = 0;
  tokens = 0;
  captureStatus = 201;
  undoStatus = 204;
  meStatus = 200;
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => instance(url, init));
  // APIs the fake browser does not implement
  const b = fakeBrowser as unknown as Fake;
  b.identity = { getRedirectURL: () => REDIRECT };
  b.action = { setBadgeText: vi.fn(async () => {}), openPopup: vi.fn(async () => {}) };
  const menus = new Map<string, unknown>();
  b.contextMenus = {
    create: vi.fn((o: { id: string }) => menus.set(o.id, o)),
    removeAll: vi.fn(async () => menus.clear()),
    onClicked: { addListener: vi.fn() },
    menus,
  };
  b.permissions = { onAdded: { addListener: vi.fn() }, request: vi.fn(async () => true) };
  vi.resetModules();
  const mod = await import('../entrypoints/background/index');
  (mod.default as unknown as { main: () => void }).main();
});

async function connectThroughTab() {
  await fakeBrowser.storage.session.set({
    connectIntent: { instance: INSTANCE, at: Date.now() },
  });
  const reply = await ask<null>({ type: 'connect', instance: INSTANCE });
  expect(reply.ok).toBe(true);
  const tabs = await fakeBrowser.tabs.query({});
  const tab = tabs.find((t) => t.url?.startsWith(META.authorization_endpoint));
  expect(tab, 'a normal tab on /oauth/authorize').toBeDefined();
  const authorize = new URL(tab?.url as string);
  const state = authorize.searchParams.get('state');
  const redirected = `${REDIRECT}?code=the-code&state=${state}&iss=${encodeURIComponent(INSTANCE)}`;
  await fakeBrowser.tabs.update(tab?.id as number, { url: redirected });
  (
    fakeBrowser.tabs.onUpdated as unknown as { trigger: (...a: unknown[]) => Promise<void> }
  ).trigger(tab?.id, { url: redirected }, { ...tab, url: redirected });
  await flush();
  return { tab, authorize };
}

describe('background worker', () => {
  it('starts out signed out', async () => {
    const reply = await ask<Status>({ type: 'status' });
    expect(reply).toMatchObject({ ok: true, data: { connected: false } });
  });

  it('signs in through a normal tab, watches the redirect, and closes the tab', async () => {
    const { tab, authorize } = await connectThroughTab();
    expect(authorize.searchParams.get('scope')).toBe('lightwake:capture');
    expect(authorize.searchParams.get('redirect_uri')).toBe(REDIRECT);
    expect(authorize.searchParams.get('code_challenge_method')).toBe('S256');
    expect(await fakeBrowser.tabs.query({}).then((all) => all.some((t) => t.id === tab?.id))).toBe(
      false,
    );
    const status = await ask<Status>({ type: 'status' });
    expect(status).toMatchObject({ ok: true, data: { connected: true, instance: INSTANCE } });
  });

  it('opens only one tab however many paths ask to start the sign-in', async () => {
    await fakeBrowser.storage.session.set({
      connectIntent: { instance: INSTANCE, at: Date.now() },
    });
    await Promise.all([
      ask({ type: 'connect', instance: INSTANCE }),
      ask({ type: 'connect', instance: INSTANCE }),
    ]);
    const opened = (await fakeBrowser.tabs.query({})).filter((t) =>
      t.url?.startsWith(META.authorization_endpoint),
    );
    expect(opened).toHaveLength(1);
  });

  it('posts a capture with the bearer token, the idempotency key and the image', async () => {
    await connectThroughTab();
    const png = `data:image/png;base64,${btoa('\x89PNG\r\n\x1a\n')}`;
    const reply = await ask<{ outcome: string }>({
      type: 'capture',
      input: {
        url: 'https://example.org/page',
        title: 'Page',
        selection: null,
        note: 'for the lighthouse',
        imageDataUrl: png,
        projectId: null,
        shotId: null,
        idempotencyKey: 'abcdef123456',
      },
    });
    expect(reply).toMatchObject({ ok: true, data: { outcome: 'created' } });
    const post = seen.find((s) => s.url === `${INSTANCE}/api/v1/captures`);
    const headers = post?.init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe('Bearer access-1');
    expect(headers['Idempotency-Key']).toBe('abcdef123456');
    const form = post?.init?.body as FormData;
    expect(form.get('note')).toBe('for the lighthouse');
    expect((form.get('file') as File).type).toBe('image/png');
  });

  it('exchanges the code once when the browser reports the redirect twice', async () => {
    await fakeBrowser.storage.session.set({
      connectIntent: { instance: INSTANCE, at: Date.now() },
    });
    await ask<null>({ type: 'connect', instance: INSTANCE });
    const tab = (await fakeBrowser.tabs.query({})).find((t) =>
      t.url?.startsWith(META.authorization_endpoint),
    );
    const state = new URL(tab?.url as string).searchParams.get('state');
    const redirected = `${REDIRECT}?code=the-code&state=${state}&iss=${encodeURIComponent(INSTANCE)}`;
    await fakeBrowser.tabs.update(tab?.id as number, { url: redirected });
    const fire = (
      fakeBrowser.tabs.onUpdated as unknown as { trigger: (...a: unknown[]) => Promise<void> }
    ).trigger;
    // Chrome: once for the URL change, once for the load, back to back; an event for the old
    // URL just before must not hold the tab
    fire(tab?.id, { status: 'loading' }, tab);
    fire(tab?.id, { url: redirected }, { ...tab, url: redirected });
    fire(tab?.id, { status: 'loading' }, { ...tab, url: redirected });
    await flush();
    expect(seen.filter((x) => x.url === META.token_endpoint)).toHaveLength(1);
    const status = await ask<Status>({ type: 'status' });
    expect(status).toMatchObject({ ok: true, data: { connected: true, authResult: { ok: true } } });
  });

  it('gives the name for the initials, and none from an older instance', async () => {
    await connectThroughTab();
    expect(await ask({ type: 'me' })).toMatchObject({
      ok: true,
      data: { name: 'Martina Quiroga' },
    });
    meStatus = 404;
    expect(await ask({ type: 'me' })).toMatchObject({ ok: true, data: { name: null } });
  });

  it('undoes a capture with a DELETE, and says when it is too late', async () => {
    await connectThroughTab();
    expect(await ask({ type: 'undo', referenceId: 'r1' })).toMatchObject({ ok: true });
    const del = seen.find((x) => x.init?.method === 'DELETE');
    expect(del?.url).toBe(`${INSTANCE}/api/v1/captures/r1`);
    expect((del?.init?.headers as Record<string, string> | undefined)?.Authorization).toBe(
      'Bearer access-1',
    );
    undoStatus = 404; // already gone: nothing left to undo
    expect(await ask({ type: 'undo', referenceId: 'r1' })).toMatchObject({ ok: true });
    undoStatus = 4040; // no such route: nothing was undone, and the popup must say so
    expect(await ask({ type: 'undo', referenceId: 'r1' })).toMatchObject({ ok: false });
    undoStatus = 409;
    expect(await ask({ type: 'undo', referenceId: 'r1' })).toMatchObject({
      ok: false,
      error: 'undo_expired',
    });
  });

  it('reports a forbidden role as a code the popup can show', async () => {
    await connectThroughTab();
    captureStatus = 403;
    const reply = await ask({
      type: 'capture',
      input: {
        url: 'https://example.org/',
        title: null,
        selection: null,
        note: null,
        imageDataUrl: null,
        projectId: null,
        shotId: null,
        idempotencyKey: 'abcdef123456',
      },
    });
    expect(reply).toMatchObject({ ok: false, error: 'forbidden' });
  });

  it('lists the targets and never exposes a token in a reply', async () => {
    await connectThroughTab();
    const reply = await ask<{ projects: { title: string }[] }>({ type: 'targets' });
    expect(reply).toMatchObject({ ok: true, data: { projects: [{ title: 'Faro' }] } });
    expect(JSON.stringify(await ask<Status>({ type: 'status' }))).not.toMatch(/access-|refresh-/);
  });

  it('hands a context-menu pick to the popup once', async () => {
    await fakeBrowser.storage.session.set({
      pending: {
        kind: 'selection',
        srcUrl: null,
        selection: 'text',
        pageUrl: 'https://a.example/',
        title: 'A',
        at: Date.now(),
      },
    });
    const first = await ask<{ kind: string } | null>({ type: 'take-pending' });
    expect(first).toMatchObject({ ok: true, data: { kind: 'selection' } });
    expect(await ask({ type: 'take-pending' })).toMatchObject({ ok: true, data: null });
  });

  it('ignores messages that do not come from this extension', async () => {
    let answered = false;
    const results = await (
      fakeBrowser.runtime.onMessage as unknown as {
        trigger: (...args: unknown[]) => Promise<unknown[]>;
      }
    ).trigger({ type: 'status' }, { id: 'another-extension' }, () => {
      answered = true;
    });
    expect(results.some((r) => r === true)).toBe(false);
    expect(answered).toBe(false);
  });
});
