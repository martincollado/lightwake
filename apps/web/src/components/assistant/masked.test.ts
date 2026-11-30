// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE } from '../../lib/i18n/index.ts';
import { maskKind, parseRedacted } from './masked.ts';
import { parseInline, parseRichText } from './richText.ts';

test('the gateway placeholders map to the kinds the chips word', () => {
  const cases: [string, string][] = [
    ['EMAIL', 'email'],
    ['ES_PHONE', 'phone'],
    ['INTL_PHONE', 'phone'],
    ['DNI', 'dni'],
    ['NIE', 'dni'],
    ['IBAN_EU', 'iban'],
    ['CREDIT_CARD', 'card'],
    ['AWS_ACCESS_KEY', 'secret'],
    ['GITHUB_TOKEN', 'secret'],
    ['JWT', 'secret'],
    ['US_SSN', 'other'], // anything unknown is a generic hidden value, never an error
    ['SOMETHING_NEW', 'other'],
  ];
  for (const [name, kind] of cases) assert.equal(maskKind(name), kind, name);
});

test('every kind has its chip and explanation in both languages', () => {
  for (const loc of ['es', 'en'] as const) {
    const copy = CATALOGUE[loc].quality.masked;
    for (const kind of ['email', 'phone', 'dni', 'iban', 'card', 'secret', 'other'] as const) {
      assert.ok(copy.kinds[kind].chip.length > 0 && copy.kinds[kind].title.length > 0, kind);
    }
  }
});

test('a placeholder in a reply becomes a mask, in any paragraph, list item or emphasis', () => {
  assert.deepEqual(parseInline('Escríbele a [EMAIL_REDACTED] o al [ES_PHONE_REDACTED].'), [
    { t: 'text', v: 'Escríbele a ' },
    { t: 'mask', name: 'EMAIL' },
    { t: 'text', v: ' o al ' },
    { t: 'mask', name: 'ES_PHONE' },
    { t: 'text', v: '.' },
  ]);
  assert.deepEqual(parseInline('**[IBAN_EU_REDACTED]**'), [
    { t: 'b', c: [{ t: 'mask', name: 'IBAN_EU' }] },
  ]);
  const blocks = parseRichText('- DNI [DNI_REDACTED]\n- sin dato');
  assert.deepEqual(blocks[0], {
    t: 'ul',
    items: [
      [
        { t: 'text', v: 'DNI ' },
        { t: 'mask', name: 'DNI' },
      ],
      [{ t: 'text', v: 'sin dato' }],
    ],
  });
});

test('inside code, and when it is not a placeholder, the brackets stay literal text', () => {
  assert.deepEqual(parseInline('`[EMAIL_REDACTED]`'), [{ t: 'code', v: '[EMAIL_REDACTED]' }]);
  const fenced = parseRichText('```\n[EMAIL_REDACTED]\n```');
  assert.deepEqual(fenced[0], { t: 'code', lang: null, v: '[EMAIL_REDACTED]' });
  for (const text of ['[REDACTED]', '[email_REDACTED]', '[EMAIL_REDACTED', '[nota] [x](y)']) {
    assert.ok(
      parseInline(text).every((n) => n.t === 'text'),
      text,
    );
  }
});

test('the organizer reports kinds: unknown or repeated ones are dropped', () => {
  assert.deepEqual(parseRedacted(['email', 'phone', 'email', 'nope', 3]), ['email', 'phone']);
  assert.deepEqual(parseRedacted(undefined), []);
});
