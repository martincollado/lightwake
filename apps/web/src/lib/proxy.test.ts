// SPDX-License-Identifier: AGPL-3.0-or-later
// The same-origin proxy must stream NDJSON without buffering: the first line has to reach the
// caller while the upstream is still producing the rest. Runs the real route handler against a
// local HTTP server that emits delayed chunks.
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { test } from 'node:test';
import { GET, POST } from '../pages/api/v1/[...path].ts';

type Handler = (ctx: { request: Request; url: URL }) => Promise<Response>;

async function withUpstream(
  onRequest: Parameters<typeof createServer>[1],
  run: (call: (path: string, init?: RequestInit) => Promise<Response>) => Promise<void>,
) {
  const server = createServer(onRequest);
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address() as AddressInfo;
  const previous = process.env.API_URL;
  process.env.API_URL = `http://127.0.0.1:${port}`;
  try {
    await run((path, init) => {
      const url = new URL(`http://site.test/api${path}`);
      const request = new Request(url, init);
      const handler = (init?.method === 'POST' ? POST : GET) as unknown as Handler;
      return handler({ request, url });
    });
  } finally {
    if (previous === undefined) delete process.env.API_URL;
    else process.env.API_URL = previous;
    server.closeAllConnections();
    await new Promise((resolve) => server.close(resolve));
  }
}

test('NDJSON passes through as a stream with no-buffering headers and Accept forwarded', async () => {
  let seenAccept = '';
  let seenBody = '';
  // The upstream holds the rest back until the test has the first line in hand: no clock involved.
  let release!: () => void;
  const firstLineSeen = new Promise<void>((resolve) => {
    release = resolve;
  });
  await withUpstream(
    async (req, res) => {
      seenAccept = String(req.headers.accept);
      for await (const chunk of req) seenBody += chunk;
      res.writeHead(200, { 'content-type': 'application/x-ndjson' });
      res.write('{"type":"step","id":"a","text":"x"}\n');
      await firstLineSeen;
      res.end('{"type":"final"}\n');
    },
    async (call) => {
      // A buffering proxy would never answer before the upstream ends, and the upstream waits for
      // this test: the guard turns that deadlock into a failure (generous, it is not a threshold).
      const guard = async <T>(work: Promise<T>): Promise<T> => {
        let timer: NodeJS.Timeout | undefined;
        const deadline = new Promise<never>((_, reject) => {
          timer = setTimeout(
            () => reject(new Error('the first line did not arrive while the upstream was open')),
            15_000,
          );
        });
        try {
          return await Promise.race([work, deadline]);
        } finally {
          clearTimeout(timer);
        }
      };
      const response = await guard(
        call('/v1/projects/p/assistant/director/messages', {
          method: 'POST',
          headers: {
            accept: 'application/x-ndjson',
            'content-type': 'application/json',
          },
          body: '{"text":"hola"}',
        }),
      );
      assert.equal(response.status, 200);
      assert.equal(response.headers.get('content-type'), 'application/x-ndjson');
      assert.equal(response.headers.get('x-accel-buffering'), 'no');
      assert.match(response.headers.get('cache-control') ?? '', /no-transform/);
      const reader = (response.body as ReadableStream<Uint8Array>).getReader();
      const first = await guard(reader.read());
      assert.match(new TextDecoder().decode(first.value), /"step"/);
      release(); // only now may the upstream finish: the first line came through as a stream
      let rest = '';
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        rest += new TextDecoder().decode(value);
      }
      assert.match(rest, /"final"/);
    },
  );
  assert.match(seenAccept, /application\/x-ndjson/);
  assert.equal(seenBody, '{"text":"hola"}');
});

test('JSON answers keep their headers and are not marked as streams', async () => {
  await withUpstream(
    (_req, res) => {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end('{"ok":true}');
    },
    async (call) => {
      const response = await call('/v1/assistant/status?screen=shots');
      assert.equal(response.headers.get('x-accel-buffering'), null);
      assert.deepEqual(await response.json(), { ok: true });
    },
  );
});

test('Vary reaches the browser, so an image URL is cached per Accept (AVIF, WebP or original)', async () => {
  await withUpstream(
    (_req, res) => {
      res.writeHead(200, {
        'content-type': 'image/avif',
        vary: 'Accept',
        'cache-control': 'private, max-age=60',
      });
      res.end('x');
    },
    async (call) => {
      const res = await call('/v1/assets/abc?w=640', {
        headers: { accept: 'image/avif,*/*' },
      });
      assert.equal(res.headers.get('vary'), 'Accept');
      assert.equal(res.headers.get('cache-control'), 'private, max-age=60');
    },
  );
});
