// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  claudeCodeCommand,
  linesFromText,
  parseCap,
  parseNumber,
  parsePrice,
  SUN_DEFAULTS,
  sunProblem,
  textFromLines,
} from './settings.ts';

test('price: both empty clears it, a valid pair is kept, anything else is invalid', () => {
  assert.equal(parsePrice('', ' '), null);
  assert.deepEqual(parsePrice('3', '15'), [3, 15]);
  assert.deepEqual(parsePrice('0,8', '4.5'), [0.8, 4.5]);
  assert.equal(parsePrice('3', ''), 'invalid');
  assert.equal(parsePrice('', '15'), 'invalid');
  assert.equal(parsePrice('-1', '2'), 'invalid');
  assert.equal(parsePrice('1', '20000'), 'invalid');
  assert.equal(parsePrice('x', '2'), 'invalid');
});

test('lines: trimmed, no blanks, no repeats, order kept', () => {
  assert.deepEqual(linesFromText(' a \n\nb\r\na\n c'), ['a', 'b', 'c']);
  assert.equal(textFromLines(['a', 'b']), 'a\nb');
  assert.deepEqual(linesFromText(''), []);
});

test('numbers accept a decimal comma and refuse the rest', () => {
  assert.equal(parseNumber('-4,5'), -4.5);
  assert.equal(parseNumber(' 6 '), 6);
  assert.equal(parseNumber(''), null);
  assert.equal(parseNumber('abc'), null);
});

test('sun limits: defaults pass, disorder and range are named', () => {
  assert.equal(sunProblem(SUN_DEFAULTS), null);
  assert.equal(sunProblem({ ...SUN_DEFAULTS, night: null }), 'invalid');
  assert.equal(sunProblem({ ...SUN_DEFAULTS, golden: 10 }), 'order');
  assert.equal(sunProblem({ ...SUN_DEFAULTS, low: 61 }), 'range');
});

test('caps: empty is no cap, whole numbers only', () => {
  assert.equal(parseCap(''), null);
  assert.equal(parseCap('0'), 0);
  assert.equal(parseCap('12'), 12);
  assert.equal(parseCap('-1'), 'invalid');
  assert.equal(parseCap('1.5'), 'invalid');
});

test('claude code command carries the url and the token', () => {
  assert.equal(
    claudeCodeCommand('http://localhost:8101/mcp', 'rdj_ab_cd'),
    'claude mcp add --transport http lightwake http://localhost:8101/mcp --header "Authorization: Bearer rdj_ab_cd"',
  );
});

import { cleanRows, moveRow, rowsChanged } from './settings.ts';

test('moveRow moves a row and clamps the target', () => {
  assert.deepEqual(moveRow(['a', 'b', 'c'], 0, 2), ['b', 'c', 'a']);
  assert.deepEqual(moveRow(['a', 'b', 'c'], 2, 0), ['c', 'a', 'b']);
  assert.deepEqual(moveRow(['a', 'b', 'c'], 1, 9), ['a', 'c', 'b']);
  assert.deepEqual(moveRow(['a', 'b'], 5, 0), ['a', 'b']);
  const same = ['a', 'b'];
  assert.equal(moveRow(same, 1, 1), same);
});

test('cleanRows trims, drops blanks and repeats', () => {
  assert.deepEqual(cleanRows([' a ', '', 'b', 'a', '  ']), ['a', 'b']);
});

test('blank rows are not a change; a new line or an edit is', () => {
  assert.equal(rowsChanged(['a', '', 'b'], ['a', 'b']), false);
  assert.equal(rowsChanged(['a', 'b', 'c'], ['a', 'b']), true);
  assert.equal(rowsChanged(['b', 'a'], ['a', 'b']), true);
});
