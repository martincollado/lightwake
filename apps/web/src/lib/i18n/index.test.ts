// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  CATALOGUE,
  fmt,
  keyPaths,
  LOCALES,
  negotiateLocale,
  plural,
  resolveLocale,
} from './index.ts';

test('every locale has exactly the same keys', () => {
  const reference = keyPaths(CATALOGUE.es);
  for (const locale of LOCALES) {
    assert.deepEqual(keyPaths(CATALOGUE[locale]), reference, `keys differ in ${locale}`);
  }
});

test('no catalogue value is empty and placeholders match across locales', () => {
  const flatten = (value: unknown, path = ''): [string, string][] =>
    typeof value === 'string'
      ? [[path, value]]
      : Object.entries(value as object).flatMap(([k, v]) => flatten(v, path ? `${path}.${k}` : k));
  const vars = (s: string) =>
    [...s.matchAll(/\{(\w+)\}/g)]
      .map((m) => m[1])
      .sort()
      .join(',');
  const es = new Map(flatten(CATALOGUE.es));
  for (const locale of LOCALES) {
    for (const [path, value] of flatten(CATALOGUE[locale])) {
      assert.notEqual(value.trim(), '', `empty ${locale}:${path}`);
      assert.equal(
        vars(value),
        vars(es.get(path) ?? ''),
        `placeholders differ at ${locale}:${path}`,
      );
    }
  }
});

test('negotiateLocale honours q-values and falls back', () => {
  assert.equal(negotiateLocale('en-US,en;q=0.9,es;q=0.8'), 'en');
  assert.equal(negotiateLocale('fr,es;q=0.5'), 'es');
  assert.equal(negotiateLocale('es;q=0.2,en;q=0.9'), 'en');
  assert.equal(negotiateLocale('de,fr'), null);
  assert.equal(negotiateLocale(null), null);
});

test('resolveLocale: cookie, then account, then browser, then Spanish', () => {
  assert.equal(resolveLocale({ cookie: 'en', account: 'es', acceptLanguage: 'es' }), 'en');
  assert.equal(resolveLocale({ cookie: 'xx', account: 'en' }), 'en');
  assert.equal(resolveLocale({ acceptLanguage: 'en-GB' }), 'en');
  assert.equal(resolveLocale({}), 'es');
});

test('fmt fills placeholders and leaves unknown ones visible', () => {
  assert.equal(fmt('{a} y {b}', { a: 1 }), '1 y {b}');
});

test('plural picks the right form per locale', () => {
  const forms = { one: '{n} plano', other: '{n} planos' };
  assert.equal(plural('es', forms, 1), '1 plano');
  assert.equal(plural('es', forms, 34), '34 planos');
  assert.equal(plural('es', forms, 0), '0 planos');
});
