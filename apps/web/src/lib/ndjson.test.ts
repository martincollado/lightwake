// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readNdjson } from './ndjson.ts';

const enc = new TextEncoder();

function streamOf(chunks: Uint8Array[], failAfter = false): ReadableStream<Uint8Array> {
  let i = 0;
  return new ReadableStream({
    pull(controller) {
      const chunk = chunks[i++];
      if (chunk) controller.enqueue(chunk);
      else if (failAfter) controller.error(new Error('boom'));
      else controller.close();
    },
  });
}

async function collect(body: ReadableStream<Uint8Array>, signal?: AbortSignal) {
  const events: unknown[] = [];
  const end = await readNdjson(body, (e) => events.push(e), signal);
  return { events, end };
}

test('lines split across chunks are rejoined', async () => {
  const bytes = enc.encode('{"type":"step","id":"a"}\n{"type":"text","delta":"hola"}\n');
  const chunks = [bytes.slice(0, 7), bytes.slice(7, 30), bytes.slice(30)];
  const { events, end } = await collect(streamOf(chunks));
  assert.equal(end, 'ended');
  assert.deepEqual(events, [
    { type: 'step', id: 'a' },
    { type: 'text', delta: 'hola' },
  ]);
});

test('a multi-byte character cut between chunks survives', async () => {
  const bytes = enc.encode('{"delta":"ñandú ✓"}\n');
  const cut = bytes.indexOf(0xc3) + 1; // middle of the first two-byte character
  const { events } = await collect(streamOf([bytes.slice(0, cut), bytes.slice(cut)]));
  assert.deepEqual(events, [{ delta: 'ñandú ✓' }]);
});

test('blank and non-JSON lines are skipped, a last line without newline counts', async () => {
  const { events, end } = await collect(streamOf([enc.encode('\nnot json\n{"a":1}\n\n{"b":2}')]));
  assert.equal(end, 'ended');
  assert.deepEqual(events, [{ a: 1 }, { b: 2 }]);
});

test('a network error ends in error without throwing', async () => {
  const { events, end } = await collect(streamOf([enc.encode('{"a":1}\n')], true));
  assert.equal(end, 'error');
  assert.deepEqual(events, [{ a: 1 }]);
});

test('a throwing handler stops the read', async () => {
  const end = await readNdjson(streamOf([enc.encode('{"a":1}\n{"a":2}\n')]), () => {
    throw new Error('x');
  });
  assert.equal(end, 'error');
});

test('an aborted signal returns aborted', async () => {
  const ctl = new AbortController();
  ctl.abort();
  const { end } = await collect(streamOf([enc.encode('{"a":1}\n')]), ctl.signal);
  assert.equal(end, 'aborted');
});
