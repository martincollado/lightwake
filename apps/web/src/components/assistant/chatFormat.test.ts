// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  formatCost,
  hasArgs,
  MAX_ARGS_CHARS,
  MAX_OUTPUT_CHARS,
  prettyArgs,
  prettyOutput,
} from './chatFormat.ts';

test('arguments are pretty-printed with two spaces', () => {
  assert.deepEqual(prettyArgs({ part: 1, codes: ['1.1'] }), {
    text: '{\n  "part": 1,\n  "codes": [\n    "1.1"\n  ]\n}',
    cut: false,
  });
  assert.equal(hasArgs({}), false);
  assert.equal(hasArgs({ a: null }), true);
});

test('arguments that cannot be printed or are huge are bounded, never thrown', () => {
  const circular: Record<string, unknown> = {};
  circular.self = circular;
  assert.deepEqual(prettyArgs(circular), { text: '{}', cut: false });
  const big = prettyArgs({ text: 'x'.repeat(50_000) });
  assert.equal(big.cut, true);
  assert.ok(big.text.length <= MAX_ARGS_CHARS + 2);
  assert.deepEqual(prettyArgs({ n: 1n as unknown as number }), { text: '{}', cut: false });
});

test('the output is pretty JSON when it is JSON, raw text when it is not or was cut', () => {
  assert.equal(prettyOutput('{"count":29}').text, '{\n  "count": 29\n}');
  assert.equal(prettyOutput('[1,2]').text, '[\n  1,\n  2\n]');
  // The server cuts long outputs: a half JSON must show as it came.
  const cut = '{"shots":[{"code":"1.1"},{"code":"1.';
  assert.deepEqual(prettyOutput(cut), { text: cut, cut: false });
  assert.deepEqual(prettyOutput('plain text'), { text: 'plain text', cut: false });
  assert.deepEqual(prettyOutput('   '), { text: '', cut: false });
  assert.deepEqual(prettyOutput(''), { text: '', cut: false });
});

test('a huge output is clipped and marked, and markup in it stays text for the <pre>', () => {
  const huge = prettyOutput(JSON.stringify({ html: '<script>alert(1)</script>'.repeat(10_000) }));
  assert.equal(huge.cut, true);
  assert.ok(huge.text.length <= MAX_OUTPUT_CHARS + 2);
  assert.ok(huge.text.includes('<script>')); // untouched: React escapes it where it is shown
});

test('cost: USD in the locale, more decimals under a cent', () => {
  assert.match(formatCost(0.0042, 'es'), /0,0042/);
  assert.match(formatCost(0.0042, 'en'), /\$0\.0042/);
  assert.match(formatCost(1.5, 'en'), /\$1\.50/);
  assert.match(formatCost(1.5, 'es'), /1,50/);
});
