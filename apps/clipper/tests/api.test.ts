// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from 'vitest';
import { Api, ApiError, buildCaptureForm, payloadFingerprint } from '../src/lib/api';
import { NotConnectedError } from '../src/lib/auth';
import { toErrorCode } from '../src/lib/errors';
import { fakeFetch, INSTANCE, json } from './helpers';

const CAPTURES = `${INSTANCE}/api/v1/captures`;
const TARGETS = `${CAPTURES}/targets`;

const created = {
  outcome: 'created',
  rerouted: false,
  destination: { kind: 'inbox', project_id: null, shot_id: null },
  reference: { id: 'r1', title: 't', mime: 'text/plain' },
  needs_review: ['license', 'author'],
};

function setup(routes: Parameters<typeof fakeFetch>[0]) {
  const net = fakeFetch(routes);
  const tokens: boolean[] = [];
  let n = 0;
  const auth = {
    accessToken: async (force = false) => {
      tokens.push(force);
      if (force) n += 1;
      return { token: `token-${n}`, instance: INSTANCE };
    },
  };
  return { api: new Api({ auth, fetch: net.fetch }), net, tokens };
}

const png = () => new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' });

describe('buildCaptureForm', () => {
  it('sends the extension client, fails on a missing destination, and trims empties', () => {
    const form = buildCaptureForm({
      url: ' https://example.org/a ',
      title: 'T',
      note: '   ',
      idempotencyKey: 'k',
    });
    expect(form.get('client')).toBe('extension');
    expect(form.get('on_target_missing')).toBe('fail');
    expect(form.get('url')).toBe('https://example.org/a');
    expect(form.has('note')).toBe(false);
    expect(form.has('file')).toBe(false);
  });

  it('applies the ADR limits to text', () => {
    const form = buildCaptureForm({
      url: 'https://example.org/',
      title: 'a'.repeat(400),
      selection: 'b'.repeat(6000),
      note: 'c'.repeat(6000),
      idempotencyKey: 'k',
    });
    expect((form.get('title') as string).length).toBe(300);
    expect((form.get('selection') as string).length).toBe(5000);
    expect((form.get('note') as string).length).toBe(5000);
    expect(() =>
      buildCaptureForm({ url: `https://example.org/${'x'.repeat(2000)}`, idempotencyKey: 'k' }),
    ).toThrow(ApiError);
  });

  it('sends ids, never codes, for the destination', () => {
    const form = buildCaptureForm({ projectId: 'p-uuid', shotId: 's-uuid', idempotencyKey: 'k' });
    expect(form.get('project_id')).toBe('p-uuid');
    expect(form.get('shot_id')).toBe('s-uuid');
  });

  it('attaches an accepted image and refuses others and oversized ones', () => {
    const form = buildCaptureForm({ image: png(), idempotencyKey: 'k' });
    expect((form.get('file') as File).name).toBe('capture.png');
    expect(() =>
      buildCaptureForm({ image: new Blob(['x'], { type: 'image/gif' }), idempotencyKey: 'k' }),
    ).toThrow(expect.objectContaining({ code: 'unsupported_image' }));
    const big = { size: 26 * 1024 * 1024, type: 'image/png' } as Blob;
    expect(() => buildCaptureForm({ image: big, idempotencyKey: 'k' })).toThrow(
      expect.objectContaining({ status: 413 }),
    );
  });

  it('fingerprints the payload: same content, same key; any change, a new one', () => {
    const base = { url: 'https://example.org/', note: 'n', image: png() };
    expect(payloadFingerprint(base)).toBe(payloadFingerprint({ ...base, image: png() }));
    expect(payloadFingerprint(base)).not.toBe(payloadFingerprint({ ...base, note: 'other' }));
    expect(payloadFingerprint(base)).not.toBe(payloadFingerprint({ ...base, shotId: 's' }));
  });
});

describe('Api', () => {
  it('posts multipart with the bearer token and the Idempotency-Key', async () => {
    const { api, net } = setup({ [CAPTURES]: () => json(created, 201) });
    const result = await api.capture({ url: 'https://example.org/', idempotencyKey: 'key-123456' });
    expect(result.outcome).toBe('created');
    const headers = net.calls[0]?.init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe('Bearer token-0');
    expect(headers['Idempotency-Key']).toBe('key-123456');
    expect(headers['Content-Type']).toBeUndefined(); // the boundary is set by fetch
    expect(net.calls[0]?.init?.body).toBeInstanceOf(FormData);
  });

  it('asks for a project’s shots by id', async () => {
    const { api, net } = setup({ [TARGETS]: () => json({ inbox: true, projects: [], shots: [] }) });
    await api.targets('p 1');
    expect(net.calls[0]?.url).toBe(`${TARGETS}?project=p%201`);
  });

  it('renews the token once on a 401 and repeats the request', async () => {
    let seen = 0;
    const { api, tokens } = setup({
      [TARGETS]: () => {
        seen += 1;
        return seen === 1
          ? new Response('', { status: 401 })
          : json({ inbox: true, projects: [], shots: [] });
      },
    });
    await api.targets();
    expect(seen).toBe(2);
    expect(tokens).toEqual([false, true]);
  });

  it('gives up with NotConnected after a second 401', async () => {
    const { api, net } = setup({ [TARGETS]: () => new Response('', { status: 401 }) });
    await expect(api.targets()).rejects.toBeInstanceOf(NotConnectedError);
    expect(net.calls).toHaveLength(2);
  });

  it.each([403, 409, 410, 413, 422])('does not retry a %i', async (status) => {
    const { api, net } = setup({
      [CAPTURES]: () => json({ code: 'x' }, status),
    });
    await expect(api.capture({ idempotencyKey: 'key-123456' })).rejects.toMatchObject({ status });
    expect(net.calls).toHaveLength(1);
  });

  it('exposes Retry-After on 429 and a network failure as status 0', async () => {
    const limited = setup({
      [CAPTURES]: () =>
        new Response('{"detail":"slow"}', { status: 429, headers: { 'Retry-After': '12' } }),
    });
    await expect(limited.api.capture({ idempotencyKey: 'key-123456' })).rejects.toMatchObject({
      status: 429,
      retryAfter: 12,
    });
    const offline = setup({
      [CAPTURES]: () => {
        throw new TypeError('offline');
      },
    });
    await expect(offline.api.capture({ idempotencyKey: 'key-123456' })).rejects.toMatchObject({
      status: 0,
      code: 'network',
    });
  });

  it('keeps the stable problem+json code', async () => {
    const { api } = setup({ [CAPTURES]: () => json({ code: 'too_large' }, 413) });
    await expect(api.capture({ idempotencyKey: 'key-123456' })).rejects.toMatchObject({
      code: 'too_large',
    });
  });
});

describe('toErrorCode', () => {
  it('maps the statuses of ADR-044 section 5', () => {
    const code = (status: number, c = 'x') => toErrorCode(new ApiError(status, c));
    expect(code(401)).toBe('not_connected');
    expect(code(403)).toBe('forbidden');
    expect(code(404)).toBe('target_missing');
    expect(code(409)).toBe('conflict');
    expect(code(410)).toBe('gone');
    expect(code(413)).toBe('too_large');
    expect(code(422)).toBe('invalid');
    expect(code(429)).toBe('rate_limited');
    expect(code(503)).toBe('server');
    expect(code(0, 'network')).toBe('network');
    expect(toErrorCode(new NotConnectedError())).toBe('not_connected');
    expect(toErrorCode(new Error('x'))).toBe('unknown');
  });
});
